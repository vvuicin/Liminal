from datetime import date


def test_foundation_can_select_an_unlisted_everef_day_from_zkill(monkeypatch):
    from app.history import daily_coverage

    monkeypatch.setattr(
        daily_coverage,
        "history_totals",
        lambda: {"20260712": 1, "20260713": 2, "20260714": 3},
    )
    monkeypatch.setattr(
        "app.history.everef_index.available_archive_days",
        lambda end, count, excluded: (
            date(2026, 7, 11),
            date(2026, 7, 12),
            date(2026, 7, 14),
        ),
    )
    assert daily_coverage.available_daily_history_days(date(2026, 7, 14), 3) == (
        date(2026, 7, 12),
        date(2026, 7, 13),
        date(2026, 7, 14),
    )
