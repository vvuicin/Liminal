# Liminal

Liminal is an explainable, public-combat intelligence service for EVE Online
wormhole space. It is deliberately limited to J-space.

## Local development

1. Copy `.env.example` to `.env` if you need to change local ports or database
   credentials.
2. Start the foundation services:

   ```sh
   docker compose up --build
   ```

3. Verify the API:

   ```sh
   curl http://localhost:8000/api/v1/healthz
   curl http://localhost:8000/api/v1/readyz
   ```

The frontend is available at `http://localhost:3000`. The database is exposed
on port `5432` by default.

### Live development

While developing in the shared project folder, run Docker with the development
override instead:

```sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

The backend and frontend use the files in the project folder directly, so their
changes refresh automatically in the browser. The worker receives the latest
source on its next start, but does not restart itself after an edit. Use the
normal `docker compose up --build` command for a portable, self-contained
installation on a new machine.

On a new machine, the browser opens at `http://localhost:3000` as soon as the
frontend starts. It shows database setup progress while the official CCP SDE
and the newest 365 available complete UTC days of EVE Ref combat are imported and
historical residency and eviction records are built. Search appears
automatically once the historical foundation completes. The first build can
take hours. The progress count covers downloaded archive days; processing the
residency history continues after all days are downloaded.
Later scoring changes build a new history in the background. The search page
stays open and shows checkpoint progress while it serves the last completed
results. It switches to the new history only after the rebuild passes its
source checks. Corporation names are resolved by a separate `names` service;
unresolved names appear as pending instead of numeric IDs.

Follow `docker compose logs -f bootstrap foundation` for setup details. The
foundation reads EVE Ref's public yearly archive indexes and selects the newest
365 archive entries through the last complete UTC day. Missing dates are left
uncovered; if a listed file itself returns 404, it selects the next older entry.
It never treats a missing day as evidence of inactivity. The search screen
remains unavailable until historical reconstruction completes. Source outages
and other failures are shown as needing attention, and the foundation service
retries automatically. Re-running `docker compose up --build` resumes the same
database volume and fixed end date without downloading completed archives again.

