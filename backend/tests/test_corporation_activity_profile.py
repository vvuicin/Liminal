"""Corporation activity summaries use public J-space observations."""

from datetime import UTC, date, datetime

from app.api.routes import corporations


class ActivityCursor:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.queries = []

    def execute(self, query, parameters):
        self.queries.append((query, parameters))

    def fetchone(self):
        return next(self.responses)

    def fetchall(self):
        return next(self.responses)


def test_activity_profile_infers_utc_window_from_all_retained_combat_and_limits_rankings():
    observed_at = datetime(2026, 11, 17, 12, tzinfo=UTC)
    pilots = [
        (30_000_000 + index, f"Pilot {index}", 20 - index, 10 - index // 2,
         observed_at)
        for index in range(12)
    ]
    ships = [
        (10_000 + index, f"Ship {index}", 30 - index, 11 - index // 2,
         observed_at)
        for index in range(12)
    ]
    cursor = ActivityCursor([([18, 19, 20, 21], observed_at), pilots, ships,
                             (date(2026, 11, 16),), []])

    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000, observed_at=observed_at,
    )

    assert result["lookback_days"] == 90
    assert result["last_active_at"] == observed_at
    assert result["last_active_day"] == date(2026, 11, 17)
    assert result["activity_window"] == {
        "timezone": "EUTZ", "start_hour_utc": 16, "end_hour_utc": 22,
        "observed_events": 4,
    }
    assert cursor.queries[0][1] == (observed_at, 2_999_000)
    assert len(result["top_pilots"]) == 10
    assert result["top_pilots"][0] == {
        "character_id": 30_000_000, "name": "Pilot 0", "killmail_count": 20,
        "active_days": 10, "last_active_at": observed_at,
    }
    assert len(result["top_ships"]) == 10
    assert result["top_ships"][0] == {
        "ship_type_id": 10_000, "name": "Ship 0", "killmail_count": 30,
        "active_days": 11, "last_active_at": observed_at,
    }
    assert all("event_corporation_id" in query for query, _ in cursor.queries[:3])
    assert "category_id=6" in cursor.queries[2][0]
    assert "is_pod" in cursor.queries[2][0]
    assert "corp_system_daily" in cursor.queries[3][0]


def test_activity_window_remains_available_when_all_events_are_older_than_90_days():
    observed_at = datetime(2026, 11, 17, 12, tzinfo=UTC)
    last_at = datetime(2026, 7, 2, 20, tzinfo=UTC)
    cursor = ActivityCursor([([18, 19, 20], last_at), [], [], (last_at.date(),), []])

    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000, observed_at=observed_at,
    )

    assert result["activity_window"] == {
        "timezone": "EUTZ", "start_hour_utc": 15, "end_hour_utc": 21,
        "observed_events": 3,
    }
    assert result["last_active_at"] == last_at
    assert result["top_pilots"] == []
    assert result["top_ships"] == []
    assert cursor.queries[0][1] == (observed_at, 2_999_000)


def test_activity_profile_is_empty_without_public_combat():
    cursor = ActivityCursor([(None, None), [], [], (None,), []])
    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000,
        observed_at=datetime(2026, 11, 17, 12, tzinfo=UTC),
    )
    assert result == {"lookback_days": 90, "activity_window": None,
                      "last_active_at": None, "last_active_day": None,
                      "top_pilots": [], "top_ships": [], "friends": []}


def test_activity_profile_uses_retained_daily_date_when_recent_window_is_empty():
    cursor = ActivityCursor([(None, None), [], [], (date(2026, 7, 2),), []])
    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000,
        observed_at=datetime(2026, 11, 17, 12, tzinfo=UTC),
    )
    assert result["last_active_at"] is None
    assert result["last_active_day"] == date(2026, 7, 2)


def test_activity_profile_does_not_show_an_older_exact_time_for_a_newer_daily_day():
    recent = datetime(2026, 11, 15, 20, tzinfo=UTC)
    cursor = ActivityCursor([([20], recent), [], [], (date(2026, 11, 16),), []])
    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000,
        observed_at=datetime(2026, 11, 17, 12, tzinfo=UTC),
    )
    assert result["last_active_at"] is None
    assert result["last_active_day"] == date(2026, 11, 16)
