import copy
from pathlib import Path

import pytest

from app.reference_data.bundled import load_bundled_anoik, load_bundled_ccp
from app.reference_data.catalog import validate_anoik_catalog


def test_bundled_reference_covers_the_same_j_space_systems() -> None:
    anoik, anoik_provenance = load_bundled_anoik()
    systems, classifications, ccp_provenance = load_bundled_ccp()
    assert len(anoik["systems"]) == 2604
    assert len(systems) == 2604
    assert len(classifications) > 50_000
    assert {item.solar_system_id for item in systems} == {
        item["solarSystemID"] for item in anoik["systems"].values()
    }
    thera = next(item for item in systems if item.solar_system_id == 31000005)
    assert thera.has_npc_stations is True
    assert thera.residency_inference_allowed is True
    assert all(system.residency_inference_allowed for system in systems if system.is_shattered)
    assert any(system.is_shattered and not system.can_anchor_structures for system in systems)
    assert anoik_provenance.source_version == "11"
    assert ccp_provenance.source_version == "3693310"


def test_bundled_reference_rejects_modified_source(tmp_path: Path) -> None:
    altered = tmp_path / "anoik.json"
    altered.write_text('{"version":11,"systems":{}}', encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        load_bundled_anoik(altered)


def test_anoik_catalog_rejects_unresolved_region_and_static() -> None:
    anoik, _ = load_bundled_anoik()
    systems, _, _ = load_bundled_ccp()
    validate_anoik_catalog(anoik, systems)
    broken_region = copy.deepcopy(anoik)
    broken_region["systems"]["J135703"]["regionID"] = 999999
    with pytest.raises(ValueError, match="region"):
        validate_anoik_catalog(broken_region, systems)
    broken_static = copy.deepcopy(anoik)
    broken_static["systems"]["J135703"]["statics"] = ["NOPE"]
    with pytest.raises(ValueError, match="static"):
        validate_anoik_catalog(broken_static, systems)


def test_anoik_catalog_rejects_shapes_that_break_reports() -> None:
    anoik, _ = load_bundled_anoik()
    systems, _, _ = load_bundled_ccp()
    broken_planet = copy.deepcopy(anoik)
    broken_planet["systems"]["J135703"]["cels"][1] = [7, 2016]
    with pytest.raises(ValueError, match="planet layout"):
        validate_anoik_catalog(broken_planet, systems)
    broken_effect = copy.deepcopy(anoik)
    broken_effect["effects"]["Red Giant"] = ["+30%"]
    with pytest.raises(ValueError, match="effect modifiers"):
        validate_anoik_catalog(broken_effect, systems)
