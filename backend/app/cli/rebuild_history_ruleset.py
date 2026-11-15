"""Build a versioned history candidate after rule changes, then promote it."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import time

import psycopg2

from app.history.replay import (
    ReplayResult,
    rebuild_candidate,
    retire_obsolete_rulesets,
    rollback_ruleset,
)
from app.history.ruleset import target_ruleset_id

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
running = True


def _stop(_signal: int, _frame: object) -> None:
    global running
    running = False


def run_once(connection, *, archive_count: int = 365) -> ReplayResult:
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
        connection, ruleset_id=target, archive_count=archive_count
    )
    retire_obsolete_rulesets(connection, target_ruleset_id=target)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="Keep checking for rule changes")
    parser.add_argument("--interval-seconds", type=int, default=60)
    parser.add_argument("--archive-count", type=int, default=365)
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
                result = run_once(connection, archive_count=args.archive_count)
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
