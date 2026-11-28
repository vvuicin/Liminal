import gzip
import io
from datetime import date
from urllib.error import HTTPError

from app.cli.run_live_ingestion import open_archive_with_rate_limit_retry
from app.importers.everef import normalize
from app.importers.r2z2 import (
    R2Z2_BASE_URL,
    R2Z2RateLimitError,
    R2Z2RequestPacer,
    _get_json,
    archive_url,
    fetch_sequence,
    missing_archive_days,
    poll_once,
    r2z2_requests_per_second,
    unwrap_event,
)


class _Cursor:
    def __init__(self) -> None:
        self.params = None

    def execute(self, _query, params=None) -> None:
        self.params = params

    def fetchall(self):
        return [(date(2026, 11, 10),), (date(2026, 11, 12),)]

    def fetchone(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None


class _Connection:
    def __init__(self) -> None:
        self.cursor_instance = _Cursor()

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        pass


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


def test_r2z2_preserves_public_kill_value_for_live_feed() -> None:
    payload = unwrap_event({
        "hash": "contract-hash",
        "zkb": {"totalValue": 240_680_000},
        "esi": {
            "killmail_id": 1,
            "killmail_time": "2026-11-13T01:12:55Z",
            "solar_system_id": 1,
            "victim": {"ship_type_id": 33468},
            "attackers": [],
        },
    })
    assert normalize(payload, {1}).raw_json["zkb"]["totalValue"] == 240_680_000


def test_r2z2_sequence_and_daily_archive_urls_are_stable() -> None:
    assert fetch_sequence(lambda url: {"sequence": 42} if url == f"{R2Z2_BASE_URL}/sequence.json" else {}) == 42
    assert archive_url(date(2026, 11, 10)).endswith("/2026/killmails-2026-11-10.tar.bz2")


def test_archive_catchup_checks_every_day_not_only_live_coverage_days() -> None:
    connection = _Connection()
    assert missing_archive_days(connection, today=date(2026, 11, 13), lookback_days=3) == [
        date(2026, 11, 10), date(2026, 11, 12)
    ]
    assert connection.cursor_instance.params == (date(2026, 11, 10), date(2026, 11, 12))


class _ArchiveResponse:
    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None


class _JsonResponse(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        self.close()


class _GzipJsonResponse(_JsonResponse):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.headers = {"Content-Encoding": "gzip"}


def test_archive_open_retries_429_after_server_requested_delay() -> None:
    calls = []
    delays = []
    response = _ArchiveResponse()

    def transport(request, timeout):
        calls.append((request.full_url, timeout))
        if len(calls) == 1:
            raise HTTPError(request.full_url, 429, "Too Many Requests", {"Retry-After": "7"}, None)
        return response

    result = open_archive_with_rate_limit_retry(
        "https://example.test/archive.tar.bz2",
        transport=transport,
        sleep=delays.append,
    )

    assert result is response
    assert len(calls) == 2
    assert delays == [7.0]


def test_archive_open_retries_429_with_exponential_delay_when_header_is_invalid() -> None:
    calls = []
    delays = []
    response = _ArchiveResponse()

    def transport(request, timeout):
        assert timeout == 120
        calls.append(request.full_url)
        if len(calls) == 1:
            raise HTTPError(request.full_url, 429, "Too Many Requests", {"Retry-After": "later"}, None)
        return response

    result = open_archive_with_rate_limit_retry(
        "https://example.test/archive.tar.bz2",
        transport=transport,
        sleep=delays.append,
    )

    assert result is response
    assert len(calls) == 2
    assert delays == [2.0]


def test_archive_open_survives_more_than_the_former_three_rate_limit_retries() -> None:
    calls = []
    delays = []
    response = _ArchiveResponse()

    def transport(request, timeout):
        assert timeout == 120
        calls.append(request.full_url)
        if len(calls) <= 4:
            raise HTTPError(request.full_url, 429, "Too Many Requests", {}, None)
        return response

    result = open_archive_with_rate_limit_retry(
        "https://example.test/archive.tar.bz2",
        transport=transport,
        sleep=delays.append,
    )

    assert result is response
    assert len(calls) == 5
    assert delays == [2.0, 4.0, 8.0, 16.0]


def test_r2z2_json_request_retries_429_after_server_requested_delay() -> None:
    calls = []
    delays = []

    def transport(request, timeout):
        assert timeout == 30
        assert request.headers["User-agent"] == "Liminal/0.1 (+https://github.com/victorvuicin/liminal)"
        assert request.headers["Accept-encoding"] == "gzip"
        calls.append(request.full_url)
        if len(calls) == 1:
            raise HTTPError(request.full_url, 429, "Too Many Requests", {"Retry-After": "9"}, None)
        return _JsonResponse(b'{"sequence": 42}')

    assert _get_json(
        f"{R2Z2_BASE_URL}/sequence.json",
        transport=transport,
        sleep=delays.append,
    ) == {"sequence": 42}
    assert len(calls) == 2
    assert delays == [9.0]


def test_r2z2_json_request_decodes_gzip_response() -> None:
    assert _get_json(
        f"{R2Z2_BASE_URL}/sequence.json",
        transport=lambda _request, timeout: _GzipJsonResponse(gzip.compress(b'{"sequence": 42}')),
    ) == {"sequence": 42}


def test_r2z2_pacer_stays_below_the_documented_request_ceiling() -> None:
    current_time = [0.0]
    delays = []

    def sleep(delay: float) -> None:
        delays.append(delay)
        current_time[0] += delay

    pacer = R2Z2RequestPacer(
        requests_per_second=10.0,
        clock=lambda: current_time[0],
        sleep=sleep,
    )

    pacer.wait()
    pacer.wait()

    assert delays == [0.1]


def test_r2z2_request_rate_is_capped_at_the_source_limit(monkeypatch) -> None:
    monkeypatch.setenv("R2Z2_REQUESTS_PER_SECOND", "99")
    assert r2z2_requests_per_second() == 15.0


def test_r2z2_poll_skips_an_exhausted_rate_limit_without_raising() -> None:
    def rate_limited(_url):
        raise R2Z2RateLimitError("https://example.test/sequence.json")

    assert poll_once(_Connection(), set(), get_json=rate_limited) == 0


def test_r2z2_poll_treats_a_missing_next_sequence_as_caught_up() -> None:
    def caught_up(url):
        if url.endswith("sequence.json"):
            return {"sequence": 42}
        raise HTTPError(url, 404, "Not Found", {}, None)

    assert poll_once(_Connection(), set(), get_json=caught_up) == 0
