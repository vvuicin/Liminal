"""Fill missing recent kill values from zKillboard's public system API.

Values are display metadata. The original ESI payload, hash, and scoring facts
are deliberately left untouched.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
import gzip
import json
import logging
import time
from urllib.request import Request, urlopen

from psycopg2.extras import execute_values

logger = logging.getLogger(__name__)

SYSTEM_PAGE_SIZE = 200
MAX_PAGES = 10
CHECK_INTERVAL = timedelta(minutes=15)


@dataclass(frozen=True)
class BackfillResult:
    systems_checked: int = 0
    values_added: int = 0
    errors: int = 0


def parse_zkill_values(payload, system_id: int, wanted: dict[int, datetime]):
    """Accept values only when kill ID, system, and event time all match."""
    found = {}
    if not isinstance(payload, list):
        return []
    for event in payload:
        if not isinstance(event, dict):
            continue
        kill_id = event.get("killmail_id")
        if isinstance(kill_id, bool) or not isinstance(kill_id, int) or kill_id not in wanted:
            continue
        if event.get("solar_system_id") != system_id:
            continue
        try:
            occurred_at = datetime.fromisoformat(event["killmail_time"].replace("Z", "+00:00"))
            raw_value = event.get("zkb", {}).get("totalValue")
            if raw_value is None or isinstance(raw_value, bool):
                continue
            value = Decimal(str(raw_value))
        except (KeyError, AttributeError, TypeError, ValueError, InvalidOperation):
            continue
        if occurred_at != wanted[kill_id] or not value.is_finite() or value < 0:
            continue
        found[kill_id] = (kill_id, occurred_at, value)
    return list(found.values())


def fetch_system_values(system_id: int, wanted: dict[int, datetime]):
    """Fetch at most ten pages, spaced to respect zKillboard's public API."""
    found = {}
    for page in range(1, MAX_PAGES + 1):
        suffix = f"page/{page}/" if page > 1 else ""
        url = f"https://zkillboard.com/api/kills/solarSystemID/{system_id}/pastSeconds/86400/{suffix}"
        request = Request(url, headers={
            "User-Agent": "Liminal wormhole intel (public kill value enrichment)",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        })
        with urlopen(request, timeout=20) as response:
            body = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
        payload = json.loads(body)
        if not isinstance(payload, list):
            raise ValueError("zKillboard system API did not return a list")
        for kill_id, occurred_at, value in parse_zkill_values(payload, system_id, wanted):
            found[kill_id] = (kill_id, occurred_at, value)
        if len(found) == len(wanted) or len(payload) < SYSTEM_PAGE_SIZE:
            break
        time.sleep(1)
    return list(found.values())


def backfill_recent_values(connection, *, now=None, max_systems=30, system_id=None,
                           fetcher=fetch_system_values, pause=time.sleep):
    """Check recent systems with missing values; retry new or unresolved kills."""
    now = now or datetime.now(UTC)
    checked = added = errors = 0
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT k.solar_system_id, max(k.occurred_at)
               FROM killmails AS k
               LEFT JOIN recent_kill_value_checks AS c ON c.solar_system_id=k.solar_system_id
               WHERE k.occurred_at >= %s AND k.occurred_at <= %s
                 AND k.total_value_isk IS NULL
                 AND k.raw_json->'zkb'->>'totalValue' IS NULL
                 AND k.raw_json->>'totalValue' IS NULL
                 AND (%s IS NULL OR k.solar_system_id=%s)
               GROUP BY k.solar_system_id,c.last_attempt_at
               HAVING c.last_attempt_at IS NULL OR c.last_attempt_at <= %s
                   OR max(k.occurred_at) > c.last_attempt_at
               ORDER BY max(k.occurred_at) DESC LIMIT %s""",
            (now - timedelta(hours=24), now - timedelta(minutes=5),
             system_id, system_id, now - CHECK_INTERVAL, max_systems),
        )
        systems = [row[0] for row in cursor.fetchall()]
    for selected in systems:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT killmail_id,occurred_at FROM killmails
                   WHERE solar_system_id=%s AND occurred_at >= %s AND occurred_at <= %s
                     AND total_value_isk IS NULL
                     AND raw_json->'zkb'->>'totalValue' IS NULL
                     AND raw_json->>'totalValue' IS NULL""",
                (selected, now - timedelta(hours=24), now - timedelta(minutes=5)),
            )
            wanted = dict(cursor.fetchall())
        if not wanted:
            continue
        try:
            values = [(kill_id, occurred_at, value, selected)
                      for kill_id, occurred_at, value in fetcher(selected, wanted)
                      if wanted.get(kill_id) == occurred_at]
            with connection.cursor() as cursor:
                if values:
                    execute_values(cursor, """UPDATE killmails AS k SET total_value_isk=v.value
                        FROM (VALUES %s) AS v(killmail_id,occurred_at,value,system_id)
                        WHERE (k.killmail_id,k.occurred_at)=(v.killmail_id,v.occurred_at)
                          AND k.solar_system_id=v.system_id AND k.total_value_isk IS NULL""",
                        values, template="(%s::bigint,%s::timestamptz,%s::numeric,%s::integer)",
                        page_size=200, fetch=False)
                    # execute_values does not report a useful total for multiple pages.
                    added += len(values)
                cursor.execute(
                    """INSERT INTO recent_kill_value_checks
                       (solar_system_id,last_attempt_at,last_status,last_error)
                       VALUES (%s,%s,'ok',NULL)
                       ON CONFLICT (solar_system_id) DO UPDATE
                       SET last_attempt_at=excluded.last_attempt_at,last_status='ok',last_error=NULL""",
                    (selected, now),
                )
            connection.commit()
            checked += 1
        except Exception as error:
            connection.rollback()
            errors += 1
            logger.warning("Could not fetch zKill values for system %s: %s", selected, error)
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO recent_kill_value_checks
                       (solar_system_id,last_attempt_at,last_status,last_error)
                       VALUES (%s,%s,'error',%s)
                       ON CONFLICT (solar_system_id) DO UPDATE
                       SET last_attempt_at=excluded.last_attempt_at,last_status='error',last_error=excluded.last_error""",
                    (selected, now, str(error)[:500]),
                )
            connection.commit()
            break  # Stop the batch if the source is unavailable or rate limited.
        if selected != systems[-1]:
            pause(1)
    return BackfillResult(checked, added, errors)
