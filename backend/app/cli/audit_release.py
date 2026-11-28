"""Report a read-only snapshot of Liminal's data coverage and release health."""

import argparse
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json

import psycopg2
from psycopg2.extras import RealDictCursor

from app.core.config import settings
from app.history.ruleset import target_ruleset_id
from app.observability.release_signals import release_signals
from app.setup.catchup_status import load_database_catchup_status


def _one(cursor, sql, params=None):
    cursor.execute(sql, params)
    row = cursor.fetchone()
    return dict(row) if row is not None else {}


def _many(cursor, sql, params=None):
    cursor.execute(sql, params)
    return [dict(row) for row in cursor.fetchall()]


def _iso(value):
    return value.isoformat()


def audit_release(connection, *, now=None, backup_verified_at=None, disk_free_bytes=None, http_5xx=None):
    observed = (now or datetime.now(UTC)).astimezone(UTC)
    required_day = observed.date() - timedelta(days=1)
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute("SET LOCAL statement_timeout = '20s'")
        live = _one(cursor, """
            SELECT last_sequence, target_sequence, target_checked_at, updated_at,
                   greatest(target_sequence - last_sequence, 0) AS lag_feed_entries
            FROM ingestion_cursors WHERE source_name='r2z2'
        """)
        freshness = load_database_catchup_status(connection, now=observed)
        live["phase"] = freshness.live_phase
        live.setdefault("lag_feed_entries", None)
        if live.get("target_checked_at") is not None:
            live["target_age_seconds"] = max(0, (observed - live["target_checked_at"]).total_seconds())

        archive = _one(cursor, """
            SELECT count(*) AS completed_days, min(day) AS first_completed_day,
                   max(day) AS last_completed_day, greatest(count(*) - 365, 0) AS excess_days
            FROM archive_import_runs WHERE status='completed'
        """)
        archive.update(_one(cursor, """
            SELECT completed_through, last_success_at, retry_required, catchup_started_at,
                   catchup_updated_at, catchup_processed, catchup_total,
                   historical_checked_on, historical_finished_on
            FROM daily_reconciliation_state WHERE singleton
        """))
        archive["required_day"] = required_day
        gaps = _many(cursor, """
            SELECT expected.day::date AS day, COALESCE(a.last_attempt_at, a.checked_at) AS checked_at,
                   COALESCE(a.attempt_phase, CASE WHEN a.day IS NULL THEN 'unchecked'
                        ELSE 'failed' END) AS phase
            FROM generate_series(%s::date, %s::date, '1 day') AS expected(day)
            LEFT JOIN archive_import_runs a ON a.day=expected.day::date
            WHERE a.status IS DISTINCT FROM 'completed' ORDER BY expected.day
        """, (archive["first_completed_day"] or required_day - timedelta(days=6), required_day))
        archive["missing_days"] = [gap["day"] for gap in gaps]
        archive["gaps"] = gaps

        history = _one(cursor, """
            SELECT ruleset_id AS active_ruleset, previous_ruleset_id AS rollback_ruleset,
                   automation_paused,
                   (SELECT history_generation FROM reference_refresh_state WHERE source_name='ccp_sde')
                       AS reference_generation
            FROM active_history_ruleset WHERE singleton
        """)
        history["target_ruleset"] = target_ruleset_id(connection)
        history["candidate"] = _one(cursor, """
            SELECT ruleset_id, status, checkpoint_index, source_revision, started_at, finished_at
            FROM historical_replay_runs WHERE ruleset_id=%s AND status<>'promoted'
        """, (history["target_ruleset"],))
        history["pending"] = history["target_ruleset"] != history.get("active_ruleset")
        history["phase"] = freshness.history.phase
        history["reason"] = freshness.history.reason

        jobs = _one(cursor, """
            SELECT (SELECT count(*) FROM historical_residency_runs WHERE status='failed') AS failed_foundations,
                   (SELECT count(*) FROM historical_replay_runs WHERE status='failed') AS failed_replays,
                   (SELECT count(*) FROM maintenance_runs WHERE status='failed') AS failed_maintenance,
                   (SELECT max(completed_at) FROM maintenance_runs
                        WHERE status='completed' AND completed_at >= started_at) AS last_maintenance,
                   (SELECT count(*) FROM maintenance_runs WHERE completed_at < started_at)
                       AS invalid_maintenance_clock,
                   (SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0)
                       AS blocked_sessions
        """)
        jobs.update(_one(cursor, """
            SELECT ARRAY(SELECT source_name FROM reference_refresh_state
                         WHERE last_status='failed' ORDER BY source_name) AS failed_references,
                   (SELECT min(pending_since) FROM historical_archive_checks
                    WHERE outcome IS DISTINCT FROM 'awaiting_source') AS oldest_pending_correction
        """))
        jobs["ingestion"] = _many(cursor, """
            SELECT job_name,phase,started_at,finished_at,last_success_at,last_failure_kind,next_retry_at,
                   CASE job_name
                       WHEN 'live' THEN (SELECT GREATEST(updated_at,target_checked_at)
                                         FROM ingestion_cursors WHERE source_name='r2z2')
                       WHEN 'archive_historical' THEN (SELECT historical_updated_at
                                         FROM daily_reconciliation_state WHERE singleton)
                       ELSE (SELECT catchup_updated_at FROM daily_reconciliation_state WHERE singleton)
                   END AS heartbeat_at
            FROM ingestion_job_health ORDER BY job_name
        """)
        database = _one(cursor, """
            SELECT (SELECT version_num FROM alembic_version) AS schema_revision,
                   pg_database_size(current_database()) AS physical_bytes,
                   (SELECT count(*) FROM wormhole_systems) AS reference_systems
        """)
        database["relations"] = _many(cursor, """
            SELECT schemaname AS schema, relname AS relation, n_live_tup AS estimated_rows,
                   pg_table_size(relid) AS table_bytes, pg_indexes_size(relid) AS index_bytes
            FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC, relname
        """)
        database["invalid_constraints"] = _many(cursor, """
            SELECT conrelid::regclass::text AS relation, conname AS constraint
            FROM pg_constraint WHERE NOT convalidated ORDER BY 1, 2
        """)
        database["old_partitions"] = _many(cursor, """
            SELECT child.relname AS partition, pg_total_relation_size(child.oid) AS bytes
            FROM pg_inherits JOIN pg_class child ON child.oid=inhrelid
            WHERE inhparent IN ('killmails'::regclass,'killmail_participants'::regclass,
                                'corp_system_daily'::regclass,'character_system_daily'::regclass)
              AND child.relname ~ '[0-9]{4}_(0[1-9]|1[0-2])$'
              AND right(child.relname,7) < to_char(%s::date,'YYYY_MM')
            ORDER BY 1
        """, (archive["first_completed_day"] or required_day - timedelta(days=364),))
        database["test_markers"] = _one(cursor, """
            SELECT (SELECT count(*) FROM maintenance_runs WHERE completed_at < started_at)
                        AS reversed_maintenance_timestamps,
                   (SELECT count(*) FROM pg_inherits WHERE inhrelid::regclass::text LIKE '%%2020_01')
                        AS january_2020_partitions
        """)
        database["test_markers"].update(_one(cursor, """
            SELECT (SELECT count(*) FROM killmails WHERE source_name='test' OR source_key IN ('fixture','test'))
                        AS fixture_killmails,
                   (SELECT count(*) FROM eve_type_classifications WHERE source_version='test') AS fixture_types,
                   (SELECT count(*) FROM wormhole_systems WHERE source_name='test') AS fixture_systems
        """))
        database["logical_rows_estimate"] = sum(row["estimated_rows"] for row in database["relations"])

    report = {"observed_at": observed, "live": live, "daily_archive": archive,
              "history": history, "jobs": jobs, "database": database}
    report["signals"] = release_signals(report, now=observed, backup_verified_at=backup_verified_at,
                                        disk_free_bytes=disk_free_bytes, http_5xx=http_5xx)
    return json.loads(json.dumps(report, default=_iso))


