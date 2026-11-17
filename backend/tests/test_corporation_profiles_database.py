"""Public corporation profile cache uses real PostgreSQL, no combat records."""

import os
from datetime import UTC, datetime, timedelta

import psycopg2
import pytest
from app.esi.client import EsiClient, TransportResponse


@pytest.mark.integration
def test_valid_corporation_without_combat_is_cached_from_public_esi() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.identity.profiles import load_public_profile

    corporation_id = 29990001
    now = datetime(2026, 11, 17, 12, tzinfo=UTC)
    calls = []
    responses = [
        TransportResponse(200, {"cache-control": "public, max-age=3600", "etag": 'W/"profile-1"'}, {
            "name": "Quiet Holders", "ticker": "QHLD", "date_founded": "2020-07-02T02:16:51Z",
            "ceo_id": 29990002, "alliance_id": 29990003, "member_count": 7,
        }),
        TransportResponse(304, {"cache-control": "public, max-age=3600"}, None),
    ]

    def get_transport(url, headers, timeout):
        calls.append((url, headers))
        return responses.pop(0)

    with psycopg2.connect(url) as connection:
        try:
            client = EsiClient(get_transport=get_transport)
            first = load_public_profile(connection, corporation_id, client, now=now)
            second = load_public_profile(connection, corporation_id, client, now=now + timedelta(minutes=5))
            assert first["status"] == "fresh"
            assert first["name"] == "Quiet Holders"
            assert first["ticker"] == "QHLD"
            assert first["date_founded"] == datetime(2020, 7, 2, 2, 16, 51, tzinfo=UTC)
            assert first["member_count"] == 7
            assert first["ceo_id"] == 29990002
            assert first["alliance_id"] == 29990003
            assert first["refreshed_at"] == now
            assert second["status"] == "fresh"
            assert len(calls) == 1
            revalidated = load_public_profile(connection, corporation_id, client, now=now + timedelta(hours=1, minutes=1))
            assert revalidated["status"] == "fresh"
            assert revalidated["name"] == "Quiet Holders"
            assert calls[-1][1]["If-None-Match"] == 'W/"profile-1"'
            responses.append(TransportResponse(503, {}, None))
            stale = load_public_profile(connection, corporation_id, client, now=now + timedelta(hours=2, minutes=2))
            assert stale["status"] == "stale"
            assert stale["last_error"] == "ESI HTTP 503"
            no_retry = load_public_profile(connection, corporation_id, client, now=now + timedelta(hours=2, minutes=3))
            assert no_retry["status"] == "stale"
            assert len(calls) == 3
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM killmail_participants WHERE event_corporation_id=%s", (corporation_id,))
                assert cursor.fetchone()[0] == 0
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM corporation_public_profiles WHERE corporation_id=%s", (corporation_id,))
                cursor.execute("DELETE FROM corporations WHERE corporation_id=%s", (corporation_id,))
                cursor.execute("DELETE FROM characters WHERE character_id=29990002")
                cursor.execute("DELETE FROM alliances WHERE alliance_id=29990003")
            connection.commit()


@pytest.mark.integration
def test_cold_profile_failure_is_throttled_without_hiding_local_report() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.identity.profiles import load_public_profile

    corporation_id = 29990004
    now = datetime(2026, 11, 17, 12, tzinfo=UTC)
    calls = []

    def get_transport(url, headers, timeout):
        calls.append(url)
        return (TransportResponse(503, {}, None) if len(calls) == 1
                else TransportResponse(200, {}, {"ticker": "MISSING NAME"}))

    with psycopg2.connect(url) as connection:
        try:
            client = EsiClient(get_transport=get_transport)
            first = load_public_profile(connection, corporation_id, client, now=now)
            second = load_public_profile(connection, corporation_id, client, now=now + timedelta(minutes=2))
            assert first["status"] == second["status"] == "unavailable"
            assert first["refreshed_at"] is None
            assert len(calls) == 1
            malformed = load_public_profile(connection, corporation_id, client, now=now + timedelta(minutes=11))
            no_retry = load_public_profile(connection, corporation_id, client, now=now + timedelta(minutes=12))
            assert malformed["status"] == no_retry["status"] == "unavailable"
            assert len(calls) == 2
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM corporation_public_profiles WHERE corporation_id=%s", (corporation_id,))
                cursor.execute("DELETE FROM corporations WHERE corporation_id=%s", (corporation_id,))
            connection.commit()
