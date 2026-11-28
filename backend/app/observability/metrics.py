"""Current operational metrics without an unbounded time-series footprint."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg2.extensions import connection as Connection


def record_ingestion_result(
    connection: Connection,
    *,
    source_name: str,
    seen: int = 0,
    accepted: int = 0,
    deduplicated: int = 0,
    rejected: int = 0,
    last_event_at: datetime | None = None,
) -> None:
    if min(seen, accepted, deduplicated, rejected) < 0:
        raise ValueError("ingestion counters cannot be negative")
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO ingestion_source_stats
               (source_name,seen_count,accepted_count,deduplicated_count,
                rejected_count,last_event_at,updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,now())
               ON CONFLICT(source_name) DO UPDATE SET
                 seen_count=ingestion_source_stats.seen_count+EXCLUDED.seen_count,
                 accepted_count=ingestion_source_stats.accepted_count+EXCLUDED.accepted_count,
                 deduplicated_count=ingestion_source_stats.deduplicated_count+EXCLUDED.deduplicated_count,
                 rejected_count=ingestion_source_stats.rejected_count+EXCLUDED.rejected_count,
                 last_event_at=GREATEST(ingestion_source_stats.last_event_at,EXCLUDED.last_event_at),
                 updated_at=EXCLUDED.updated_at""",
            (source_name, seen, accepted, deduplicated, rejected, last_event_at),
        )


def _snapshot(connection: Connection, name: str, value: Any, observed_at: datetime) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO operational_metrics(metric_name,value,observed_at)
               VALUES (%s,%s::jsonb,%s) ON CONFLICT(metric_name) DO UPDATE
               SET value=EXCLUDED.value, observed_at=EXCLUDED.observed_at""",
            (name, json.dumps(value), observed_at),
        )


def collect_operational_metrics(
    connection: Connection,
    *,
    observed_at: datetime | None = None,
    coverage_days: int = 7,
    esi_budget: dict[str, Any] | None = None,
) -> None:
    now = observed_at or datetime.now(UTC)
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT source_name,seen_count,accepted_count,deduplicated_count,
                      rejected_count,last_event_at
               FROM ingestion_source_stats ORDER BY source_name"""
        )
        sources = {
            row[0]: {
                "seen": row[1],
                "accepted": row[2],
                "deduplicated": row[3],
                "rejected": row[4],
                "last_event_at": row[5].isoformat() if row[5] else None,
                "lag_seconds": max(0, (now - row[5]).total_seconds()) if row[5] else None,
            }
            for row in cursor.fetchall()
        }
        cursor.execute(
            """SELECT day FROM generate_series(%s::date,%s::date,'1 day') AS gap_day(day)
               WHERE NOT EXISTS (
                 SELECT 1 FROM archive_import_runs runs
                 WHERE runs.day=gap_day.day AND runs.status='completed'
               ) ORDER BY day""",
            (now.date() - timedelta(days=coverage_days), now.date() - timedelta(days=1)),
        )
        coverage_gaps = [row[0].date().isoformat() for row in cursor.fetchall()]
        cursor.execute(
            """SELECT child.relname, pg_total_relation_size(child.oid)
               FROM pg_inherits
               JOIN pg_class parent ON parent.oid=inhparent
               JOIN pg_class child ON child.oid=inhrelid
               WHERE parent.relname IN
                 ('killmails','killmail_participants','character_system_daily','corp_system_daily')
               ORDER BY child.relname"""
        )
        partition_sizes = {row[0]: row[1] for row in cursor.fetchall()}

    _snapshot(connection, "ingestion", {"sources": sources}, now)
    _snapshot(connection, "coverage_gaps", {"days": coverage_gaps}, now)
    _snapshot(connection, "partition_sizes_bytes", {"partitions": partition_sizes}, now)
    if esi_budget is not None:
        _snapshot(connection, "esi_error_budget", esi_budget, now)
    connection.commit()


def start_ingestion_job(connection: Connection, job_name: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO ingestion_job_health(job_name,phase,started_at)
            VALUES (%s,'running',clock_timestamp())
            ON CONFLICT(job_name) DO UPDATE SET phase='running', started_at=EXCLUDED.started_at,
                finished_at=NULL,next_retry_at=NULL
        """, (job_name,))
    connection.commit()


def finish_ingestion_job(connection: Connection, job_name: str, *, phase: str,
                         retry_seconds: int | None = None, failure_kind: str | None = None) -> None:
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE ingestion_job_health
            SET phase=%s, finished_at=clock_timestamp(),
                last_success_at=CASE WHEN %s='current' THEN clock_timestamp() ELSE last_success_at END,
                last_failure_kind=COALESCE(%s,last_failure_kind),
                next_retry_at=clock_timestamp() + %s * INTERVAL '1 second'
            WHERE job_name=%s
        """, (phase, phase, failure_kind, retry_seconds, job_name))
    connection.commit()
