"""Worker entry point for periodic public-ingestion jobs."""

import logging
import os
import signal
import subprocess
import time
from datetime import UTC, datetime

import psycopg2
from live_poll import LivePollSupervisor

from app.esi.client import EsiCircuitOpen, EsiClient
from app.identity.resolver import BulkNameResolver, PostgresResolutionRepository
from app.observability.metrics import collect_operational_metrics

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
running = True
esi_client = EsiClient()
live_poll = LivePollSupervisor()
LIVE_POLL_INTERVAL_SECONDS = 6.0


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
    live_poll.stop()


signal.signal(signal.SIGTERM, stop_worker)
signal.signal(signal.SIGINT, stop_worker)
next_live_poll_at = 0.0
last_housekeeping_minute: int | None = None
last_catchup_day = None
last_maintenance_day = None
next_maintenance_attempt_at = 0.0
last_score_slot = None
logger.info("Liminal worker started")
while running:
    now = datetime.now(UTC)
    monotonic_now = time.monotonic()
    # R2Z2 requires at least six seconds after an unavailable next item. The
    # child also applies a shared 10 requests/second request pacer while it
    # catches up, so this frequent check stays below the source's ceiling.
    if monotonic_now >= next_live_poll_at:
        next_live_poll_at = monotonic_now + LIVE_POLL_INTERVAL_SECONDS
        if not live_poll.start_if_idle(
            lambda: subprocess.Popen(
                ["python", "-m", "app.cli.run_live_ingestion", "live"],
                env=os.environ.copy(),
            )
        ):
            logger.info("R2Z2 live poll is still waiting; continuing independent worker work")
    if now.minute != last_housekeeping_minute:
        last_housekeeping_minute = now.minute
        # Resolution is a separate job after ingestion; the ingestion path
        # itself never performs per-entity or bulk ESI calls.
        resolve_pending_entities()
        refresh_operational_metrics()
    if now.hour == 2 and last_catchup_day != now.date():
        last_catchup_day = now.date()
        subprocess.run(
            ["python", "-m", "app.cli.run_live_ingestion", "catchup", "--lookback-days", "90"],
            check=False,
            env=os.environ.copy(),
        )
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
        # Establish the current versioned score snapshot before correlating
        # holding-corp losses to residents.
        subprocess.run(
            ["python", "-m", "app.cli.refresh_residency_scores"],
            check=False,
            env=os.environ.copy(),
        )
        subprocess.run(
            ["python", "-m", "app.cli.refresh_structure_loss_correlations"],
            check=False,
            env=os.environ.copy(),
        )
        subprocess.run(
            ["python", "-m", "app.cli.refresh_eviction_events"],
            check=False,
            env=os.environ.copy(),
        )
        # Re-materialize immediately so a confirmed likely eviction cannot
        # remain in the public current-resident snapshot for another interval.
        subprocess.run(
            ["python", "-m", "app.cli.refresh_residency_scores"],
            check=False,
            env=os.environ.copy(),
        )
    time.sleep(1)
logger.info("Liminal worker stopped")
