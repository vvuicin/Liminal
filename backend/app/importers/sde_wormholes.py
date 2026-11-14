"""Streaming CCP SDE importer for permanent J-space metadata."""
from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg2.extensions import connection as Connection
from psycopg2.extras import execute_values

JSPACE_MIN, JSPACE_MAX = 11000001, 11000033
THERA_ID, THERA_NAME = 31000005, "Thera"
NON_ANCHOR_CATEGORY, SHATTERED_EFFECT = 65, "SHATTEREDWORMHOLE_OVERLAY"
SECONDARY_SUN_EFFECTS = {
    30574: "Magnetar",
    30575: "Black Hole",
    30576: "Red Giant",
    30577: "Pulsar",
    30669: "Wolf-Rayet",
    30670: "Cataclysmic Variable",
}


@dataclass(frozen=True)
class WormholeSystem:
    solar_system_id: int
    j_name: str
    region_id: int
    wormhole_class: int | None
    effect: str | None
    is_shattered: bool
    can_anchor_structures: bool
    has_npc_stations: bool
    residency_inference_allowed: bool
    constellation_id: int | None
    star_id: int | None
    position_x: float | None
    position_y: float | None
    position_z: float | None
    radius: float | None
    security_status: float | None
    effect_type_id: int | None


@dataclass(frozen=True)
class WormholeCelestial:
    celestial_id: int
    solar_system_id: int
    kind: str
    type_id: int
    type_name: str | None
    orbit_id: int | None
    celestial_index: int | None
    orbit_index: int | None
    position_x: float | None
    position_y: float | None
    position_z: float | None
    radius: float | None
    attributes: dict[str, Any]
    statistics: dict[str, Any]


