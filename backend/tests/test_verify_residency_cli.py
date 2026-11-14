from datetime import date

from app.cli.verify_residency import (
    SystemVerification,
    _config_for_window,
    format_verification,
)
from app.residency.scoring import (
    ResidencyDisposition,
    ResidencyScore,
    SystemEligibility,
)


def test_window_override_has_distinct_config_version() -> None:
    config = _config_for_window(30)
    assert config.window_days == 30
    assert config.version.endswith("window-30")


def test_cli_format_is_evidence_first_and_has_no_raw_pilot_ids() -> None:
    report = SystemVerification(
        j_name="J123456",
        eligibility=SystemEligibility(31_000_001, True, True, False),
        as_of=date(2026, 11, 13),
        covered_days=20,
        config=_config_for_window(30),
        scores=(
            ResidencyScore(
                corporation_id=2_100_001,
                solar_system_id=31_000_001,
                disposition=ResidencyDisposition.RESIDENT_CANDIDATE,
                score=60.0,
                confidence=0.5,
                config_version="test",
                feature_breakdown={
                    "activity_presence_score": 40.0,
                    "unique_pilot_score": 12.0,
                    "local_loss_score": 8.0,
                },
                evidence={
                    "observed_activity": {
                        "active_days": 5,
                        "active_weeks": 3,
                        "local_losses": 3,
                        "unique_pilots": 4,
                    },
                    "observation_limitations": {"coverage_below_recommended": True},
                },
            ),
        ),
    )

    rendered = format_verification(report, limit=10)

    assert "corporation_id=2100001" in rendered
    assert "Source coverage: 20/30" in rendered
    assert "active_pilot_ids" not in rendered
    assert "Limitation: observed public combat" in rendered
