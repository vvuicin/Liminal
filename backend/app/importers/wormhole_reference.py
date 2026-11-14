"""Atomic import of CCP celestial layout plus supplemental wormhole statics."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from psycopg2.extensions import connection as Connection
from psycopg2.extras import Json, execute_values

from app.importers.sde_wormholes import (
    WormholeCelestial,
    WormholeSystem,
    iter_wormhole_systems,
    load_wormhole_celestials,
    upsert_wormhole_systems,
)

EXPECTED_SYSTEM_COUNT = 2604
EFFECT_NAME_ALIASES = {"Wolf-Rayet Star": "Wolf-Rayet"}


@dataclass(frozen=True)
class SourceProvenance:
    source_name: str
    source_version: str
    source_url: str
    payload_sha256: str
    retrieved_at: datetime
    http_etag: str | None = None
    http_last_modified: str | None = None


@dataclass(frozen=True)
class ReferenceImportResult:
    systems: int
    celestials: int
    wormhole_types: int
    static_assignments: int
    effects: int


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_anoik_payload(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict) or not isinstance(payload.get("version"), int):
        raise TypeError("Anoik payload must contain an integer version")
    for key in ("systems", "wormholes", "effects"):
        if not isinstance(payload.get(key), dict):
            raise TypeError(f"Anoik payload is missing {key}")
    return payload


def validate_reference_payload(
    systems: list[WormholeSystem],
    celestials: list[WormholeCelestial],
    anoik: dict[str, Any],
    *,
    require_complete_universe: bool = True,
) -> None:
    ccp_by_id = {system.solar_system_id: system for system in systems}
    if len(ccp_by_id) != len(systems):
        raise ValueError("CCP SDE contains duplicate J-space system IDs")
    if require_complete_universe and len(systems) != EXPECTED_SYSTEM_COUNT:
        raise ValueError(f"Expected {EXPECTED_SYSTEM_COUNT} J-space systems, got {len(systems)}")

    anoik_by_id: dict[int, tuple[str, dict[str, Any]]] = {}
    referenced_codes: set[str] = set()
    for name, record in anoik["systems"].items():
        if not isinstance(record, dict) or not isinstance(record.get("solarSystemID"), int):
            raise TypeError(f"Anoik system {name!r} has no numeric solarSystemID")
        system_id = record["solarSystemID"]
        if system_id in anoik_by_id:
            raise ValueError(f"Anoik duplicates solar system ID {system_id}")
        statics = record.get("statics")
        if not isinstance(statics, list) or not statics or not all(isinstance(code, str) for code in statics):
            raise ValueError(f"Anoik system {name} has no valid statics")
        if len(statics) != len(set(statics)):
            raise ValueError(f"Anoik system {name} repeats a static")
        referenced_codes.update(statics)
        anoik_by_id[system_id] = (name, record)

    if set(anoik_by_id) != set(ccp_by_id):
        missing = sorted(set(ccp_by_id) - set(anoik_by_id))[:5]
        extra = sorted(set(anoik_by_id) - set(ccp_by_id))[:5]
        raise ValueError(f"CCP/Anoik system ID mismatch; missing={missing}, extra={extra}")
    # CCP names are authoritative. Supplemental names may legitimately lag CCP
    # renames (the five Drifter systems were renamed after Anoik v11), so all
    # joins below use immutable numeric solar-system IDs.

    undefined_codes = referenced_codes - set(anoik["wormholes"])
    if undefined_codes:
        raise ValueError(f"Undefined static codes: {sorted(undefined_codes)}")
    for code in referenced_codes:
        definition = anoik["wormholes"][code]
        # The definition-level `static` flag describes the type's general
        # spawning behavior. A type such as D792 can still be assigned as a
        # particular system's permanent static, so the system assignment is
        # authoritative here.
        if not definition.get("dest"):
            raise ValueError(f"Referenced code {code} has no destination class")

    celestial_ids: set[int] = set()
    celestial_systems: set[int] = set()
    for celestial in celestials:
        if celestial.celestial_id in celestial_ids:
            raise ValueError(f"Duplicate celestial ID {celestial.celestial_id}")
        if celestial.solar_system_id not in ccp_by_id:
            raise ValueError(f"Celestial {celestial.celestial_id} is outside J-space")
        celestial_ids.add(celestial.celestial_id)
        celestial_systems.add(celestial.solar_system_id)
    missing_layout = set(ccp_by_id) - celestial_systems
    if missing_layout:
        raise ValueError(f"Systems missing CCP celestial layout: {sorted(missing_layout)[:5]}")


def _record_import(
    cursor: Any,
    provenance: SourceProvenance,
    record_counts: dict[str, int],
) -> int:
    cursor.execute(
        """INSERT INTO reference_imports
           (source_name,source_version,source_url,payload_sha256,http_etag,
            http_last_modified,retrieved_at,record_counts)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (source_name,source_version,payload_sha256) DO UPDATE SET
             source_url=EXCLUDED.source_url,
             http_etag=COALESCE(EXCLUDED.http_etag,reference_imports.http_etag),
             http_last_modified=COALESCE(EXCLUDED.http_last_modified,reference_imports.http_last_modified),
             retrieved_at=EXCLUDED.retrieved_at,
             record_counts=EXCLUDED.record_counts,
             imported_at=CURRENT_TIMESTAMP
           RETURNING reference_import_id""",
        (
            provenance.source_name,
            provenance.source_version,
            provenance.source_url,
            provenance.payload_sha256,
            provenance.http_etag,
            provenance.http_last_modified,
            provenance.retrieved_at,
            Json(record_counts),
        ),
    )
    return cursor.fetchone()[0]


def _import_celestials(
    cursor: Any,
    celestials: list[WormholeCelestial],
    reference_import_id: int,
) -> None:
    cursor.execute("DELETE FROM wormhole_celestials")
    rows = [
        (
            item.celestial_id,
            item.solar_system_id,
            item.kind,
            item.type_id,
            item.type_name,
            item.orbit_id,
            item.celestial_index,
            item.orbit_index,
            item.position_x,
            item.position_y,
            item.position_z,
            item.radius,
            Json(item.attributes),
            Json(item.statistics),
            reference_import_id,
        )
        for item in celestials
    ]
    execute_values(
        cursor,
        """INSERT INTO wormhole_celestials
           (celestial_id,solar_system_id,kind,type_id,type_name,orbit_id,
            celestial_index,orbit_index,position_x,position_y,position_z,radius,
            attributes,statistics,reference_import_id) VALUES %s""",
        rows,
        page_size=1000,
    )


def _import_anoik(cursor: Any, anoik: dict[str, Any], reference_import_id: int) -> tuple[int, int, int]:
    cursor.execute("DELETE FROM wormhole_system_statics")
    cursor.execute("DELETE FROM wormhole_types")
    type_rows = []
    for code, definition in sorted(anoik["wormholes"].items()):
        type_rows.append(
            (
                code,
                definition.get("typeID"),
                definition.get("dest"),
                definition.get("src") or [],
                definition.get("static"),
                definition.get("lifetime"),
                definition.get("max_mass_per_jump"),
                definition.get("total_mass"),
                definition.get("mass_regen"),
                definition.get("sibling_groups") or [],
                reference_import_id,
            )
        )
    execute_values(
        cursor,
        """INSERT INTO wormhole_types
           (wormhole_code,type_id,destination_class,source_classes,is_static,
            lifetime_hours,max_mass_per_jump_kg,total_mass_kg,mass_regeneration_kg,
            sibling_groups,reference_import_id) VALUES %s""",
        type_rows,
    )

    static_rows = []
    for _name, system in sorted(anoik["systems"].items()):
        system_id = system["solarSystemID"]
        statics = system["statics"]
        for ordinal, code in enumerate(statics, start=1):
            static_rows.append((system_id, code, ordinal, reference_import_id))
        cursor.execute(
            """UPDATE wormhole_systems
               SET statics=%s, supplemental_reference_import_id=%s
               WHERE solar_system_id=%s""",
            (Json(statics), reference_import_id, system_id),
        )
    execute_values(
        cursor,
        """INSERT INTO wormhole_system_statics
           (solar_system_id,wormhole_code,ordinal,reference_import_id) VALUES %s""",
        static_rows,
        page_size=1000,
    )

    cursor.execute("DELETE FROM wormhole_effects")
    effect_rows = [
        (EFFECT_NAME_ALIASES.get(name, name), Json(modifiers), reference_import_id)
        for name, modifiers in sorted(anoik["effects"].items())
    ]
    execute_values(
        cursor,
        """INSERT INTO wormhole_effects
           (effect_name,modifiers_by_class,reference_import_id) VALUES %s""",
        effect_rows,
    )
    return len(type_rows), len(static_rows), len(effect_rows)


def import_complete_reference(
    connection: Connection,
    *,
    sde_path: Path,
    anoik_path: Path,
    sde_provenance: SourceProvenance,
    anoik_provenance: SourceProvenance,
    require_complete_universe: bool = True,
) -> ReferenceImportResult:
    """Validate both snapshots first, then replace reference rows in one transaction."""
    systems = list(iter_wormhole_systems(sde_path))
    celestials = load_wormhole_celestials(sde_path)
    anoik = load_anoik_payload(anoik_path)
    if str(anoik["version"]) != anoik_provenance.source_version:
        raise ValueError("Anoik payload version does not match declared provenance")
    validate_reference_payload(
        systems,
        celestials,
        anoik,
        require_complete_universe=require_complete_universe,
    )

    try:
        with connection.cursor() as cursor:
            ccp_import_id = _record_import(
                cursor,
                sde_provenance,
                {"systems": len(systems), "celestials": len(celestials)},
            )
            anoik_import_id = _record_import(
                cursor,
                anoik_provenance,
                {
                    "systems": len(anoik["systems"]),
                    "wormhole_types": len(anoik["wormholes"]),
                    "effects": len(anoik["effects"]),
                },
            )
        upsert_wormhole_systems(
            connection,
            iter(systems),
            sde_provenance.source_version,
            sde_provenance.source_url,
            reference_import_id=ccp_import_id,
            commit=False,
        )
        with connection.cursor() as cursor:
            _import_celestials(cursor, celestials, ccp_import_id)
            wormhole_type_count, static_count, effect_count = _import_anoik(
                cursor, anoik, anoik_import_id
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return ReferenceImportResult(
        systems=len(systems),
        celestials=len(celestials),
        wormhole_types=wormhole_type_count,
        static_assignments=static_count,
        effects=effect_count,
    )


def import_ccp_reference(
    connection: Connection,
    sde_path: Path,
    provenance: SourceProvenance,
) -> tuple[int, int]:
    """Atomically replace the official CCP reference foundation only."""
    systems = list(iter_wormhole_systems(sde_path))
    celestials = load_wormhole_celestials(sde_path)
    # CCP data is authoritative for systems and layout; supplement-only static
    # definitions are intentionally not required during first-run bootstrap.
    if len(systems) != EXPECTED_SYSTEM_COUNT:
        raise ValueError(f"Expected {EXPECTED_SYSTEM_COUNT} J-space systems, got {len(systems)}")
    try:
        with connection.cursor() as cursor:
            reference_id = _record_import(cursor, provenance, {"systems": len(systems), "celestials": len(celestials)})
        upsert_wormhole_systems(connection, iter(systems), provenance.source_version, provenance.source_url, reference_import_id=reference_id, commit=False)
        with connection.cursor() as cursor:
            _import_celestials(cursor, celestials, reference_id)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return len(systems), len(celestials)


def import_anoik_enrichment(
    connection: Connection,
    anoik_path: Path,
    provenance: SourceProvenance,
) -> tuple[int, int, int]:
    """Atomically add optional static definitions to an existing CCP foundation."""
    anoik = load_anoik_payload(anoik_path)
    if str(anoik["version"]) != provenance.source_version:
        raise ValueError("Anoik payload version does not match declared provenance")
    try:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT solar_system_id,j_name,region_id,wormhole_class,effect,
                                     is_shattered,can_anchor_structures,has_npc_stations,
                                     residency_inference_allowed,constellation_id,star_id,
                                     position_x,position_y,position_z,radius,security_status,
                                     effect_type_id
                              FROM wormhole_systems""")
            systems = [WormholeSystem(*row) for row in cursor.fetchall()]
            cursor.execute("SELECT celestial_id,solar_system_id,kind,type_id,type_name,orbit_id,celestial_index,orbit_index,position_x,position_y,position_z,radius,attributes,statistics FROM wormhole_celestials")
            celestials = [WormholeCelestial(*row) for row in cursor.fetchall()]
        validate_reference_payload(systems, celestials, anoik)
        with connection.cursor() as cursor:
            reference_id = _record_import(cursor, provenance, {"systems": len(anoik["systems"]), "wormhole_types": len(anoik["wormholes"]), "effects": len(anoik["effects"])})
            counts = _import_anoik(cursor, anoik, reference_id)
        connection.commit()
        return counts
    except Exception:
        connection.rollback()
        raise
