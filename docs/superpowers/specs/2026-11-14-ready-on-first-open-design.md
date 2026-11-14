# Ready-on-first-open intelligence bootstrap

## Intent

A new online Liminal installation must not start its browser-facing services
until it has enough public historical data and materialized scores to return
useful System Intelligence results. A person who runs `docker compose up
--build` should open the browser only after the application has completed the
same 90-day public-combat initialization that was previously deferred to the
02:00 UTC worker schedule.

## Goals

- Preserve the existing CCP reference bootstrap and optional Anoik enrichment.
- On a new database, import the last 90 days of EVE Ref public killmail
  archives for J-space, aggregate daily activity, and materialize residency,
  structure-loss, and eviction intelligence before backend, worker, or
  frontend services start.
- Emit clear progress for each archive day and each scoring phase so the
  Compose logs distinguish active initialization from a stalled dependency.
- Persist a durable completion marker only after every required initialization
  phase succeeds; normal restarts must skip completed work.
- If CCP or EVE Ref is unavailable or validation/import fails, stop startup
  safely and leave completed data intact so a later `docker compose up` can
  retry.

## Non-goals

- Change the existing 90-day retention window or claim completeness outside
  public EVE Ref coverage.
- Block startup on optional Anoik permanent-static enrichment.
- Backfill private Follow data, restore another machine's operational history,
  or lower the evidence thresholds used for public intelligence.

## Approaches considered

1. **Blocking first-run historical bootstrap (chosen).** The existing
   one-shot Compose bootstrap service imports all missing EVE Ref days and
   calculates the first score snapshot before dependent services start. It
   directly fulfills the ready-on-first-open requirement.
2. **Background historical job with a loading UI.** This starts faster but
   leaves the browser without usable intelligence on first open.
3. **Prebuilt database image.** This is fast but stale by release time,
   impractically large, and harder to verify than source-provenance imports.

## Design

### Bootstrap phases

The current `bootstrap` service becomes the single first-run orchestrator:

1. Apply Alembic migrations.
2. Ensure the CCP system/type foundation; optionally enrich permanent statics
   from Anoik without blocking success.
3. Calculate missing EVE Ref days for the configured 90-day lookback and
   import each archive with the existing J-space-only normalizer, daily
   aggregation, deduplication, coverage records, and source-run records.
4. Materialize the current residency scores, structure-loss correlations, and
   eviction events in the same order as the worker's normal 15-minute cycle.
5. Store a durable `initial_intelligence_bootstrap` completion record only
   after all required phases succeed.

Backend, worker, and frontend retain `service_completed_successfully`
dependencies on this service. The worker continues normal live polling,
scheduled catch-up, maintenance, and score refreshes only after the initial
snapshot exists.

### Idempotence and recovery

The bootstrap checks the durable completion record plus the expected
lookback/score configuration. A matching completed record exits immediately
on ordinary restart. If a previous first run was interrupted, the marker is
absent; the next run resumes from `archive_import_runs` and coverage records,
skipping successful days and retrying only missing or failed days. Score
materialization is safe to repeat.

CCP and EVE Ref are required data sources. Their failure causes a non-zero
bootstrap exit, keeping browser-facing services stopped rather than presenting
an empty system as ready. Anoik remains non-fatal and reports unavailable
statics. The bootstrap writes structured, human-readable progress lines for
phase start, each archive day, retry/failure, and completion.

### Configuration and visibility

Add `INITIAL_HISTORY_LOOKBACK_DAYS=90` as a documented environment setting.
The README explains that first startup can take several minutes or longer,
depending on network and source response time, and shows the `bootstrap` log
command. It also states that the app is only browser-ready when the bootstrap
container has exited successfully.

## Acceptance criteria

With a clean Docker volume and internet access, `docker compose up --build`
does not start backend, worker, or frontend until CCP import, the full
90-day EVE Ref catch-up, daily aggregation, and initial score materialization
have finished. Opening the browser then returns system metadata and available
public intelligence without waiting for 02:00 UTC or the next 15-minute score
slot. A restart performs no historical download after a successful bootstrap.
An interrupted import resumes safely, and CCP/EVE Ref failure visibly stops
startup without marking the system ready.