If EVE Ref temporarily rate-limits archive downloads, the importer waits and
retries the current day before continuing. By default it allows 20 retries
(about 15 minutes with fallback waits); set `EVE_REF_RATE_LIMIT_RETRY_LIMIT`
in `.env` to extend or reduce that window.
The R2Z2 live feed sends a descriptive user agent, requests gzip compression,
and paces numbered-feed requests at 10 per second by default (below the
source's 15-per-second ceiling). Set `R2Z2_REQUESTS_PER_SECOND` only to lower
that ceiling; rate-limit recovery remains configurable through
`R2Z2_RATE_LIMIT_RETRY_LIMIT`.
Permanent-static data is an optional Anoik
enrichment: if it is unavailable, the application still starts and reports
that static information is unavailable. A Docker database volume is not a
backup; restore existing combat history separately with PostgreSQL backups.

## Project layout

- `backend/` — FastAPI public API and future database migrations.
- `worker/` — isolated background-job process; no public routes.
- `frontend/` — React/TypeScript interface.
- `reports/` — operational reports and probe results.

## Checks

```sh
cd backend && pip install -r requirements-dev.txt && pytest
```

The current implementation includes J-space metadata, partitioned combat
storage, historical/live ingestion, asynchronous bulk identity resolution,
bounded-storage maintenance, and user-facing intelligence reports.

## Wormhole metadata

The bootstrap service applies Alembic migrations during first-run setup. To atomically import a
downloaded CCP SDE JSONL archive plus Anoik's versioned bulk static-reference
JSON, run this from `backend/` with a database URL appropriate for the process
(use `localhost` when running on the host):

```sh
DATABASE_URL=postgresql://liminal:liminal@localhost:5432/liminal \
python -m app.cli.import_wormhole_systems \
  --sde-zip /path/to/eve-online-static-data-<build>-jsonl.zip \
  --source-version <build> \
  --source-url https://developers.eveonline.com/static-data/tranquility/eve-online-static-data-<build>-jsonl.zip \
  --anoik-json /path/to/anoik-static.json \
  --anoik-version 11 \
  --anoik-url 'https://anoik.is/static/static.json?version=11'
```

The importer streams system, star, planet, moon, asteroid-belt, NPC-station,
effect, and type records directly from the ZIP archive and accepts only the 33 J-space regions. It
validates the complete supplemental snapshot before replacing reference rows,
records hashes and retrieval provenance, and never treats a static type as a
live destination system. It does not ingest combat or Anoik/zKill activity.

## Ingestion and storage maintenance

The worker checks the R2Z2 live feed every six seconds when no earlier poll is
still waiting, runs EVE Ref catch-up at 02:00 UTC, and runs retention
maintenance at 03:00 UTC. A rate-limited R2Z2 poll never delays name resolution
or scoring work. Maintenance creates current and future
monthly partitions and prunes raw JSON after 14 days. During algorithm tuning,
`HISTORY_TUNING_MODE=true` keeps normalized combat facts for the newest 365
completed available archive days. Daily aggregates and archive coverage also
follow that rolling window. After tuning, setting the flag to `false` returns
detailed combat to 90-day retention. Historical residency and eviction results
are intended to expire as they leave the one-year picture.
Daily archive reconciliation clips continuing resident histories to the oldest
of the newest 365 available archives and removes ended conclusions outside
that window. Reports also filter older structure losses and eviction events.
Source fact partitions remain available during tuning; their monthly boundary
can leave extra source rows within an otherwise retained month.

For a failed history update, check `docker compose logs history` and
`/api/v1/setup-status`. Search keeps using the last completed history. See
the [historical residency operations guide](docs/operations/historical-residency.md)
for resume, rollback, and evidence limitations.

Run maintenance manually inside the worker container with:

```sh
docker compose run --rm worker python -m app.cli.run_maintenance
```

Retention windows are configured through the variables in `.env.example`.
Current operational snapshots are stored in `operational_metrics`; ingestion
totals and deduplication/rejection counters are stored in
`ingestion_source_stats`. Snapshots cover ingestion lag, archive coverage gaps,
partition sizes, and the current ESI error-budget circuit state without keeping
an unbounded metrics time series.

## Type classification and daily activity

Import type/group classifications from the same immutable CCP SDE archive used
for system metadata:

```sh
docker compose run --rm \
  -v /absolute/path/to/sde.zip:/tmp/sde.zip:ro \
  worker python -m app.cli.import_sde_types \
  --sde-zip /tmp/sde.zip \
  --source-version <build>
```

The importer classifies home-utility ships, pods, ratting ships, and public
structure-loss tiers from SDE type/group metadata and backfills retained
participants. The worker recomputes the previous UTC day's aggregates after
the 02:00 archive catch-up. A day can also be recomputed safely by hand:

```sh
docker compose run --rm worker python -m app.cli.aggregate_activity \
  --day 2026-11-12
```

Daily recomputation replaces that day's corporation and character rows,
preserves exact sorted pilot-ID sets, excludes NPC corporations from
corporation aggregates, and retains direct observations for their characters.

## Residency verification CLI

The read-only verifier scores a selected public J-system from daily aggregate
facts and prints candidate evidence, coverage limitations, and the scoring
configuration. It does not call ESI or write scores/history:

```sh
docker compose run --rm backend python -m app.cli.verify_residency \
  --system J123456 --as-of 2026-11-13 --limit 10
```

Use `--corporation-id <id>` to inspect a specific public candidate and repeat
`--system` for several systems. The CLI respects the Thera and
shattered-system eligibility metadata and reports observed public combat as
evidence, never proof of presence or absence.

## System Intelligence API

The public, read-only System Intelligence report uses materialized score
snapshots. The worker refreshes the current score configuration every 15
minutes; a manual refresh is also available:

```sh
docker compose run --rm backend python -m app.cli.refresh_residency_scores
curl http://localhost:8000/api/v1/systems/J123456
```

The endpoint accepts a six-digit J-name or `Thera`. It returns metadata,
permanent static destination classes, residents, low-confidence candidates,
visitors, history when available, coverage, score version, and limitations.
It never queries Follow data, calls ESI, or computes scores on request.

## Structure-loss correlation

Daily aggregation retains public, tiered structure-loss facts. After each
residency-score refresh, the worker records an explainable correlation for each
loss: direct resident owner, same-alliance holding corp, high-residency
co-defender match, unmatched, or not assessable. Low-POCO/POS losses and losses
in non-anchorable systems (including Thera) are retained as observations but
cannot start an eviction assessment. Refresh this derived public data manually:

```sh
docker compose run --rm backend python -m app.cli.refresh_structure_loss_correlations
```

These records can inform the eviction state machine; they do not assert or
display an eviction on their own.
