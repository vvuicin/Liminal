import json
import zipfile

from app.importers.sde_wormholes import (
    iter_wormhole_systems,
    load_wormhole_celestials,
    parse_solar_system,
)


def record(**overrides):
    base = {"_key": 31000010, "name": {"en": "J123456"}, "regionID": 11000001}
    base.update(overrides)
    return base


def test_thera_is_nonanchorable_but_residency_eligible():
    system = parse_solar_system(record(_key=31000005, name={"en": "Thera"}, regionID=11000031, visualEffect="THERA", disallowedAnchorCategories=[65]))
    assert system and not system.can_anchor_structures and system.has_npc_stations and system.residency_inference_allowed


def test_ordinary_wormhole_system_is_residency_eligible():
    system = parse_solar_system(record())
    assert system and not system.has_npc_stations and system.residency_inference_allowed


def test_j105934_uses_the_ordinary_system_path():
    system = parse_solar_system(
        record(
            _key=31002487,
            name={"en": "J105934"},
            regionID=11000030,
            wormholeClassID=6,
        ),
        effect="Magnetar",
        effect_type_id=30574,
    )
    assert system
    assert system.wormhole_class == 6
    assert system.effect == "Magnetar"
    assert system.can_anchor_structures
    assert not system.has_npc_stations
    assert system.residency_inference_allowed


def test_shattered_c13_and_kspace_rules():
    shattered = parse_solar_system(record(visualEffect="SHATTEREDWORMHOLE_OVERLAY", disallowedAnchorCategories=[65]))
    c13 = parse_solar_system(record(wormholeClassID=13, disallowedAnchorCategories=[65]))
    assert shattered and shattered.is_shattered and not shattered.can_anchor_structures
    assert shattered.residency_inference_allowed
    assert c13 and c13.is_shattered and not c13.can_anchor_structures
    assert c13.residency_inference_allowed
    assert parse_solar_system(record(regionID=10000002)) is None


def test_archive_resolves_inherited_class_and_secondary_sun_effect(tmp_path):
    archive_path = tmp_path / "sde.zip"
    records = {
        "mapRegions.jsonl": [
            {"_key": 11000030, "wormholeClassID": 6},
        ],
        "mapConstellations.jsonl": [
            {"_key": 21000298, "regionID": 11000030},
        ],
        "mapSecondarySuns.jsonl": [
            {"_key": 1, "solarSystemID": 31000010, "typeID": 30574},
        ],
        "mapSolarSystems.jsonl": [
            {
                "_key": 31000010,
                "name": {"en": "J123456"},
                "regionID": 11000030,
                "constellationID": 21000298,
            }
        ],
    }
    with zipfile.ZipFile(archive_path, "w") as archive:
        for name, rows in records.items():
            archive.writestr(name, "\n".join(json.dumps(row) for row in rows) + "\n")
    systems = list(iter_wormhole_systems(archive_path))
    assert len(systems) == 1
    assert systems[0].wormhole_class == 6
    assert systems[0].effect == "Magnetar"
    assert systems[0].effect_type_id == 30574


def test_archive_loads_ccp_celestial_hierarchy_and_type_names(tmp_path):
    archive_path = tmp_path / "sde.zip"
    records = {
        "mapSolarSystems.jsonl": [
            {
                "_key": 31000010,
                "name": {"en": "J123456"},
                "regionID": 11000001,
                "starID": 40000001,
            }
        ],
        "mapStars.jsonl": [
            {
                "_key": 40000001,
                "solarSystemID": 31000010,
                "typeID": 45035,
                "radius": 123.0,
            }
        ],
        "mapPlanets.jsonl": [
            {
                "_key": 40000002,
                "solarSystemID": 31000010,
                "typeID": 2016,
                "orbitID": 40000001,
                "celestialIndex": 1,
                "position": {"x": 1.0, "y": 2.0, "z": 3.0},
                "attributes": {"population": False},
            }
        ],
        "mapMoons.jsonl": [
            {
                "_key": 40000003,
                "solarSystemID": 31000010,
                "typeID": 14,
                "orbitID": 40000002,
                "celestialIndex": 1,
                "orbitIndex": 1,
                "statistics": {"temperature": 100.0},
            }
        ],
        "mapAsteroidBelts.jsonl": [],
        "npcStations.jsonl": [
            {
                "_key": 60000001,
                "solarSystemID": 31000010,
                "typeID": 34325,
                "orbitID": 40000002,
                "ownerID": 1000159,
                "position": {"x": 4.0, "y": 5.0, "z": 6.0},
            }
        ],
        "types.jsonl": [
            {"_key": 45035, "name": {"en": "Sun F0"}},
            {"_key": 2016, "name": {"en": "Planet (Barren)"}},
            {"_key": 14, "name": {"en": "Moon"}},
            {"_key": 34325, "name": {"en": "Thera Station"}},
        ],
    }
    with zipfile.ZipFile(archive_path, "w") as archive:
        for name, rows in records.items():
            archive.writestr(name, "\n".join(json.dumps(row) for row in rows) + "\n")

    celestials = load_wormhole_celestials(archive_path)
    assert [item.kind for item in celestials] == ["star", "planet", "moon", "npc_station"]
    assert celestials[1].type_name == "Planet (Barren)"
    assert celestials[1].orbit_id == 40000001
    assert (celestials[1].position_x, celestials[1].position_y, celestials[1].position_z) == (
        1.0,
        2.0,
        3.0,
    )
    assert celestials[2].statistics == {"temperature": 100.0}
    assert celestials[3].attributes["ownerID"] == 1000159
