"""Corporation activity summaries use public J-space observations."""

from datetime import UTC, datetime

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


def test_activity_profile_infers_utc_window_and_limits_ranked_pilots():
    observed_at = datetime(2026, 11, 17, 12, tzinfo=UTC)
    pilots = [
        (30_000_000 + index, f"Pilot {index}", 20 - index, 10 - index // 2,
         observed_at)
        for index in range(12)
    ]
    cursor = ActivityCursor([([18, 19, 20, 21],), pilots])

    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000, observed_at=observed_at,
    )

    assert result["lookback_days"] == 90
    assert result["activity_window"] == {
        "timezone": "EUTZ", "start_hour_utc": 16, "end_hour_utc": 22,
        "observed_events": 4,
    }
    assert len(result["top_pilots"]) == 10
    assert result["top_pilots"][0] == {
        "character_id": 30_000_000, "name": "Pilot 0", "killmail_count": 20,
        "active_days": 10, "last_active_at": observed_at,
    }
    assert all("event_corporation_id" in query for query, _ in cursor.queries)


def test_activity_profile_is_empty_without_public_combat():
    cursor = ActivityCursor([(None,), []])
    result = corporations._load_corporation_activity_profile(
        cursor, corporation_id=2_999_000,
        observed_at=datetime(2026, 11, 17, 12, tzinfo=UTC),
    )
    assert result == {"lookback_days": 90, "activity_window": None, "top_pilots": []}
