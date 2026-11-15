"""Atomic local and online Anoik reference imports."""
from __future__ import annotations

from typing import Any

from psycopg2.extensions import connection as Connection
from psycopg2.extras import Json, execute_values

from app.importers.sde_types import upsert_type_classifications
from app.importers.sde_wormholes import WormholeSystem, upsert_wormhole_systems
from app.importers.wormhole_reference import (
    SourceProvenance,
    _import_anoik,
    _record_import,
)
from app.reference_data.bundled import load_bundled_anoik, load_bundled_ccp
from app.reference_data.catalog import validate_anoik_catalog


def _database_systems(connection: Connection) -> list[WormholeSystem]:
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT solar_system_id,j_name,region_id,wormhole_class,effect,
                      is_shattered,can_anchor_structures,has_npc_stations,
                      residency_inference_allowed,constellation_id,star_id,
                      position_x,position_y,position_z,radius,security_status,effect_type_id
               FROM wormhole_systems"""
        )
        return [WormholeSystem(*row) for row in cursor.fetchall()]


def import_anoik_catalog(
    connection: Connection,
    anoik: dict[str, Any],
    provenance: SourceProvenance,
    *,
    commit: bool = True,
) -> None:
    """Replace all Anoik-owned rows in one transaction after full validation."""
    systems = _database_systems(connection)
    validate_anoik_catalog(anoik, systems)
    if str(anoik["version"]) != provenance.source_version:
        raise ValueError("Anoik version does not match provenance")
    constellation_regions = {
        record["constellationID"]: record["regionID"]
        for record in anoik["systems"].values()
    }
    try:
        with connection.cursor() as cursor:
            reference_id = _record_import(
                cursor, provenance,
                {key: len(anoik[key]) for key in (
                    "systems", "regions", "constellations", "wormholes", "effects",
                    "celestialtypes", "wormholeclasses",
                )},
            )
            cursor.execute("DELETE FROM wormhole_system_reference")
            cursor.execute("DELETE FROM wormhole_constellations")
            cursor.execute("DELETE FROM wormhole_regions")
            cursor.execute("DELETE FROM wormhole_class_definitions")
            cursor.execute("DELETE FROM wormhole_celestial_types")
            execute_values(
                cursor,
                """INSERT INTO wormhole_regions
                   (region_id,region_name,reference_import_id) VALUES %s""",
                [(int(key), name, reference_id) for key, name in anoik["regions"].items()],
            )
            execute_values(
                cursor,
                """INSERT INTO wormhole_constellations
                   (constellation_id,region_id,constellation_name,reference_import_id) VALUES %s""",
                [(int(key), constellation_regions[int(key)], name, reference_id)
                 for key, name in anoik["constellations"].items()],
            )
            execute_values(
                cursor,
                """INSERT INTO wormhole_class_definitions
                   (class_code,wormhole_class_id,title,effect_power,color,reference_import_id) VALUES %s""",
                [(code, data.get("wormholeClassID"), data["title"],
                  data.get("effectPower"), data.get("color"), reference_id)
                 for code, data in anoik["wormholeclasses"].items()],
            )
            execute_values(
                cursor,
                """INSERT INTO wormhole_celestial_types
                   (type_id,type_name,group_id,color,reference_import_id) VALUES %s""",
                [(int(key), data["typeName"], data["groupID"], data.get("color"), reference_id)
                 for key, data in anoik["celestialtypes"].items()],
            )
            execute_values(
                cursor,
                """INSERT INTO wormhole_system_reference
                   (solar_system_id,anoik_name,class_code,celestials,reference_import_id) VALUES %s""",
                [(data["solarSystemID"], name, data["wormholeClass"], Json(data["cels"]), reference_id)
                 for name, data in anoik["systems"].items()],
                page_size=500,
            )
            _import_anoik(cursor, anoik, reference_id)
        if commit:
            connection.commit()
    except Exception:
        connection.rollback()
        raise


def import_bundled_reference(connection: Connection, *, commit: bool = True) -> None:
    """Use the packaged baseline on fresh installs and backfill Anoik on upgrades."""
    anoik, anoik_provenance = load_bundled_anoik()
    systems, classifications, ccp_provenance = load_bundled_ccp()
    validate_anoik_catalog(anoik, systems)
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM wormhole_systems")
        system_count = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM eve_type_classifications")
        type_count = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM wormhole_system_reference")
        anoik_count = cursor.fetchone()[0]
        cursor.execute("SELECT EXISTS(SELECT 1 FROM reference_imports WHERE source_name='ccp_sde')")
        has_ccp_import = cursor.fetchone()[0]
    ccp_ready = system_count == 2604 and type_count >= 50_000 and has_ccp_import
    if ccp_ready and anoik_count == 2604:
        return
    try:
        if not ccp_ready:
            with connection.cursor() as cursor:
                reference_id = _record_import(
                    cursor, ccp_provenance,
                    {"systems": len(systems), "classifications": len(classifications)},
                )
            upsert_wormhole_systems(
                connection, iter(systems), ccp_provenance.source_version,
                ccp_provenance.source_url, reference_import_id=reference_id,
                commit=False,
            )
            upsert_type_classifications(
                connection, iter(classifications), source_version=ccp_provenance.source_version,
                commit=False,
            )
        if anoik_count != 2604:
            import_anoik_catalog(connection, anoik, anoik_provenance, commit=False)
        if commit:
            connection.commit()
    except Exception:
        connection.rollback()
        raise
