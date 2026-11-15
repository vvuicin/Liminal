"""Shared cutoff for the newest completed EVE Ref archive days."""
from __future__ import annotations

from datetime import date

from psycopg2.extensions import connection as Connection


def archive_window_start(connection: Connection, count: int = 365) -> date:
    if count < 1:
        raise ValueError("archive count must be positive")
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT day FROM archive_import_runs WHERE status='completed'
               ORDER BY day DESC OFFSET %s LIMIT 1""",
            (count - 1,),
        )
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError(f"fewer than {count} completed EVE Ref archives are available")
    return row[0]


def public_history_cutoff(connection: Connection) -> date:
    """Use the full archive window when ready, or the available range during setup."""
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT COALESCE(
                 (SELECT day FROM archive_import_runs WHERE status='completed'
                  ORDER BY day DESC OFFSET 364 LIMIT 1),
                 (SELECT min(day) FROM archive_import_runs WHERE status='completed'),
                 '1970-01-01'::date)"""
        )
        return cursor.fetchone()[0]
