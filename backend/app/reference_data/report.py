"""Build source-labeled, stable system reference details for public reports."""
from __future__ import annotations

from typing import Any


def _connection_type(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "code": row[0],
        "destination_class": row[1],
        "source_classes": row[2],
        "lifetime_hours": row[3],
        "max_jump_mass_kg": row[4],
        "total_mass_kg": row[5],
        "mass_regeneration_kg": row[6],
    }


def load_wormhole_type(cursor: Any, code: str) -> dict[str, Any] | None:
    cursor.execute(
        """SELECT wormhole_code,destination_class,source_classes,lifetime_hours,
                  max_mass_per_jump_kg,total_mass_kg,mass_regeneration_kg
           FROM wormhole_types WHERE wormhole_code=%s""",
        (code.upper(),),
    )
    row = cursor.fetchone()
    return _connection_type(row) if row else None


def load_system_reference(cursor: Any, solar_system_id: int) -> dict[str, Any] | None:
    """Return a schematic Anoik view plus exact CCP records when installed."""
    cursor.execute(
        """SELECT system.j_name,system.effect,region.region_name,
                  constellation.constellation_name,definition.class_code,
                  definition.title,definition.effect_power,reference.celestials,
                  import.source_version,import.source_url,import.retrieved_at,import.imported_at
           FROM wormhole_system_reference AS reference
           JOIN wormhole_systems AS system USING(solar_system_id)
           JOIN wormhole_regions AS region USING(region_id)
           JOIN wormhole_constellations AS constellation USING(constellation_id)
           JOIN wormhole_class_definitions AS definition USING(class_code)
           JOIN reference_imports AS import ON import.reference_import_id=reference.reference_import_id
           WHERE reference.solar_system_id=%s""",
        (solar_system_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    (system_name, effect_name, region_name, constellation_name, class_code,
     class_title, effect_power, celestials, version, source_url, retrieved_at,
     imported_at) = row
    cursor.execute("SELECT type_id,type_name FROM wormhole_celestial_types")
    type_names = dict(cursor.fetchall())
    star_entry = next((item for item in celestials if item[0] == 6), None)
    planets = [
        {
            "orbit": item[5],
            "type_id": item[1],
            "type_name": type_names.get(item[1], "Unknown planet"),
            "moon_count": item[6] if len(item) > 6 else 0,
        }
        for item in celestials if item[0] == 7
    ]
    cursor.execute(
        "SELECT modifiers_by_class FROM wormhole_effects WHERE effect_name=%s",
        (effect_name,),
    )
    effect_row = cursor.fetchone()
    modifiers: dict[str, str] = {}
    if effect_row and effect_power:
        modifiers = {
            name: values[effect_power - 1]
            for name, values in effect_row[0].items()
            if isinstance(values, list) and len(values) >= effect_power
        }
    cursor.execute(
        """SELECT type.wormhole_code,type.destination_class,type.source_classes,
                  type.lifetime_hours,type.max_mass_per_jump_kg,type.total_mass_kg,
                  type.mass_regeneration_kg
           FROM wormhole_system_statics AS static
           JOIN wormhole_types AS type USING(wormhole_code)
           WHERE static.solar_system_id=%s ORDER BY static.ordinal""",
        (solar_system_id,),
    )
    statics = [_connection_type(item) for item in cursor.fetchall()]
    cursor.execute(
        """SELECT wormhole_code,destination_class,source_classes,lifetime_hours,
                  max_mass_per_jump_kg,total_mass_kg,mass_regeneration_kg
           FROM wormhole_types
           WHERE is_static IS FALSE AND %s=ANY(source_classes)
           ORDER BY wormhole_code""",
        (class_code,),
    )
    wanderers = [_connection_type(item) for item in cursor.fetchall()]
    cursor.execute(
        """SELECT celestial_id,kind,type_name,orbit_id,celestial_index,orbit_index,
                  position_x,position_y,position_z
           FROM wormhole_celestials WHERE solar_system_id=%s
             AND kind IN ('star','planet','moon')
           ORDER BY kind,celestial_index,orbit_index,celestial_id""",
        (solar_system_id,),
    )
    exact_celestials = [
        {
            "celestial_id": item[0], "kind": item[1], "type_name": item[2],
            "orbit_id": item[3], "celestial_index": item[4], "orbit_index": item[5],
            "position": {"x": item[6], "y": item[7], "z": item[8]},
        }
        for item in cursor.fetchall()
    ]
    cursor.execute(
        """SELECT source_name,last_status,last_attempt_at,last_success_at,last_error
           FROM reference_refresh_state ORDER BY source_name"""
    )
    refresh_status = [
        {"source_name": item[0], "status": item[1], "last_attempt_at": item[2],
         "last_success_at": item[3], "last_error": item[4]}
        for item in cursor.fetchall()
    ]
    return {
        "system_name": system_name,
        "region_name": region_name,
        "constellation_name": constellation_name,
        "class_code": class_code,
        "class_title": class_title,
        "effect_name": effect_name,
        "effect_modifiers": modifiers,
        "statics": statics,
        "possible_wanderers": wanderers,
        "wanderer_basis": "Connection types whose listed source class includes this system class; these are not observed exits.",
        "star": ({"type_id": star_entry[1], "type_name": type_names.get(star_entry[1])}
                 if star_entry else None),
        "planets": planets,
        "planet_count": len(planets),
        "moon_count": sum(item["moon_count"] for item in planets),
        "map_precision": "schematic",
        "exact_celestials": exact_celestials,
        "refresh_status": refresh_status,
        "source": {
            "name": "anoik", "version": version, "url": source_url,
            "retrieved_at": retrieved_at, "imported_at": imported_at,
        },
    }
