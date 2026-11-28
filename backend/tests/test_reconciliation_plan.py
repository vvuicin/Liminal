from datetime import UTC, date, datetime, timedelta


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


def test_unchanged_zkill_total_does_not_recheck_a_different_everef_count():
    from app.history.daily_coverage import reconciliation_days

    day = date(2026, 7, 13)
    today = day + timedelta(days=8)
    completed = {day + timedelta(days=offset): {
        "coverage_source": "everef", "source_total": 100,
        "checked_at": datetime(2026, 7, 21 if offset else 20, tzinfo=UTC),
    } for offset in range(8)}
    result = reconciliation_days(
        first=day,
        today=today,
        completed=completed,
        totals={"20260713": 105},
        previous_totals={"20260713": 105},
    )
    assert result == []


def test_recent_missing_days_precede_older_rechecks():
    from app.history.daily_coverage import reconciliation_days

    old = date(2026, 11, 10)
    latest = date(2026, 11, 15)
    result = reconciliation_days(
        first=old,
        today=date(2026, 11, 16),
        completed={day: {
            "coverage_source": "everef", "source_total": 100,
            "checked_at": datetime(2026, 11, 15, tzinfo=UTC),
        } for day in (old, date(2026, 11, 11), date(2026, 11, 12),
                      date(2026, 11, 13), date(2026, 11, 14))},
        totals={"20261110": 101},
        previous_totals={"20261110": 100},
    )
    assert result[0] == latest
    assert result[-1] == old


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


def test_startup_reconciles_only_missing_days_since_last_success():
    from app.history.daily_coverage import reconciliation_days

    today = date(2026, 11, 28)
    completed = {
        day: {"coverage_source": "everef", "source_total": 100,
              "checked_at": None}
        for day in (date(2026, 8, 28), date(2026, 11, 26))
    }
    assert reconciliation_days(
        first=date(2026, 8, 28), today=today, completed=completed,
        totals={"20260828": 101}, previous_totals={"20260828": 100},
        scope="recent", completed_through=date(2026, 11, 25),
    ) == [date(2026, 11, 27)]


def test_background_rechecks_old_corrections_without_recent_gap():
    from app.history.daily_coverage import reconciliation_days

    old = date(2026, 8, 28)
    result = reconciliation_days(
        first=old, today=date(2026, 11, 28),
        completed={old: {"coverage_source": "everef", "source_total": 100,
                         "checked_at": None}},
        totals={"20260828": 101}, previous_totals={"20260828": 100},
        scope="historical", completed_through=date(2026, 11, 27),
    )
    assert old in result
    assert date(2026, 11, 27) not in result