def _coordinates(record: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    position = record.get("position") or {}
    return position.get("x"), position.get("y"), position.get("z")


def parse_solar_system(
    record: dict[str, Any],
    *,
    inherited_class: int | None = None,
    effect: str | None = None,
    effect_type_id: int | None = None,
) -> WormholeSystem | None:
    region_id = record.get("regionID")
    if not isinstance(region_id, int) or not JSPACE_MIN <= region_id <= JSPACE_MAX:
        return None
    system_id, name = int(record["_key"]), record["name"]["en"]
    non_anchorable = NON_ANCHOR_CATEGORY in record.get("disallowedAnchorCategories", [])
    wormhole_class = record.get("wormholeClassID") or inherited_class
    thera = system_id == THERA_ID and name == THERA_NAME
    shattered = not thera and (
        record.get("visualEffect") == SHATTERED_EFFECT
        or wormhole_class in {13, 14, 15, 16, 17, 18}
    )
    anchorable = not non_anchorable
    position_x, position_y, position_z = _coordinates(record)
    return WormholeSystem(
        system_id,
        name,
        region_id,
        wormhole_class,
        effect,
        shattered,
        anchorable,
        thera,
        thera or (anchorable and not shattered),
        record.get("constellationID"),
        record.get("starID"),
        position_x,
        position_y,
        position_z,
        record.get("radius"),
        record.get("securityStatus"),
        effect_type_id,
    )


def iter_wormhole_systems(archive_path: Path) -> Iterator[WormholeSystem]:
    with zipfile.ZipFile(archive_path) as archive:
        region_classes: dict[int, int] = {}
        with archive.open("mapRegions.jsonl") as lines:
            for line in lines:
                record = json.loads(line)
                if JSPACE_MIN <= record.get("_key", 0) <= JSPACE_MAX:
                    wormhole_class = record.get("wormholeClassID")
                    if isinstance(wormhole_class, int):
                        region_classes[record["_key"]] = wormhole_class
        constellation_classes: dict[int, tuple[int, int | None]] = {}
        with archive.open("mapConstellations.jsonl") as lines:
            for line in lines:
                record = json.loads(line)
                region_id = record.get("regionID")
                constellation_id = record.get("_key")
                if (
                    isinstance(region_id, int)
                    and JSPACE_MIN <= region_id <= JSPACE_MAX
                    and isinstance(constellation_id, int)
                ):
                    constellation_classes[constellation_id] = (
                        region_id,
                        record.get("wormholeClassID"),
                    )
        effects: dict[int, tuple[str, int]] = {}
        with archive.open("mapSecondarySuns.jsonl") as lines:
            for line in lines:
                record = json.loads(line)
                effect_name = SECONDARY_SUN_EFFECTS.get(record.get("typeID"))
                system_id = record.get("solarSystemID")
                if effect_name and isinstance(system_id, int):
                    effects[system_id] = (effect_name, record["typeID"])
        with archive.open("mapSolarSystems.jsonl") as lines:
            for line in lines:
                record = json.loads(line)
                constellation = constellation_classes.get(record.get("constellationID"))
                inherited_class = None
                if constellation:
                    region_id, constellation_class = constellation
                    inherited_class = constellation_class or region_classes.get(region_id)
                effect = effects.get(record.get("_key"))
                system = parse_solar_system(
                    record,
                    inherited_class=inherited_class,
                    effect=effect[0] if effect else None,
                    effect_type_id=effect[1] if effect else None,
                )
                if system:
                    yield system


def load_wormhole_celestials(archive_path: Path) -> list[WormholeCelestial]:
    """Load CCP's star/planet/moon hierarchy for J-space without extracting the ZIP."""
    with zipfile.ZipFile(archive_path) as archive:
        system_ids: set[int] = set()
        with archive.open("mapSolarSystems.jsonl") as lines:
            for line in lines:
                record = json.loads(line)
                if JSPACE_MIN <= record.get("regionID", 0) <= JSPACE_MAX:
                    system_ids.add(record["_key"])

        raw: list[tuple[str, dict[str, Any]]] = []
        type_ids: set[int] = set()
        for filename, kind in (
            ("mapStars.jsonl", "star"),
            ("mapPlanets.jsonl", "planet"),
            ("mapMoons.jsonl", "moon"),
            ("mapAsteroidBelts.jsonl", "asteroid_belt"),
            ("npcStations.jsonl", "npc_station"),
        ):
            with archive.open(filename) as lines:
                for line in lines:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    if record.get("solarSystemID") in system_ids:
                        raw.append((kind, record))
                        type_ids.add(record["typeID"])

        type_names: dict[int, str] = {}
        with archive.open("types.jsonl") as lines:
            for line in lines:
                if not line.strip():
                    continue
                record = json.loads(line)
                type_id = record.get("_key")
                if type_id in type_ids:
                    name = record.get("name", {}).get("en")
                    if isinstance(name, str):
                        type_names[type_id] = name

    celestials: list[WormholeCelestial] = []
    for kind, record in raw:
        x, y, z = _coordinates(record)
        type_id = record["typeID"]
        attributes = dict(record.get("attributes") or {})
        attributes.update(
            {
                key: value
                for key, value in record.items()
                if key
                not in {
                    "_key",
                    "solarSystemID",
                    "typeID",
                    "orbitID",
                    "celestialIndex",
                    "orbitIndex",
                    "position",
                    "radius",
                    "attributes",
                    "statistics",
                }
            }
        )
        celestials.append(
            WormholeCelestial(
                celestial_id=record["_key"],
                solar_system_id=record["solarSystemID"],
                kind=kind,
                type_id=type_id,
                type_name=type_names.get(type_id),
                orbit_id=record.get("orbitID"),
                celestial_index=record.get("celestialIndex"),
                orbit_index=record.get("orbitIndex"),
                position_x=x,
                position_y=y,
                position_z=z,
                radius=record.get("radius"),
                attributes=attributes,
                statistics=record.get("statistics") or {},
            )
        )
    return celestials


def upsert_wormhole_systems(
    connection: Connection,
    systems: Iterator[WormholeSystem],
    source_version: str,
    source_url: str,
    *,
    reference_import_id: int | None = None,
    commit: bool = True,
) -> int:
    rows = [
        (
            s.solar_system_id,
            s.j_name,
            s.region_id,
            s.wormhole_class,
            s.effect,
            s.is_shattered,
            s.can_anchor_structures,
            s.has_npc_stations,
            s.residency_inference_allowed,
            s.constellation_id,
            s.star_id,
            s.position_x,
            s.position_y,
            s.position_z,
            s.radius,
            s.security_status,
            s.effect_type_id,
            reference_import_id,
            source_version,
            source_url,
        )
        for s in systems
    ]
    with connection.cursor() as cursor:
        execute_values(
            cursor,
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,wormhole_class,effect,is_shattered,
                can_anchor_structures,has_npc_stations,residency_inference_allowed,
                constellation_id,star_id,position_x,position_y,position_z,radius,
                security_status,effect_type_id,ccp_reference_import_id,
                source_name,source_version,source_url)
               VALUES %s
               ON CONFLICT (solar_system_id) DO UPDATE SET
                j_name=EXCLUDED.j_name, region_id=EXCLUDED.region_id,
                wormhole_class=EXCLUDED.wormhole_class, effect=EXCLUDED.effect,
                is_shattered=EXCLUDED.is_shattered,
                can_anchor_structures=EXCLUDED.can_anchor_structures,
                has_npc_stations=EXCLUDED.has_npc_stations,
                residency_inference_allowed=EXCLUDED.residency_inference_allowed,
                constellation_id=EXCLUDED.constellation_id, star_id=EXCLUDED.star_id,
                position_x=EXCLUDED.position_x, position_y=EXCLUDED.position_y,
                position_z=EXCLUDED.position_z, radius=EXCLUDED.radius,
                security_status=EXCLUDED.security_status,
                effect_type_id=EXCLUDED.effect_type_id,
                ccp_reference_import_id=EXCLUDED.ccp_reference_import_id,
                source_version=EXCLUDED.source_version, source_url=EXCLUDED.source_url,
                imported_at=CURRENT_TIMESTAMP""",
            rows,
            template="(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'ccp_sde',%s,%s)",
            page_size=500,
        )
    if commit:
        connection.commit()
    return len(rows)
