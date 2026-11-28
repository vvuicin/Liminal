"""Supervise a durable daily catch-up without blocking other worker jobs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from random import uniform
from subprocess import TimeoutExpired
from typing import Any


def historical_due(
    *, now: datetime, completed_through: date | None,
    retry_required: bool, live_current: bool, checked_on: date | None,
    queue_due: bool = False, retry_at: datetime | None = None,
) -> bool:
    """Permit slow corrections only after the recent archive and live feed are current."""
    return (
        now.hour >= 4
        and completed_through is not None
        and completed_through >= now.date() - timedelta(days=1)
        and not retry_required
        and live_current
        and (retry_at is None or retry_at <= now)
        and (checked_on is None or checked_on < now.date() or queue_due)
    )


@dataclass
class CatchupSupervisor:
    process: Any = None
    next_attempt: float = 0.0
    retry_seconds: float = 600.0
    retry_jitter_seconds: float = 0.0

    def tick(
        self,
        *,
        now: datetime,
        monotonic: float,
        completed_through: date | None,
        launch: Callable,
        retry_required: bool = False,
    ) -> bool:
        if self.process is not None:
            result = self.process.poll()
            if result is None:
                return False
            if result:
                logging.getLogger(__name__).error("Recent archive worker exited with status %s", result)
            self.process = None
        expected = now.date() - timedelta(days=1 if now.hour >= 2 else 2)
        if (
            not retry_required
            and completed_through is not None
            and completed_through >= expected
        ):
            return False
        if monotonic < self.next_attempt:
            return False
        self.process = launch()
        self.next_attempt = monotonic + self.retry_seconds + uniform(0, self.retry_jitter_seconds)
        return True

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=30)
            except TimeoutExpired:
                self.process.kill()
                self.process.wait()
