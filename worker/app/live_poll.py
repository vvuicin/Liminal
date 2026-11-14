"""Supervise the optional R2Z2 live-poll child process."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class LivePollProcess(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...


@dataclass
class LivePollSupervisor:
    process: LivePollProcess | None = None

    def start_if_idle(self, start: Callable[[], LivePollProcess]) -> bool:
        if self.process is not None and self.process.poll() is None:
            return False
        self.process = start()
        return True

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
