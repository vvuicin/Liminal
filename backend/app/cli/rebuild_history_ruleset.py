"""Build a versioned history candidate after rule changes, then promote it."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import time
from datetime import UTC, date, datetime, timedelta

import psycopg2

from app.history.replay import (
    ReplayResult,
    rebuild_candidate,
    retire_obsolete_rulesets,
    rollback_ruleset,
)
from app.history.ruleset import target_ruleset_id
from app.setup.catchup_status import load_database_catchup_status

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
running = True


def replay_watch_ready(
    *, now: datetime, completed_through: date | None,
    retry_required: bool, live_phase: str, archive_phase: str,
    historical_finished_on: date | None,
) -> bool:
    """Avoid rebuilding a candidate while sources are still recovering."""
    expected = now.date() - timedelta(days=1 if now.hour >= 2 else 2)
    return (
        completed_through is not None and completed_through >= expected
        and not retry_required and live_phase == "current"
        and archive_phase == "current"
        and historical_finished_on is not None
        and historical_finished_on >= now.date()
    )


def watch_sources_ready(connection) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("""SELECT completed_through,retry_required,historical_finished_on
                       FROM daily_reconciliation_state WHERE singleton""")
        completed_through, retry_required, historical_finished_on = cursor.fetchone()
    status = load_database_catchup_status(connection)
    return replay_watch_ready(
        now=datetime.now(UTC), completed_through=completed_through,
        retry_required=retry_required, live_phase=status.live_phase,
        archive_phase=status.archive_phase,
        historical_finished_on=historical_finished_on,
    )


def _stop(_signal: int, _frame: object) -> None:
    global running
    running = False


def run_once(connection, *, archive_count: int = 365, max_checkpoints: int | None = None) -> ReplayResult:
    target = target_ruleset_id(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT ruleset_id,automation_paused FROM active_history_ruleset WHERE singleton=true"
        )
        active, paused = cursor.fetchone()
    connection.commit()
    if paused or active == target:
        retire_obsolete_rulesets(connection, target_ruleset_id=target)
        return ReplayResult(active, 0, False, skipped=True)
    result = rebuild_candidate(
        connection, ruleset_id=target, archive_count=archive_count,
        max_checkpoints=max_checkpoints, verify_target=True,
    )
    retire_obsolete_rulesets(connection, target_ruleset_id=target)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="Keep checking for rule changes")
    parser.add_argument("--interval-seconds", type=int, default=60)
    parser.add_argument("--archive-count", type=int, default=365)
    parser.add_argument("--max-checkpoints", type=int)
    parser.add_argument("--rollback", metavar="RULESET_ID")
    parser.add_argument("--resume-automation", action="store_true")
    args = parser.parse_args()
    if args.interval_seconds < 5:
        parser.error("--interval-seconds must be at least 5")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        if args.rollback:
            rollback_ruleset(connection, args.rollback)
            logger.info("Restored history ruleset %s; automatic promotion paused", args.rollback)
            return
        if args.resume_automation:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE active_history_ruleset SET automation_paused=false WHERE singleton=true"
                )
            connection.commit()
            logger.info("Automatic history promotion resumed")
            if not args.watch:
                return
        while running:
            try:
                if args.watch and not watch_sources_ready(connection):
                    connection.commit()
                    time.sleep(args.interval_seconds)
                    continue
                result = run_once(connection, archive_count=args.archive_count,
                                  max_checkpoints=args.max_checkpoints or (8 if args.watch else None))
                if result.promoted:
                    logger.info(
                        "Promoted %s after %s checkpoints",
                        result.ruleset_id, result.completed_checkpoints,
                    )
            except Exception:
                connection.rollback()
                logger.exception("Historical candidate rebuild failed")
                if not args.watch:
                    raise
            if not args.watch:
                return
            time.sleep(args.interval_seconds)


if __name__ == "__main__":
    main()
