from datetime import UTC, date, datetime


def test_retained_gap_before_ninety_days_is_retried():
    from app.history.daily_coverage import reconciliation_days

    result = reconciliation_days(
        first=date(2026, 7, 12),
        today=date(2026, 11, 16),
        completed={
            date(2026, 7, 12): {
                "coverage_source": "everef",
                "source_total": 3,
                "checked_at": None,
            }
        },
        totals={"20260712": 3, "20260713": 2},
        previous_totals={"20260712": 3},
    )
    assert date(2026, 7, 13) in result
    assert date(2026, 7, 12) not in result


def test_late_total_changes_refresh_old_completed_days():
    from app.history.daily_coverage import reconciliation_days

    result = reconciliation_days(
        first=date(2026, 7, 13),
        today=date(2026, 11, 16),
        completed={
            date(2026, 7, 13): {
                "coverage_source": "everef",
                "source_total": 2,
                "checked_at": None,
            }
        },
        totals={"20260713": 3},
        previous_totals={"20260713": 2},
    )
    assert date(2026, 7, 13) in result


def test_verified_fallback_retries_primary_once_per_day():
    from app.history.daily_coverage import reconciliation_days

    today = date(2026, 11, 16)
    completed = {
        date(2026, 7, 13): {
            "coverage_source": "zkill_history",
            "source_total": 2,
            "checked_at": datetime(2026, 11, 16, tzinfo=UTC),
        }
    }
    assert date(2026, 7, 13) not in reconciliation_days(
        first=date(2026, 7, 13),
        today=today,
        completed=completed,
        totals={"20260713": 2},
        previous_totals={"20260713": 2},
    )
    completed[date(2026, 7, 13)]["checked_at"] = datetime(2026, 11, 15, tzinfo=UTC)
    assert date(2026, 7, 13) in reconciliation_days(
        first=date(2026, 7, 13),
        today=today,
        completed=completed,
        totals={"20260713": 2},
        previous_totals={"20260713": 2},
    )


def test_failed_recheck_is_retried_even_after_same_day_totals_baseline_advanced():
    from app.history.daily_coverage import reconciliation_days
    day=date(2026,7,13)
    completed={day:{'coverage_source':'zkill_history','source_total':2,
        'checked_at':datetime(2026,11,16,tzinfo=UTC),'error':'truncated updated archive'}}
    assert day in reconciliation_days(first=day,today=date(2026,11,16),completed=completed,
        totals={'20260713':3},previous_totals={'20260713':3})
