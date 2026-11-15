"""Track days whose public inputs changed during a historical rebuild."""
from __future__ import annotations

from datetime import date

from psycopg2.extensions import connection as Connection


def record_source_change(connection: Connection, day: date, kind: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO source_fact_revisions(day,kind)
               VALUES (%s,%s)
               ON CONFLICT(day,kind) DO UPDATE SET
                 revision=nextval('source_fact_revision_seq'),
                 changed_at=clock_timestamp()""",
            (day, kind),
        )