def render_report(report):
    live, archive, history, jobs, db = (
        report[key] for key in ("live", "daily_archive", "history", "jobs", "database")
    )
    gaps = ", ".join(f"{gap['day']} ({gap['phase']})" for gap in archive["gaps"]) or "none"
    return "\n".join([
        f"Liminal release audit at {report['observed_at']}",
        f"R2Z2 {live['phase']}, lag {live['lag_feed_entries']} feed entries, "
        f"target checked {live.get('target_checked_at') or 'never'}",
        f"Daily archive {archive['completed_days']} completed days, "
        f"latest {archive['last_completed_day']}, required {archive['required_day']}",
        f"Coverage gaps: {gaps}",
        f"History {history['active_ruleset']}, target {history['target_ruleset']}, "
        f"rollback {history.get('rollback_ruleset')}",
        f"Jobs: {json.dumps(jobs)}",
        f"PostgreSQL {db['schema_revision']}, {db['physical_bytes']} bytes, "
        f"{db['logical_rows_estimate']} estimated rows",
        f"Invalid constraints: {len(db['invalid_constraints'])}, old partitions: {len(db['old_partitions'])}",
        f"Test residue candidates: {json.dumps(db['test_markers'])}",
        *(f"{name}: {signal['level']} — {signal['detail']}" for name, signal in report["signals"].items()),
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--backup-verified-at", type=datetime.fromisoformat)
    parser.add_argument("--disk-free-bytes", type=int)
    parser.add_argument("--http-5xx", type=int, help="5xx responses observed in five minutes")
    args = parser.parse_args()
    if args.backup_verified_at and args.backup_verified_at.tzinfo is None:
        parser.error("--backup-verified-at must include a UTC offset")
    if any(value is not None and value < 0 for value in (args.disk_free_bytes, args.http_5xx)):
        parser.error("operator counts cannot be negative")
    with closing(psycopg2.connect(settings.database_url, connect_timeout=5)) as connection:
        report = audit_release(connection, backup_verified_at=args.backup_verified_at,
                               disk_free_bytes=args.disk_free_bytes, http_5xx=args.http_5xx)
    print(json.dumps(report, indent=2) if args.json else render_report(report))


if __name__ == "__main__":
    main()
