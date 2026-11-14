from app.evictions.correlation import (
    CorrelationKind,
    ResidentCandidate,
    StructureLoss,
    StructureTier,
    correlate_structure_loss,
)


def _resident(corporation_id: int, alliance_id: int | None = None) -> ResidentCandidate:
    return ResidentCandidate(corporation_id, alliance_id, 82.0, 0.91)


def test_direct_resident_owner_has_first_priority() -> None:
    result = correlate_structure_loss(
        StructureLoss(1, 31000001, 2000001, 99000001, StructureTier.HIGH_RESIDENCY),
        (_resident(2000001, 99000001), _resident(2000002, 99000001)),
    )

    assert result.kind is CorrelationKind.DIRECT_RESIDENT_OWNER
    assert result.affected_corporation_id == 2000001
    assert result.eligible_for_assessment is True


def test_holding_corp_uses_same_alliance_resident_before_co_defender() -> None:
    result = correlate_structure_loss(
        StructureLoss(
            2, 31000001, 2000100, 99000001, StructureTier.HIGH_RESIDENCY,
            co_defender_corp_ids=(2000002,),
        ),
        (_resident(2000002, 99000002), _resident(2000001, 99000001)),
    )

    assert result.kind is CorrelationKind.SAME_ALLIANCE_RESIDENT
    assert result.affected_corporation_id == 2000001


def test_high_residency_holding_corp_can_use_co_defender() -> None:
    result = correlate_structure_loss(
        StructureLoss(
            3, 31000001, 2000100, None, StructureTier.HIGH_RESIDENCY,
            co_defender_corp_ids=(2000002,),
        ),
        (_resident(2000002),),
    )

    assert result.kind is CorrelationKind.CO_DEFENDER_RESIDENT
    assert result.affected_corporation_id == 2000002


def test_pos_control_tower_holding_corp_can_use_co_defender() -> None:
    result = correlate_structure_loss(
        StructureLoss(
            30, 31000001, 2000100, None, StructureTier.MEDIUM_UTILITY,
            co_defender_corp_ids=(2000002,),
        ),
        (_resident(2000002),),
    )

    assert result.kind is CorrelationKind.CO_DEFENDER_RESIDENT
    assert result.affected_corporation_id == 2000002
    assert result.eligible_for_assessment is True


def test_low_poco_and_nonanchorable_system_cannot_start_assessment() -> None:
    poco = correlate_structure_loss(
        StructureLoss(4, 31000001, 2000001, None, StructureTier.LOW_POCO_POS),
        (_resident(2000001),),
    )
    thera = correlate_structure_loss(
        StructureLoss(5, 31000005, 2000001, None, StructureTier.HIGH_RESIDENCY, can_anchor_structures=False),
        (_resident(2000001),),
    )

    assert poco.kind is CorrelationKind.NOT_ASSESSABLE
    assert thera.kind is CorrelationKind.NOT_ASSESSABLE
    assert not poco.eligible_for_assessment and not thera.eligible_for_assessment
