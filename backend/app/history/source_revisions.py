"""Track days whose public inputs changed during a historical rebuild."""
from __future__ import annotations

from datetime import date

from psycopg2.extensions import connection as Connection

HISTORY_HANDOFF_LOCK_ID = 673_913_106


def record_source_change(connection: Connection, day: date, kind: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute(
            """INSERT INTO source_fact_revisions(day,kind)
               VALUES (%s,%s)
               ON CONFLICT(day,kind) DO UPDATE SET
                 revision=nextval('source_fact_revision_seq'),
                 changed_at=clock_timestamp()""",
            (day, kind),
        )
