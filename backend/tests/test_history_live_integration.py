from datetime import date
from urllib.error import HTTPError

from app.cli.run_live_ingestion import import_available_catchup_days, refresh_history_after_archive_catchup


def test_daily_archive_refreshes_history_only_after_all_downstream_facts(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr("app.cli.run_live_ingestion.refresh_corporation_residency_scores", lambda db, as_of: calls.append(("scores", as_of)))
    monkeypatch.setattr("app.cli.run_live_ingestion.refresh_structure_loss_correlations", lambda db: calls.append(("correlations", None)))
    monkeypatch.setattr("app.cli.run_live_ingestion.refresh_eviction_events", lambda db: calls.append(("evictions", None)))
    monkeypatch.setattr("app.cli.run_live_ingestion.materialize_history_as_of", lambda db, as_of: calls.append(("history", as_of)))
    monkeypatch.setattr("app.cli.run_live_ingestion.archive_window_start", lambda db: date(2025, 11, 14))
    monkeypatch.setattr("app.cli.run_live_ingestion.resolve_ruleset_id", lambda db, requested: "legacy")
    monkeypatch.setattr("app.cli.run_live_ingestion.previous_ruleset_id", lambda db: "previous")
    monkeypatch.setattr("app.cli.run_live_ingestion.prune_history_window", lambda db, cutoff, ruleset_id: calls.append(("prune", cutoff, ruleset_id)))

    refresh_history_after_archive_catchup(object(), as_of=date(2026, 11, 13))

    assert calls == [
        ("scores", date(2026, 11, 13)),
        ("correlations", None),
        ("evictions", None),
        ("history", date(2026, 11, 13)),
        ("prune", date(2025, 11, 14), "legacy"),
        ("prune", date(2025, 11, 14), "previous"),
    ]


def test_daily_catchup_continues_after_a_permanently_missing_archive(monkeypatch) -> None:
    imported = []
    aggregated = []
    days = [date(2026, 7, 12), date(2026, 7, 13), date(2026, 7, 14)]

    def import_archive(_db, _systems, day):
        imported.append(day)
        if day == days[1]:
            raise HTTPError("https://data.everef.net/missing", 404, "Not Found", {}, None)
        return 3

    monkeypatch.setattr("app.cli.run_live_ingestion.import_day", import_archive)
    monkeypatch.setattr("app.cli.run_live_ingestion.aggregate_day", lambda _db, day: aggregated.append(day))

    import_available_catchup_days(object(), {31000001}, days)

    assert imported == days
    assert aggregated == [days[0], days[2]]
