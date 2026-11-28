"""Safe future-partition creation, payload pruning, and rolling retention."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from time import monotonic

from psycopg2 import sql
from psycopg2.extensions import connection as Connection

from app.history.window import archive_window_start
from app.history.replay import HISTORY_REPLAY_LOCK_ID
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID

PARTITION_PARENTS = {
    "killmail_participants": "combat",
    "killmails": "combat",
    "character_system_daily": "daily",
    "corp_system_daily": "daily",
}


@dataclass(frozen=True)
class RetentionConfig:
    raw_json_days: int = 14
    combat_days: int = 90
    daily_days: int = 180
    coverage_days: int = 180
    maintenance_run_days: int = 30
    future_months: int = 2
    tuning_mode: bool = False
    archive_window_days: int = 365

    def __post_init__(self) -> None:
        if min(
            self.raw_json_days,
            self.combat_days,
            self.daily_days,
            self.coverage_days,
            self.maintenance_run_days,
            self.archive_window_days,
        ) < 1:
            raise ValueError("retention windows must be positive")
        if self.future_months < 1 or self.future_months > 12:
            raise ValueError("future_months must be between 1 and 12")


@dataclass(frozen=True)
class MaintenanceResult:
    raw_json_pruned: int
    dropped_partitions: tuple[str, ...]


class MaintenanceDeferred(RuntimeError):
    """A replay is reading source partitions; retry maintenance later."""


def add_months(month: date, count: int) -> date:
    absolute = month.year * 12 + month.month - 1 + count
    return date(absolute // 12, absolute % 12 + 1, 1)


def expired_partition_names(
    rows: list[tuple[str, str]],
    *,
    now: datetime,
    combat_days: int,
    daily_days: int,
    tuning_mode: bool = False,
    source_cutoff: date | None = None,
) -> list[str]:
    expired: list[str] = []
    for parent, child in rows:
        prefix = f"{parent}_"
        if parent not in PARTITION_PARENTS or not child.startswith(prefix):
            continue
        try:
            month = datetime.strptime(child.removeprefix(prefix), "%Y_%m").date().replace(day=1)
        except ValueError:
            continue
        if source_cutoff is not None and (tuning_mode or PARTITION_PARENTS[parent] == "daily"):
            cutoff = source_cutoff
        else:
            retention = combat_days if PARTITION_PARENTS[parent] == "combat" else daily_days
            cutoff = (now - timedelta(days=retention)).date()
        if add_months(month, 1) <= cutoff:
            expired.append(child)
    return expired


def ensure_future_partitions(
    connection: Connection,
    *,
    now: datetime,
    future_months: int,
) -> None:
    current = now.date().replace(day=1)
    with connection.cursor() as cursor:
        for offset in range(future_months + 1):
            cursor.execute(
                "SELECT ensure_liminal_monthly_partitions(%s)",
                (add_months(current, offset),),
            )


def run_retention(
    connection: Connection,
    *,
    config: RetentionConfig = RetentionConfig(),
    now: datetime | None = None,
) -> MaintenanceResult:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        acquired = cursor.fetchone()[0]
    if not acquired:
        connection.rollback()
        raise MaintenanceDeferred("historical replay is reading source partitions")
    connection.commit()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT EXISTS(
                SELECT 1 FROM historical_replay_runs WHERE status='running'
                  AND checkpoint_days IS NOT NULL
                  AND updated_at >= clock_timestamp() - interval '30 minutes'
              )""")
            replay_in_progress = cursor.fetchone()[0]
        if replay_in_progress:
            raise MaintenanceDeferred("historical replay is between checkpoint batches")
        return _run_retention_unlocked(connection, config=config, now=now)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        connection.commit()


def _run_retention_unlocked(
    connection: Connection,
    *,
    config: RetentionConfig = RetentionConfig(),
    now: datetime | None = None,
) -> MaintenanceResult:
    observed_at = (now or datetime.now(UTC)).astimezone(UTC)
    started = monotonic()
    run_id = None
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO maintenance_runs(started_at,status) VALUES (%s,'running') RETURNING run_id",
            (observed_at,),
        )
        run_id = cursor.fetchone()[0]
    connection.commit()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        source_cutoff = archive_window_start(connection, config.archive_window_days)
        if not config.tuning_mode:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT EXISTS(SELECT 1 FROM historical_residency_runs
                       WHERE run_key='historical_residency_foundation' AND status='completed')"""
                )
                if not cursor.fetchone()[0]:
                    raise RuntimeError("source retention requires a completed historical foundation")
        ensure_future_partitions(
            connection,
            now=observed_at,
            future_months=config.future_months,
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE killmails SET raw_json=NULL WHERE raw_json IS NOT NULL AND occurred_at < %s",
                (observed_at - timedelta(days=config.raw_json_days),),
            )
            pruned = cursor.rowcount
            cursor.execute("DELETE FROM data_coverage_daily WHERE day < %s", (source_cutoff,))
            cursor.execute("DELETE FROM archive_import_runs WHERE day < %s", (source_cutoff,))
            cursor.execute("DELETE FROM historical_archive_checks WHERE day < %s", (source_cutoff,))
            cursor.execute(
                "DELETE FROM maintenance_runs WHERE started_at < %s AND run_id <> %s",
                (observed_at - timedelta(days=config.maintenance_run_days), run_id),
            )
            cursor.execute(
                """SELECT parent.relname, child.relname FROM pg_inherits
                   JOIN pg_class parent ON parent.oid=inhparent
                   JOIN pg_class child ON child.oid=inhrelid
                   WHERE parent.relname IN
                     ('killmails','killmail_participants','character_system_daily','corp_system_daily')"""
            )
            expired = expired_partition_names(
                cursor.fetchall(),
                now=observed_at,
                combat_days=config.combat_days,
                daily_days=config.daily_days,
                tuning_mode=config.tuning_mode,
                source_cutoff=source_cutoff,
            )
            # Child participants go before killmails. Names are selected from
            # pg_catalog and safely quoted, never accepted from user input.
            order = {name: index for index, name in enumerate(PARTITION_PARENTS)}
            expired.sort(key=lambda name: order.get(name.rsplit("_20", 1)[0], 99))
            for partition in expired:
                cursor.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(partition)))
            cursor.execute(
                """UPDATE maintenance_runs SET status='completed',completed_at=%s,
                     raw_json_pruned=%s,dropped_partitions=%s WHERE run_id=%s""",
                (observed_at + timedelta(seconds=monotonic() - started), pruned, expired, run_id),
            )
        connection.commit()
        return MaintenanceResult(pruned, tuple(expired))
    except Exception as error:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE maintenance_runs SET status='failed',completed_at=%s,error=%s
                   WHERE run_id=%s""",
                (observed_at + timedelta(seconds=monotonic() - started), str(error)[:1000], run_id),
            )
        connection.commit()
        raise
