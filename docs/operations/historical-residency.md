# Historical residency operations

## Foundation rebuild

The initial foundation imports the newest 365 **available** complete UTC EVE Ref archive days, then materializes public corporation and character residency observations. It is deliberately not complete until 365 actual archives and every scheduled materialization succeed. `docker compose up --build` starts the browser immediately, runs schema and reference setup in `bootstrap`, runs the historical build in `foundation`, and starts the live `worker` only after `foundation` completes. The frontend checks `/api/v1/setup-status` every five seconds and hides search until the run is marked complete.

Run it against the intended database only after a backup:

```sh
DATABASE_URL=... python -m app.cli.rebuild_historical_residency --lookback-days 365
```

It acquires a database advisory lock. A failed run is stored in `historical_residency_runs` with `status=failed` and an error summary. Re-run the same command with `--resume`; completed archive days are skipped and the saved end date is preserved. Before replaying historical checkpoints, the builder clears generated observations and episodes from the incomplete run, including older scoring versions found in that run's date span, avoiding stale dates from an interrupted attempt. Do not mark the run complete manually. The completed run row is the durable readiness marker because routine retention later removes old archive tracking rows.

The builder reads EVE Ref's public yearly `index.json` files and selects the newest 365 listed archive dates through the fixed end date. It probes dates absent from the index within the candidate span because the index can lag behind newly uploaded files. If a listed file returns 404, it excludes that date and selects the next older archive. For example, if 2026-07-13 is absent from a window ending 2026-11-13, the builder adds 2025-11-13. This extends the calendar span to 366 days while keeping 365 covered days. The missing date remains recorded as failed in `archive_import_runs` until retention removes it; it never counts toward the 21-day inactivity rule. If the index or source is unavailable, `foundation` fails visibly and Docker retries it. Check `docker compose logs -f foundation` and `docker compose ps`. Restarting the Compose project resumes from the same persisted database volume.

## Evidence and limitations

Only a completed EVE Ref-covered day contributes to the 21-day inactivity window. R2Z2 can add current positive activity, but never proves a quiet day. `likely_evicted` requires established residency, a qualifying Tier 1 Upwell or Tier 2 POS Control Tower loss correlated to the resident, and covered inactivity. Tier 3 POCOs and secondary POS modules cannot start an eviction conclusion.

All player Upwell Citadels, Engineering Complexes, and Refineries (including Athanor and Tatara) are Tier 1. POS Control Towers are Tier 2. The system report hides Tier 3 losses. An owner with a Tier 1 or Tier 2 loss but no confirmed residency appears under “Possible past residents”; this does not establish occupancy dates or an eviction.

The `names` service starts after reference setup and resolves corporation names while the historical import continues. It prioritizes corporations before characters. If a report shows “Corporation name pending,” inspect `docker compose logs names` and the `corporations.resolution_status` counts. The page refreshes while visible names are unresolved; a missing name is not replaced by a numeric ID as the primary label.

The daily 02:00 UTC EVE Ref catch-up continues to later days when an archive returns 404. It leaves that day uncovered and retries it on future daily runs while the date remains in the rolling catch-up window. Other download or processing errors still fail the run and are visible in the worker logs.

`likely_moved_out` and `historical_last_observed` are evidence-based labels, not claims of certainty. Character/system evidence is stored separately from corporation/system evidence.

## Recovery and retention

Back up the database before the one-time import. The product target is a rolling picture of the newest 365 completed available EVE Ref archive days; missing days can make the calendar span longer. During algorithm tuning, `HISTORY_TUNING_MODE=true` retains normalized combat and participant facts within that window for replay, while raw JSON still expires after 14 days. The imported staging year currently uses about 1.1 GB for its combat and participant partition trees before raw payload pruning; check free disk space as data grows. After the scoring and eviction rules are validated, set `HISTORY_TUNING_MODE=false` to return detailed combat to a 90-day window. Daily aggregates, archive coverage, and derived history remain a rolling one-year picture. Investigate failed runs and archive coverage before retrying. The read-only `verify_history` release gate should be used on staging data before exposing historical reports publicly.
