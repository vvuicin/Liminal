import json
import zipfile
from pathlib import Path

from app.importers.sde_types import classify_type, iter_type_classifications


def test_type_classification_covers_home_utility_and_structure_tiers() -> None:
    groups = {
        1: (6, "Hauler"),
        2: (65, "Citadel"),
        3: (23, "Control Tower"),
        8: (23, "Starbase Structure"),
        4: (6, "Battleship"),
        5: (65, "Refinery"),
        6: (65, "Engineering Complex"),
        7: (65, "Wreck"),
    }
    epithal = classify_type({"_key": 10, "groupID": 1, "name": {"en": "Epithal"}}, groups)
    fortizar = classify_type(
        {"_key": 11, "groupID": 2, "name": {"en": "Moreau Fortizar"}}, groups
    )
    tower = classify_type(
        {"_key": 12, "groupID": 3, "name": {"en": "Amarr Control Tower"}}, groups
    )
    pos_module = classify_type(
        {"_key": 13, "groupID": 8, "name": {"en": "Stasis Webification Battery"}},
        groups,
    )
    praxis = classify_type({"_key": 14, "groupID": 4, "name": {"en": "Praxis"}}, groups)
    athanor = classify_type({"_key": 15, "groupID": 5, "name": {"en": "Athanor"}}, groups)
    sotiyo = classify_type({"_key": 16, "groupID": 6, "name": {"en": "Sotiyo"}}, groups)
    wreck = classify_type({"_key": 17, "groupID": 7, "name": {"en": "Astrahus Wreck"}}, groups)

    assert epithal and epithal.is_home_utility_signal
    assert fortizar and fortizar.structure_tier == "high_residency"
    assert tower and tower.structure_tier == "medium_utility"
    assert pos_module and pos_module.structure_tier == "low_poco_pos"
    assert praxis and praxis.is_home_utility_signal and praxis.is_ratting_ship
    assert athanor and athanor.structure_tier == "high_residency"
    assert sotiyo and sotiyo.structure_tier == "high_residency"
    assert wreck and wreck.structure_tier is None


def test_sde_type_iterator_reads_groups_and_types_jsonl(tmp_path: Path) -> None:
    archive_path = tmp_path / "sde.zip"
    groups = json.dumps({"_key": 1, "categoryID": 6, "name": {"en": "Capsule"}})
    types = json.dumps({"_key": 670, "groupID": 1, "name": {"en": "Capsule"}})
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("groups.jsonl", groups + "\n")
        archive.writestr("types.jsonl", types + "\n")

    result = list(iter_type_classifications(archive_path))
    assert len(result) == 1
    assert result[0].is_pod and result[0].is_home_utility_signal
