from datetime import UTC, date, datetime


def test_restart_after_missed_daily_hour_is_due():
    from catchup import CatchupSupervisor

    s = CatchupSupervisor()
    launches = []
    assert s.tick(
        now=datetime(2026, 11, 16, 18, tzinfo=UTC),
        monotonic=0,
        completed_through=date(2026, 11, 13),
        launch=lambda: launches.append(1) or Process(),
    )
    assert len(launches) == 1


class Process:
    def __init__(self, returncode=None):
        self.returncode = returncode

    def poll(self):
        return self.returncode


def test_running_catchup_never_launches_another():
    from catchup import CatchupSupervisor

    s = CatchupSupervisor()
    launches = []
    kwargs = dict(
        now=datetime(2026, 11, 16, 18, tzinfo=UTC),
        completed_through=None,
        launch=lambda: launches.append(1) or Process(),
    )
    s.tick(monotonic=0, **kwargs)
    assert not s.tick(monotonic=601, **kwargs)
    assert launches == [1]


def test_failed_catchup_retries_without_waiting_until_tomorrow():
    from catchup import CatchupSupervisor

    s = CatchupSupervisor()
    launches = []
    kwargs = dict(
        now=datetime(2026, 11, 16, 18, tzinfo=UTC),
        completed_through=date(2026, 11, 13),
        launch=lambda: launches.append(1) or Process(1),
    )
    assert s.tick(monotonic=0, **kwargs)
    assert not s.tick(monotonic=599, **kwargs)
    assert s.tick(monotonic=600, **kwargs)
    assert launches == [1, 1]


def test_persisted_completion_prevents_duplicate_run_after_restart():
    from catchup import CatchupSupervisor

    s = CatchupSupervisor()
    assert not s.tick(
        now=datetime(2026, 11, 16, 18, tzinfo=UTC),
        monotonic=0,
        completed_through=date(2026, 11, 15),
        launch=lambda: Process(),
    )


def test_new_day_becomes_due_at_two_utc():
    from catchup import CatchupSupervisor

    s = CatchupSupervisor()
    kwargs = dict(
        monotonic=0, completed_through=date(2026, 11, 15), launch=lambda: Process()
    )
    assert not s.tick(now=datetime(2026, 11, 17, 1, tzinfo=UTC), **kwargs)
    assert s.tick(now=datetime(2026, 11, 17, 2, tzinfo=UTC), **kwargs)


def test_retryable_old_gap_retries_even_if_latest_day_is_covered():
    from catchup import CatchupSupervisor

    s = CatchupSupervisor()
    assert s.tick(
        now=datetime(2026, 11, 16, 18, tzinfo=UTC),
        monotonic=0,
        completed_through=date(2026, 11, 15),
        retry_required=True,
        launch=lambda: Process(),
    )
