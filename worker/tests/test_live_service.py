from live import run_live_polling
from live_poll import LivePollSupervisor


class _CompletedProcess:
    def poll(self):
        return 0

    def terminate(self):
        raise AssertionError("completed poll should not be terminated")


def test_live_service_starts_a_poll_every_six_seconds() -> None:
    elapsed = [0.0]
    starts = []

    def sleep(seconds: float) -> None:
        elapsed[0] += seconds

    run_live_polling(
        supervisor=LivePollSupervisor(),
        launch=lambda: starts.append(elapsed[0]) or _CompletedProcess(),
        monotonic=lambda: elapsed[0],
        sleep=sleep,
        should_run=lambda: elapsed[0] < 13,
    )

    assert starts == [0.0, 6.0, 12.0]
