"""Poll the R2Z2 feed independently of long-running daily worker jobs."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import time
from collections.abc import Callable

from live_poll import LivePollSupervisor

POLL_INTERVAL_SECONDS = 6.0
logger = logging.getLogger(__name__)
running = True


def run_live_polling(
    *,
    supervisor: LivePollSupervisor,
    launch: Callable,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    should_run: Callable[[], bool],
) -> None:
    next_poll_at = 0.0
    try:
        while should_run():
            now = monotonic()
            if now >= next_poll_at:
                next_poll_at = now + POLL_INTERVAL_SECONDS
                if not supervisor.start_if_idle(launch):
                    logger.info("R2Z2 live poll is still running")
            sleep(1.0)
    finally:
        supervisor.stop()


def _stop(_signal: int, _frame: object) -> None:
    global running
    running = False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("Liminal live ingestion started")
    run_live_polling(
        supervisor=LivePollSupervisor(),
        launch=lambda: subprocess.Popen(
            ["python", "-m", "app.cli.run_live_ingestion", "live"],
            env=os.environ.copy(),
        ),
        should_run=lambda: running,
    )
    logger.info("Liminal live ingestion stopped")


if __name__ == "__main__":
    main()
