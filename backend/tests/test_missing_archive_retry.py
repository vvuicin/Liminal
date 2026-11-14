from datetime import date
from urllib.error import HTTPError

from app.history.missing_archive_retry import wait_for_missing_archives


class Connection:
    def __init__(self):
        self.query = ""

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def execute(self, query, params):
        self.query = query

    def fetchall(self):
        return [(date(2026, 7, 13),)]


def test_missing_archive_is_polled_until_available() -> None:
    attempts = []
    delays = []

    def check(day):
        attempts.append(day)
        if len(attempts) == 1:
            raise HTTPError("archive", 404, "Not Found", {}, None)

    wait_for_missing_archives(
        Connection(), start=date(2025, 11, 14), end=date(2026, 11, 13),
        check=check, sleep=delays.append, interval_seconds=1,
    )
    assert attempts == [date(2026, 7, 13), date(2026, 7, 13)]
    assert delays == [1]
