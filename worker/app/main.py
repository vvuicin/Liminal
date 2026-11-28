"""Worker entry point for periodic public-ingestion jobs."""

import logging
import os
import signal
import subprocess
import time
from datetime import UTC, datetime, timedelta

import psycopg2

from catchup import CatchupSupervisor, historical_due

from app.esi.client import EsiCircuitOpen, EsiClient
from app.identity.resolver import BulkNameResolver, PostgresResolutionRepository
from app.observability.metrics import collect_operational_metrics
from app.setup.catchup_status import load_database_catchup_status

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
running = True
esi_client = EsiClient()


def resolve_pending_entities() -> None:
    """Resolve one bulk batch while retaining circuit state across job ticks."""
    try:
        with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
            summary = BulkNameResolver(
                esi_client,
                PostgresResolutionRepository(connection),
            ).resolve_pending()
        if summary.requests:
            logger.info(
                "Entity resolution completed: resolved=%s unresolvable=%s requests=%s",
                summary.resolved,
                summary.unresolvable,
                summary.requests,
            )
    except EsiCircuitOpen as error:
        logger.warning("Entity resolution paused by ESI error budget: %s", error)
    except Exception:
        logger.exception("Entity resolution batch failed")


def refresh_operational_metrics() -> None:
    try:
        with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
            collect_operational_metrics(
                connection,
                esi_budget=esi_client.error_budget.snapshot(),
            )
    except Exception:
        logger.exception("Operational metric refresh failed")


def stop_worker(_signal: int, _frame: object) -> None:
    global running
    logger.info("Worker shutdown requested")
    running = False


signal.signal(signal.SIGTERM, stop_worker)
signal.signal(signal.SIGINT, stop_worker)
last_housekeeping_minute: int | None = None
catchup_supervisor = CatchupSupervisor(retry_jitter_seconds=60)
historical_process: subprocess.Popen | None = None
next_historical_attempt_at = 0.0
historical_deadline = 0.0
last_catchup_check_minute = None
last_maintenance_day = None
last_reference_day = None
reference_process: subprocess.Popen | None = None
value_process: subprocess.Popen | None = None
last_value_minute: tuple | None = None
next_maintenance_attempt_at = 0.0
last_score_slot = None
logger.info("Liminal worker started")


def reference_checked_today(day) -> bool:
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT count(*) FROM reference_refresh_state
               WHERE source_name IN ('anoik','ccp_sde')
                 AND (last_attempt_at AT TIME ZONE 'UTC')::date=%s""",
            (day,),
        )
        return cursor.fetchone()[0] == 2


while running:
    now = datetime.now(UTC)
    monotonic_now = time.monotonic()
    if now.minute != last_housekeeping_minute:
        last_housekeeping_minute = now.minute
        # Resolution is a separate job after ingestion; the ingestion path
        # itself never performs per-entity or bulk ESI calls.
        resolve_pending_entities()
        refresh_operational_metrics()
    value_slot = (now.date(), now.hour, now.minute)
    if value_slot != last_value_minute and (value_process is None or value_process.poll() is not None):
        last_value_minute = value_slot
        value_process = subprocess.Popen(
            ["python", "-m", "app.cli.backfill_recent_kill_values", "--max-systems", "30"],
            env=os.environ.copy(),
        )
    if now.minute != last_catchup_check_minute:
        last_catchup_check_minute = now.minute
        try:
            with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""SELECT completed_through,retry_required,historical_checked_on,historical_retry_at,
                        history_refresh_required OR historical_started_at IS NOT NULL
                        OR EXISTS (SELECT 1 FROM historical_archive_checks
                                WHERE pending_since IS NOT NULL AND next_attempt_at <= clock_timestamp())
                        FROM daily_reconciliation_state WHERE singleton""")
                    (completed_through, retry_required, historical_checked_on,
                     historical_retry_at, historical_due_work) = cursor.fetchone()
                live_current = load_database_catchup_status(connection).live_phase == "current"
            if historical_process is not None:
                exit_code = historical_process.poll()
                if exit_code is not None:
                    if exit_code and exit_code != -signal.SIGTERM:
                        logger.error("Historical archive worker exited with status %s", exit_code)
                    historical_process = None
            history_running = historical_process is not None
            expected = now.date() - timedelta(days=1 if now.hour >= 2 else 2)
            if history_running and (monotonic_now >= historical_deadline
                    or retry_required or completed_through is None or completed_through < expected):
                logger.info("Stopping historical batch to release the archive worker")
                historical_process.terminate()
            if not history_running:
                catchup_supervisor.tick(
                    now=now, monotonic=monotonic_now,
                    completed_through=completed_through, retry_required=retry_required,
                    launch=lambda: subprocess.Popen(
                        ["python", "-m", "app.cli.run_live_ingestion", "catchup",
                         "--lookback-days", "90", "--scope", "recent"],
                        env=os.environ.copy()),
                )
            recent_running = (catchup_supervisor.process is not None
                              and catchup_supervisor.process.poll() is None)
            if (not recent_running and not history_running
                    and monotonic_now >= next_historical_attempt_at
                    and historical_due(
                        now=now, completed_through=completed_through,
                        retry_required=retry_required, live_current=live_current,
                        checked_on=historical_checked_on,
                        queue_due=historical_due_work, retry_at=historical_retry_at)):
                historical_process = subprocess.Popen(
                    ["python", "-m", "app.cli.run_live_ingestion", "catchup",
                     "--lookback-days", "90", "--scope", "historical"],
                    env=os.environ.copy(),
                )
                next_historical_attempt_at = monotonic_now + 60
                historical_deadline = monotonic_now + 180
        except Exception:
            logger.exception('Could not launch daily reconciliation')
    if now.hour >= 4 and last_reference_day != now.date() and (reference_process is None or reference_process.poll() is not None):
        last_reference_day = now.date()
        try:
            if not reference_checked_today(now.date()):
                reference_process = subprocess.Popen(
                    ["python", "-m", "app.cli.refresh_reference"],
                    env=os.environ.copy(),
                )
        except Exception:
            logger.exception("Could not check reference refresh schedule")
            last_reference_day = None
    if now.hour >= 3 and last_maintenance_day != now.date() and monotonic_now >= next_maintenance_attempt_at:
        maintenance = subprocess.run(
            ["python", "-m", "app.cli.run_maintenance"],
            check=False,
            env=os.environ.copy(),
        )
        if maintenance.returncode == 0:
            last_maintenance_day = now.date()
        else:
            next_maintenance_attempt_at = time.monotonic() + 600
    score_slot = (now.date(), now.hour, now.minute // 15)
    if now.minute % 15 == 0 and last_score_slot != score_slot:
        last_score_slot = score_slot
        subprocess.run(
            ["python", "-m", "app.cli.refresh_residency_scores"],
            check=False,
            env=os.environ.copy(),
        )
    time.sleep(1)
catchup_supervisor.stop()
if historical_process is not None and historical_process.poll() is None:
    historical_process.terminate()
    try:
        historical_process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        historical_process.kill()
        historical_process.wait()
logger.info("Liminal worker stopped")
