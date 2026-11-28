from dataclasses import replace

from app.history.ruleset import current_ruleset_id, target_ruleset_id
from app.reference_data.bundled import load_bundled_ccp
from app.reference_data.refresh import scoring_reference_changed


def test_reference_generation_changes_replay_target() -> None:
    class Cursor:
        def __init__(self, value):
            self.value = value

        def execute(self, *_args):
            pass

        def fetchone(self):
            return (self.value,)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class Connection:
        def __init__(self, value):
            self.value = value

        def cursor(self):
            return Cursor(self.value)

    assert target_ruleset_id(Connection(0)) == current_ruleset_id()
    assert target_ruleset_id(Connection(2)) == current_ruleset_id() + "-ref2"


def test_cosmetic_ccp_change_does_not_trigger_history_replay() -> None:
    systems, classifications, _ = load_bundled_ccp()
    system = systems[0]
    classification = classifications[0]
    assert not scoring_reference_changed(
        {system.solar_system_id: system}, {classification.type_id: classification},
        [replace(system, j_name="Renamed")], [replace(classification, type_name="Renamed")],
    )
    assert scoring_reference_changed(
        {system.solar_system_id: system}, {classification.type_id: classification},
        [replace(system, residency_inference_allowed=not system.residency_inference_allowed)],
        [classification],
    )


def test_new_unused_type_does_not_replay_but_used_scoring_type_does() -> None:
    systems, classifications, _ = load_bundled_ccp()
    system = systems[0]
    old = classifications[0]
    new = replace(old, type_id=99213, group_id=1950, type_name="SKIN")
    before = {system.solar_system_id: system}, {old.type_id: old}
    assert not scoring_reference_changed(*before, [system], [old, new], used_type_ids=set())
    assert not scoring_reference_changed(*before, [system], [old, new], used_type_ids={new.type_id})
    utility = replace(new, is_home_utility_signal=True)
    assert scoring_reference_changed(*before, [system], [old, utility], used_type_ids={utility.type_id})
    assert not scoring_reference_changed(*before, [system], [old, utility], used_type_ids=set())
    assert scoring_reference_changed(
        *before, [replace(system, is_shattered=not system.is_shattered)], [old, new],
        used_type_ids=set(),
    )
