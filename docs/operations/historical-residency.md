# Historical residency operations

## Foundation rebuild

The initial foundation imports the preceding 365 complete UTC EVE Ref archive days, then materializes public corporation and character residency observations. It is deliberately not complete until every requested archive import and every scheduled materialization succeeds.

Run it against the intended database only after a backup:

```sh
DATABASE_URL=... python -m app.cli.rebuild_historical_residency --lookback-days 365
```

It acquires a database advisory lock. A failed run is stored in `historical_residency_runs` with `status=failed` and an error summary. Re-run the same command with `--resume`; imports and aggregates are idempotent, so the fixed range is replayed safely. Do not mark the run complete manually.

If an EVE Ref daily archive returns 404, the rebuild continues importing later days and reconstructs the available history, but it does not mark the foundation complete. The rebuild command checks missing archive URLs hourly and resumes the fixed range automatically when they appear. The `archive_import_runs` table identifies the missing day. Keep the background rebuild process running; a permanent upstream gap requires operator investigation and must never be represented as a covered day.

## Evidence and limitations

Only a completed EVE Ref-covered day contributes to the 21-day inactivity window. R2Z2 can add current positive activity, but never proves a quiet day. `likely_evicted` requires established residency, a qualifying Tier 1 Upwell or Tier 2 POS Control Tower loss correlated to the resident, and covered inactivity. Tier 3 POCOs and secondary POS modules cannot start an eviction conclusion.

`likely_moved_out` and `historical_last_observed` are evidence-based labels, not claims of certainty. Character/system evidence is stored separately from corporation/system evidence.

## Recovery and retention

Back up the database before the one-time import. Raw killmail and daily aggregate partitions are retained only for the normal rolling window; permanent `residency_history`, `residency_observations`, structure-loss facts, and eviction facts survive retention. Investigate failed runs and archive coverage before retrying. The read-only `verify_history` release gate should be used on staging data before exposing historical reports publicly.
