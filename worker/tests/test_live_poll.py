from live_poll import LivePollSupervisor


class _Process:
    def __init__(self, returncode=None) -> None:
        self.returncode = returncode
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True


def test_starts_one_live_poll_while_the_previous_poll_is_running() -> None:
    process = _Process()
    starts = []
    supervisor = LivePollSupervisor()

    assert supervisor.start_if_idle(lambda: starts.append(process) or process) is True
    assert supervisor.start_if_idle(lambda: starts.append(_Process()) or _Process()) is False
    assert starts == [process]


def test_starts_a_new_live_poll_after_the_previous_process_finishes() -> None:
    first = _Process(returncode=0)
    second = _Process()
    supervisor = LivePollSupervisor(process=first)

    assert supervisor.start_if_idle(lambda: second) is True
    assert supervisor.process is second


def test_shutdown_terminates_only_an_active_live_poll() -> None:
    active = _Process()
    completed = _Process(returncode=0)

    LivePollSupervisor(process=active).stop()
    LivePollSupervisor(process=completed).stop()

    assert active.terminated is True
    assert completed.terminated is False
