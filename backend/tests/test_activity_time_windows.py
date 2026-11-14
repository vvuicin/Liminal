import pytest

from app.activity.time_windows import infer_activity_window


def test_infers_eutz_window_from_observed_combat_hours() -> None:
    window = infer_activity_window([18, 19, 20, 21, 22, 23, 18, 20])
    assert window is not None
    assert window.timezone == "EUTZ"
    assert window.start_hour_utc == 18
    assert window.end_hour_utc == 0
    assert window.observed_events == 8


def test_requires_enough_observed_combat() -> None:
    assert infer_activity_window([18, 19]) is None


def test_rejects_invalid_utc_hour() -> None:
    with pytest.raises(ValueError, match="UTC hours"):
        infer_activity_window([18, 19, 24])
