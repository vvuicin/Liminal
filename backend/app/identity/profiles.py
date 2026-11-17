"""On-demand, cached public ESI profiles; local residency never depends on ESI."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.error import URLError

from psycopg2.extensions import connection as Connection

from app.esi.client import EsiCircuitOpen, EsiClient, EsiResponseError

DEFAULT_CACHE_SECONDS = 3600
ERROR_RETRY_SECONDS = 600


def _cache_seconds(headers: dict[str, str] | Any, now: datetime) -> int:
    cache_control = headers.get("cache-control", "")
    match = re.search(r"(?:^|,)\s*max-age=(\d+)(?:,|$)", cache_control)
    if match:
        return max(60, min(int(match.group(1)), 86400))
    expires = headers.get("expires")
    if expires:
        try:
            return max(60, min(int((parsedate_to_datetime(expires) - now).total_seconds()), 86400))
        except (TypeError, ValueError, OverflowError):
            pass
    return DEFAULT_CACHE_SECONDS


def _read_profile(connection: Connection, corporation_id: int) -> dict[str, Any] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT corporation.name,profile.ticker,profile.date_founded,
                      profile.ceo_id,ceo.name,corporation.alliance_id,alliance.name,
                      profile.member_count,profile.fetched_at,profile.expires_at,
                      profile.etag,profile.retry_after_at,profile.last_error
               FROM corporation_public_profiles AS profile
               JOIN corporations AS corporation USING(corporation_id)
               LEFT JOIN characters AS ceo ON ceo.character_id=profile.ceo_id
               LEFT JOIN alliances AS alliance ON alliance.alliance_id=corporation.alliance_id
               WHERE profile.corporation_id=%s""",
            (corporation_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    return {
        "corporation_id": corporation_id,
        "name": row[0], "ticker": row[1], "date_founded": row[2],
        "ceo_id": row[3], "ceo_name": row[4],
        "alliance_id": row[5], "alliance_name": row[6],
        "member_count": row[7], "refreshed_at": row[8],
        "next_refresh_at": row[9], "etag": row[10],
        "retry_after_at": row[11], "last_error": row[12],
    }


def _public_profile(
    profile: dict[str, Any] | None, corporation_id: int, status: str,
) -> dict[str, Any]:
    values = profile or {
        "corporation_id": corporation_id,
        "name": None, "ticker": None, "date_founded": None,
        "ceo_id": None, "ceo_name": None,
        "alliance_id": None, "alliance_name": None,
        "member_count": None, "refreshed_at": None,
        "next_refresh_at": None, "last_error": None,
    }
    return {key: value for key, value in values.items() if key not in {"etag", "retry_after_at"}} | {"status": status}


def _defer_retry(
    connection: Connection, corporation_id: int, existing: dict[str, Any] | None,
    checked_at: datetime, problem: str,
) -> dict[str, Any]:
    retry_at = checked_at + timedelta(seconds=ERROR_RETRY_SECONDS)
    with connection.cursor() as cursor:
        if existing:
            cursor.execute(
                """UPDATE corporation_public_profiles SET retry_after_at=%s,last_error=%s
                   WHERE corporation_id=%s""",
                (retry_at, problem, corporation_id),
            )
        else:
            cursor.execute(
                """INSERT INTO corporations(corporation_id,is_npc,resolution_status)
                   VALUES (%s,false,'pending') ON CONFLICT DO NOTHING""",
                (corporation_id,),
            )
            cursor.execute(
                """INSERT INTO corporation_public_profiles
                   (corporation_id,expires_at,retry_after_at,last_error)
                   VALUES (%s,%s,%s,%s)
                   ON CONFLICT(corporation_id) DO UPDATE SET
                     retry_after_at=EXCLUDED.retry_after_at,last_error=EXCLUDED.last_error""",
                (corporation_id, checked_at, retry_at, problem),
            )
    return _public_profile(_read_profile(connection, corporation_id), corporation_id,
                           "stale" if existing and existing["refreshed_at"] else "unavailable")


def load_public_profile(
    connection: Connection, corporation_id: int, client: EsiClient, *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return cached public identity, refreshing only after ESI's cache lifetime."""
    if corporation_id < 2_000_000:
        raise ValueError("NPC corporations have no public player profile")
    checked_at = now or datetime.now(UTC)
    existing = _read_profile(connection, corporation_id)
    if existing and existing["refreshed_at"] and checked_at < existing["next_refresh_at"]:
        return _public_profile(existing, corporation_id, "fresh")
    if existing and existing["retry_after_at"] and checked_at < existing["retry_after_at"]:
        return _public_profile(existing, corporation_id,
                               "stale" if existing["refreshed_at"] else "unavailable")
    try:
        response = client.get_public_corporation(
            corporation_id, etag=existing["etag"] if existing else None,
        )
    except EsiResponseError as error:
        if error.status == 404:
            raise
        response = None
        problem = f"ESI HTTP {error.status}"
    except (EsiCircuitOpen, URLError, TimeoutError, OSError) as error:
        response = None
        problem = type(error).__name__
    if response is None:
        return _defer_retry(connection, corporation_id, existing, checked_at, problem)
    expires_at = checked_at + timedelta(seconds=_cache_seconds(response.headers, checked_at))
    if response.status == 304:
        if existing is None or existing["refreshed_at"] is None:
            return _defer_retry(connection, corporation_id, existing, checked_at,
                                "Unexpected ESI 304 without cached profile")
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE corporation_public_profiles SET fetched_at=%s,expires_at=%s,
                          retry_after_at=NULL,last_error=NULL WHERE corporation_id=%s""",
                (checked_at, expires_at, corporation_id),
            )
    else:
        data = response.payload
        if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"]:
            return _defer_retry(connection, corporation_id, existing, checked_at,
                                "Invalid ESI profile payload")
        founded = data.get("date_founded")
        try:
            founded_at = datetime.fromisoformat(founded) if founded else None
        except (ValueError, AttributeError):
            founded_at = None
        ceo_id = data.get("ceo_id") if isinstance(data.get("ceo_id"), int) else None
        alliance_id = data.get("alliance_id") if isinstance(data.get("alliance_id"), int) else None
        member_count = data.get("member_count")
        if not isinstance(member_count, int) or member_count < 0:
            member_count = None
        with connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO corporations(corporation_id,name,alliance_id,is_npc,resolution_status,resolved_at)
                   VALUES (%s,%s,%s,false,'resolved',%s)
                   ON CONFLICT(corporation_id) DO UPDATE SET
                     name=EXCLUDED.name,alliance_id=EXCLUDED.alliance_id,
                     resolution_status='resolved',resolved_at=EXCLUDED.resolved_at""",
                (corporation_id, data["name"], alliance_id, checked_at),
            )
            if ceo_id:
                cursor.execute("INSERT INTO characters(character_id) VALUES (%s) ON CONFLICT DO NOTHING", (ceo_id,))
            if alliance_id:
                cursor.execute("INSERT INTO alliances(alliance_id) VALUES (%s) ON CONFLICT DO NOTHING", (alliance_id,))
            cursor.execute(
                """INSERT INTO corporation_public_profiles
                   (corporation_id,ticker,date_founded,ceo_id,member_count,fetched_at,expires_at,etag)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(corporation_id) DO UPDATE SET
                     ticker=EXCLUDED.ticker,date_founded=EXCLUDED.date_founded,
                     ceo_id=EXCLUDED.ceo_id,member_count=EXCLUDED.member_count,
                     fetched_at=EXCLUDED.fetched_at,expires_at=EXCLUDED.expires_at,
                     etag=EXCLUDED.etag,retry_after_at=NULL,last_error=NULL""",
                (corporation_id, data.get("ticker"), founded_at, ceo_id,
                 member_count, checked_at, expires_at, response.headers.get("etag")),
            )
    return _public_profile(_read_profile(connection, corporation_id), corporation_id, "fresh")
