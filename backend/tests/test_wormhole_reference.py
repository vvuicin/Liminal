import copy

import pytest

from app.importers.sde_wormholes import WormholeCelestial, parse_solar_system
from app.importers.wormhole_reference import validate_reference_payload


def _system():
    return parse_solar_system(
        {
            "_key": 31000010,
            "name": {"en": "J123456"},
            "regionID": 11000001,
            "wormholeClassID": 1,
        }
    )


def _celestial():
    return WormholeCelestial(
        celestial_id=40000001,
        solar_system_id=31000010,
        kind="star",
        type_id=45035,
        type_name="Sun F0",
        orbit_id=None,
        celestial_index=None,
        orbit_index=None,
        position_x=0,
        position_y=0,
        position_z=0,
        radius=1,
        attributes={},
        statistics={},
    )


def _anoik():
    return {
        "version": 11,
        "systems": {
            "J123456": {"solarSystemID": 31000010, "statics": ["A239"]},
        },
        "wormholes": {
            "A239": {"static": True, "dest": "ls"},
        },
        "effects": {},
    }


def test_reference_validation_accepts_permanent_static_definition():
    validate_reference_payload(
        [_system()], [_celestial()], _anoik(), require_complete_universe=False
    )


def test_reference_validation_joins_by_id_and_allows_assigned_wandering_type():
    anoik = _anoik()
    anoik["systems"] = {
        "Older Supplemental Name": {
            "solarSystemID": 31000010,
            "statics": ["A239"],
        }
    }
    anoik["wormholes"]["A239"]["static"] = False
    validate_reference_payload(
        [_system()], [_celestial()], anoik, require_complete_universe=False
    )


@pytest.mark.parametrize("mutation", ["undefined", "missing_destination", "missing_layout"])
def test_reference_validation_fails_closed(mutation):
    anoik = copy.deepcopy(_anoik())
    celestials = [_celestial()]
    if mutation == "undefined":
        anoik["systems"]["J123456"]["statics"] = ["NOPE"]
    elif mutation == "missing_destination":
        anoik["wormholes"]["A239"]["dest"] = None
    else:
        celestials = []
    with pytest.raises(ValueError):
        validate_reference_payload(
            [_system()], celestials, anoik, require_complete_universe=False
        )
