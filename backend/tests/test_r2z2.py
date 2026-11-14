from datetime import date

from app.importers.everef import normalize
from app.importers.r2z2 import (
    R2Z2_BASE_URL,
    archive_url,
    fetch_sequence,
    missing_archive_days,
    unwrap_event,
)


class _Cursor:
    def __init__(self) -> None:
        self.params = None

    def execute(self, _query, params) -> None:
        self.params = params

    def fetchall(self):
        return [(date(2026, 11, 10),), (date(2026, 11, 12),)]

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None


class _Connection:
    def __init__(self) -> None:
        self.cursor_instance = _Cursor()

    def cursor(self):
        return self.cursor_instance


def test_r2z2_contract_unwraps_to_shared_normalizer_payload() -> None:
    payload = unwrap_event({
        "killmail_id": 1,
        "hash": "contract-hash",
        "esi": {
            "killmail_id": 1,
            "killmail_time": "2026-11-13T01:12:55Z",
            "solar_system_id": 1,
            "victim": {"ship_type_id": 1},
            "attackers": [],
        },
    })
    event = normalize(payload, {1})
    assert event is not None
    assert event.killmail_id == 1
    assert event.killmail_hash == "contract-hash"


def test_r2z2_sequence_and_daily_archive_urls_are_stable() -> None:
    assert fetch_sequence(lambda url: {"sequence": 42} if url == f"{R2Z2_BASE_URL}/sequence.json" else {}) == 42
    assert archive_url(date(2026, 11, 10)).endswith("/2026/killmails-2026-11-10.tar.bz2")


def test_archive_catchup_checks_every_day_not_only_live_coverage_days() -> None:
    connection = _Connection()
    assert missing_archive_days(connection, today=date(2026, 11, 13), lookback_days=3) == [
        date(2026, 11, 10), date(2026, 11, 12)
    ]
    assert connection.cursor_instance.params == (date(2026, 11, 10), date(2026, 11, 12))
