"""Validate Anoik's complete static catalog before replacing local reference rows."""
from __future__ import annotations

from typing import Any

from app.importers.sde_wormholes import WormholeSystem


def validate_anoik_catalog(anoik: dict[str, Any], systems: list[WormholeSystem]) -> None:
    """Reject a partial or cross-source-inconsistent static snapshot."""
    for key in ("systems", "regions", "constellations", "wormholes", "effects",
                "celestialtypes", "wormholeclasses"):
        if not isinstance(anoik.get(key), dict) or not anoik[key]:
            raise ValueError(f"Anoik {key} catalog is missing or empty")
    if len(anoik["systems"]) != 2604 or len(anoik["regions"]) != 33:
        raise ValueError("Anoik system or region catalog is incomplete")
    by_id = {system.solar_system_id: system for system in systems}
    if len(by_id) != len(systems):
        raise ValueError("CCP system IDs are duplicated")
    anoik_ids: set[int] = set()
    constellation_regions: dict[int, int] = {}
    for name, record in anoik["systems"].items():
        if not isinstance(record, dict):
            raise TypeError(f"Anoik system {name} is malformed")
        system_id = record.get("solarSystemID")
        if not isinstance(system_id, int) or system_id in anoik_ids:
            raise ValueError(f"Anoik system ID is missing or duplicated: {name}")
        anoik_ids.add(system_id)
        if str(record.get("regionID")) not in anoik["regions"]:
            raise ValueError(f"Anoik region missing for {name}")
        constellation_id = record.get("constellationID")
        if str(constellation_id) not in anoik["constellations"]:
            raise ValueError(f"Anoik constellation missing for {name}")
        prior_region = constellation_regions.setdefault(constellation_id, record["regionID"])
        if prior_region != record["regionID"]:
            raise ValueError(f"Anoik constellation has conflicting regions: {constellation_id}")
        ccp = by_id.get(system_id)
        if ccp is None or ccp.region_id != record["regionID"] or ccp.constellation_id != constellation_id:
            raise ValueError(f"CCP/Anoik region or constellation mismatch: {name}")
        class_code = record.get("wormholeClass")
        if class_code not in anoik["wormholeclasses"]:
            raise ValueError(f"Anoik class missing for {name}")
        effect = record.get("effectName")
        if effect is not None and effect not in anoik["effects"]:
            raise ValueError(f"Anoik effect missing for {name}")
        if effect is not None:
            power = anoik["wormholeclasses"][class_code].get("effectPower")
            modifiers = anoik["effects"][effect]
            if not isinstance(modifiers, dict):
                raise ValueError(f"Anoik effect modifiers malformed: {effect}")
            if not isinstance(power, int) or not 1 <= power <= 6 or any(
                len(values) < power for values in modifiers.values()
                if isinstance(values, list)
            ):
                raise ValueError(f"Anoik effect power or modifiers malformed for {name}")
        statics = record.get("statics")
        if not isinstance(statics, list) or not statics or len(statics) != len(set(statics)):
            raise ValueError(f"Anoik statics malformed for {name}")
        if any(code not in anoik["wormholes"] for code in statics):
            raise ValueError(f"Anoik static code missing for {name}")
        cels = record.get("cels")
        if not isinstance(cels, list) or not cels or not isinstance(cels[0], list) or cels[0][0] != 6:
            raise ValueError(f"Anoik celestial layout missing star for {name}")
        for celestial in cels:
            if not isinstance(celestial, list) or len(celestial) < 2 or celestial[0] not in {6, 7, 8}:
                raise ValueError(f"Anoik celestial layout malformed for {name}")
            if celestial[0] == 7 and (
                len(celestial) < 6 or not isinstance(celestial[5], int)
                or (len(celestial) > 6 and not isinstance(celestial[6], int))
            ):
                raise ValueError(f"Anoik planet layout malformed for {name}")
            if celestial[0] == 8 and len(celestial) < 8:
                raise ValueError(f"Anoik moon layout malformed for {name}")
            if celestial[0] in {6, 7} and str(celestial[1]) not in anoik["celestialtypes"]:
                raise ValueError(f"Anoik celestial type missing for {name}")
    if anoik_ids != set(by_id):
        raise ValueError("CCP/Anoik system ID mismatch")
    for code, definition in anoik["wormholes"].items():
        if (not isinstance(definition, dict) or
                (definition.get("dest") is not None and definition["dest"] not in anoik["wormholeclasses"]) or
                (definition.get("src") is not None and not isinstance(definition["src"], list))):
            raise ValueError(f"Anoik wormhole definition malformed: {code}")
        if any(source not in anoik["wormholeclasses"] for source in (definition.get("src") or [])):
            raise ValueError(f"Anoik wormhole source class missing: {code}")
    for name, modifiers in anoik["effects"].items():
        if not isinstance(modifiers, dict) or any(
            not isinstance(values, list) or not all(isinstance(value, str) for value in values)
            for values in modifiers.values()
        ):
            raise ValueError(f"Anoik effect modifiers malformed: {name}")
