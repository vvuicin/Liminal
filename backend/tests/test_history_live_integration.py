from datetime import date

from app.cli.run_live_ingestion import refresh_history_after_archive_catchup


def test_daily_archive_refreshes_history_only_after_all_downstream_facts(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr("app.cli.run_live_ingestion.refresh_corporation_residency_scores", lambda db, as_of: calls.append(("scores", as_of)))
    monkeypatch.setattr("app.cli.run_live_ingestion.refresh_structure_loss_correlations", lambda db: calls.append(("correlations", None)))
    monkeypatch.setattr("app.cli.run_live_ingestion.refresh_eviction_events", lambda db: calls.append(("evictions", None)))
    monkeypatch.setattr("app.cli.run_live_ingestion.materialize_history_as_of", lambda db, as_of: calls.append(("history", as_of)))

    refresh_history_after_archive_catchup(object(), as_of=date(2026, 11, 13))

    assert calls == [
        ("scores", date(2026, 11, 13)),
        ("correlations", None),
        ("evictions", None),
        ("history", date(2026, 11, 13)),
    ]
