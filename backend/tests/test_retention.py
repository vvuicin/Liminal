from datetime import UTC, date, datetime

import pytest

from app.maintenance.retention import (
    RetentionConfig,
    add_months,
    expired_partition_names,
)


def test_add_months_crosses_year_boundary() -> None:
    assert add_months(date(2026, 11, 1), 2) == date(2027, 1, 1)


def test_expired_partitions_respect_separate_combat_and_daily_windows() -> None:
    rows = [
        ("killmails", "killmails_2026_07"),
        ("killmail_participants", "killmail_participants_2026_07"),
        ("character_system_daily", "character_system_daily_2026_07"),
        ("corp_system_daily", "corp_system_daily_not_a_month"),
    ]
    expired = expired_partition_names(
        rows,
        now=datetime(2026, 11, 13, tzinfo=UTC),
        combat_days=90,
        daily_days=180,
    )
    assert expired == ["killmails_2026_07", "killmail_participants_2026_07"]


def test_retention_config_rejects_unsafe_values() -> None:
    with pytest.raises(ValueError):
        RetentionConfig(combat_days=0)
    with pytest.raises(ValueError):
        RetentionConfig(future_months=13)
