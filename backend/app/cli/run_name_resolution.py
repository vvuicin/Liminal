"""Resolve names continuously while historical imports create new entities."""

from __future__ import annotations

import logging
import os
import signal
import time

import psycopg2

from app.esi.client import EsiCircuitOpen, EsiClient
from app.identity.resolver import BulkNameResolver, PostgresResolutionRepository

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
running = True


def stop(_signal: int, _frame: object) -> None:
    global running
    running = False


def main() -> None:
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    client = EsiClient()
    while running:
        try:
            with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
                summary = BulkNameResolver(
                    client, PostgresResolutionRepository(connection)
                ).resolve_pending()
            if summary.requests:
                logger.info(
                    "Entity names: resolved=%s unresolvable=%s requests=%s",
                    summary.resolved, summary.unresolvable, summary.requests,
                )
            pause = 5 if summary.requests else 30
        except EsiCircuitOpen as error:
            logger.warning("Name resolution paused by ESI error budget: %s", error)
            pause = max(5, error.retry_after)
        except Exception:
            logger.exception("Name resolution batch failed")
            pause = 30
        if running:
            time.sleep(pause)


if __name__ == "__main__":
    main()
