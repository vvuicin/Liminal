# Liminal — project specification

This is the single project document for understanding, operating, and extending Liminal. It describes the code in this repository as of the historical residency foundation merge (2026-11-15). When code and this document disagree, inspect the code and tests, then update this document with the verified behavior. AGENTS.md directs agents here.

## 1. Purpose and boundaries

Liminal turns **public EVE Online wormhole combat** into explainable, uncertain intelligence about likely residents, historical residency, and structure-loss-related evictions. The public database is a rolling picture of the newest **365 completed, available EVE Ref archive days**, which may span more than 365 calendar days when an archive date is missing. Individual residency scores use a 90-day activity window at each observation date. The system does not claim to know every resident or every departure: public killmails are incomplete, and a quiet day is meaningful for departure assessment only when EVE Ref coverage exists for that day.

Hard boundaries:

- Accept only combat in the 33 J-space regions (11000001–11000033). The killmails table has a foreign key to the SDE-derived wormhole_systems table. Never analyze k-space, Pochven, or Abyssal combat.
- Thera (system ID 31000005) has NPC stations and may have activity-based residents even though player structures cannot be anchored there. Shattered systems without that exception must not acquire permanent residents from combat alone.
- Exclude NPC corporations (ID below 2,000,000) from corporation activity and residency. Their characters can still have direct character evidence.
- Keep observations, daily features, scores, and conclusions separate. Expose provenance, coverage, confidence, and limitations. A structure killmail is a fact, not proof of eviction or occupancy.
- Never use private ESI structure inventories or discover hidden structures. Never feed authorized Follow locations into public scores or reports. The private_follow schema is reserved for future private features and is not queried by public routes.
- Use bulk ESI name lookup after ingestion; never make individual ESI lookups on the killmail ingestion path. Do not use RedisQ, CREST, XML, or removed ESI search endpoints.

## 2. What is implemented

The running application provides:

- First-run setup with an immediately available progress page. Search remains hidden until CCP reference setup, 365 archive imports, and historical materialization finish.
- A System Search page for a six-digit J-system or Thera. It shows system metadata, likely and potential current corporation residents, recorded former residents, possible past residents from home-capable structure losses, recent opposing interactions from the previous 24 hours, public structure losses, eviction assessments, coverage, and limitations.
- Read-only API history by corporation ID and character ID, with separate corporation/system and character/system evidence. The web UI does **not** yet offer corporation or character search pages.
- Resumable EVE Ref foundation import, sequential zKillboard R2Z2 live polling, daily EVE Ref catch-up, automatic maintenance, batch name resolution, and candidate history replay after rule changes.
- A versioned public historical projection with an active pointer. Later rebuilds leave the last completed view searchable and show update progress. One previous projection is kept for rollback.

The full Character Search experience, mobility/operating-profile UI, EVE SSO, and live private Follow mode described in earlier planning are **not implemented**. Database tables for some of those features exist, but table existence is not a working feature. Do not describe them as available to users.

## 3. Repository and runtime architecture

| Location | Responsibility |
| --- | --- |
| backend/app/main.py and backend/app/api/routes/ | FastAPI application and public read-only routes. |
| backend/app/bootstrap/ and backend/app/importers/ | CCP/Anoik reference bootstrap, EVE Ref and R2Z2 ingestion, SDE type classification. |
| backend/app/activity/, residency/, evictions/, history/ | Daily evidence, deterministic scoring, structure correlation, historical episodes, replay, pruning. |
| backend/app/identity/ and esi/ | Asynchronous bulk name resolution and ESI error-budget handling. |
| backend/app/maintenance/ and observability/ | Monthly partitions, retention, ingestion counters, operational snapshots. |
| backend/app/cli/ | Operator commands used by Docker services and manual verification. |
| backend/migrations/versions/ | Alembic PostgreSQL migrations; 0019 is the current migration head at this baseline. |
| worker/app/live.py and worker/app/main.py | Independent six-second R2Z2 polling and the UTC scheduler for catch-up, maintenance, and current-score refresh. |
| frontend/src/App.tsx, styles.css, vite.config.ts | React/TypeScript System Search and setup UI; Vite proxies /api to the backend. |
| docker-compose.yml, docker-compose.dev.yml | Portable service graph and optional live-code development override. |
| backend/tests/, frontend/tests/, worker/tests/ | Unit, integration, and UI checks; database tests require real PostgreSQL. |
| scripts/probe_sources.py and tests/fixtures/source_contracts/ | Read-only source probes and sanitized response-shape fixtures, never production combat evidence. |

Docker Compose services are db (PostgreSQL 16), backend (FastAPI on 8000), frontend (Vite on 3000), bootstrap (one-shot migration and reference setup), foundation (one-shot 365-day build), names (continuous ESI resolution), live (continuous R2Z2 polling), history (ruleset watcher), and worker (daily scheduler). The browser and API start while setup is in progress. bootstrap must complete before foundation, names, and live. The live service ingests R2Z2 events during the historical build independently of long-running daily jobs. The history watcher and daily worker start after foundation completes successfully. Docker uses a persistent named PostgreSQL volume. A volume is not a backup.

For a portable installation, from the project root:

~~~sh
docker compose up --build
~~~

Open http://localhost:3000 immediately; the page changes from setup progress to System Search when the foundation is complete. To run against files in the local checkout during development:

~~~sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
~~~

The dev override bind-mounts backend and frontend code and enables backend reload. The worker receives changed code on restart. The default ports and credentials are in .env.example; copy it to .env to override them. Within Docker, DATABASE_URL points at db:5432. A host-side command normally uses localhost:5432 instead. Do not commit credentials or assume the example password is suitable beyond local development.

## 4. Sources, normalization, and first build

1. bootstrap applies Alembic migrations, obtains the current CCP SDE build, imports J-space systems, celestials, effects, structure and ship classifications, and records source hashes and retrieval metadata. CCP SDE is authoritative for system identity and physical reference data. Anoik is optional supplemental, versioned information for permanent static connection types; a static describes a connection type and destination class, never the currently spawned system. A missing Anoik response does not block startup.
2. foundation fixes the last complete UTC day as its end date and reads EVE Ref yearly index.json files. It selects the newest 365 listed archive entries, probes unlisted dates in the candidate span because an index may lag, and replaces a listed 404 archive with the next older available entry. A missing date remains uncovered; it does not imply inactivity.
3. Each .tar.bz2 archive is streamed through Python tarfile rather than unpacked to disk. Non-J-space killmails are discarded before database insertion. Accepted killmails and victim/attacker participants share the same normalizer as R2Z2. Entity IDs are inserted as pending name rows; no ESI name call is made during ingestion.
4. Each completed day is marked in archive_import_runs and data_coverage_daily and has its daily aggregates recomputed. The foundation then reconstructs historical observations and conclusions at approximately weekly checkpoints (every seventh calendar day plus the last day), including date-specific corporation and character scoring, structure-loss correlation, and eviction assessment.
5. historical_residency_runs records running, failed, or completed state. Completion is written only after all selected days and materialization succeed; the completed row is the durable first-run readiness marker. The build uses a PostgreSQL advisory lock. The CLI automatically resumes an existing incomplete run using its saved date range and skips completed archive days. Docker retries the one-shot foundation service after failures; inspect the failure before assuming a source is recoverable.

The initial foundation is a long-running operation. The live service keeps ingesting new R2Z2 events during this build, even though search is still gated. Its archive count is a count of *available completed archives*, not an unbroken calendar interval. The progress API counts imported days; historical processing may continue after the count reaches 365.

## 5. Continuous ingestion and scheduling

The live and daily-worker UTC schedules are defined in worker/app/live.py and worker/app/main.py:

| Work | Frequency / trigger | Behavior |
| --- | --- | --- |
| R2Z2 live service | Every 6 seconds if the previous poll is idle, including during first-run setup and long daily jobs | Read sequence.json, then numbered events in order; persist ingestion_cursors. Requests are paced at 10 per second by default, capped at the source's 15-per-second ceiling. A missing next numbered event stops that poll without moving past it. |
| Names and metrics | Once per minute in worker; separate names service also loops | Resolve pending IDs in ESI bulk batches; refresh bounded operational snapshots. The names service sleeps about 5 seconds after productive batches, otherwise about 30 seconds. |
| EVE Ref catch-up | Once daily at 02:00 UTC after foundation completion | Find every uncompleted archive day in the preceding 90 calendar days, import available archives, and retry missing days on later runs. A 404 leaves that day uncovered and does not stop later days; other errors fail the run. Then refresh scores, correlations, evictions, and historical state. |
| Retention | Once daily at or after 03:00 UTC after foundation completion | Prune raw payloads, coverage and archive tracking outside the rolling window; create future monthly partitions and drop expired partitions. A replay lock defers maintenance; worker retries after 10 minutes. |
| Current score snapshot | Every 15 minutes after foundation completion | Refresh residency scores, holding-corp structure-loss correlations, eviction events, then residency scores again so confirmed eviction changes are reflected promptly. |
| History rule watcher | Every 60 seconds after foundation | Compare current scoring/eviction fingerprint with active ruleset; replay a candidate on change. |

R2Z2 and EVE Ref overlap intentionally. The killmails primary key is (killmail_id, occurred_at), and ingestion uses ON CONFLICT DO NOTHING; participants also have a conflict-safe key. A duplicate source event does not become a second killmail. Counters in ingestion_source_stats distinguish seen, accepted, rejected, and deduplicated events. New source facts record per-day revisions for history replay. R2Z2 supplies timely *positive* evidence; only a completed EVE Ref archive supplies a covered day for absence-based conclusions. The application polls promptly after source publication, but cannot control when zKillboard publishes a killmail. Rate limits honor Retry-After where available and use bounded retry/backoff settings.

## 6. Evidence, scoring, and history

Daily materialization produces corp_system_daily and character_system_daily from public combat. Corporation rows preserve exact active_pilot_ids, useful losses, pods, ratting losses, encounters, and structure losses; NPC corporations are excluded. Character observations retain their event-time corporation association but are evaluated separately from the corporation/system history.

Corporation scoring is a pure deterministic function in backend/app/residency/scoring.py. Its checked-in values live in backend/app/residency/default_config.json; the baseline version is corp-residency-v11. The current score uses a rolling 90-day window, activity presence (up to 50 points), unique pilots (up to 30), and local losses (up to 20). It also checks multiweek persistence, recency, inactive gaps, eligibility, resident-conflict evidence, and eviction status. Coverage changes confidence rather than the numeric score. Single-day offensive activity cannot prove residency. A corporation may be resident in more than one system; the system concentration and conflict logic prevent roaming fights from being treated as a home by default. The names resident_candidate, potential_resident, and visitor are evidence classifications, not certain physical occupancy.

Character history in backend/app/history/character_scoring.py uses direct character/system activity separately from corporation evidence. A character's corporation can support a candidate but does not force that character to share every corporate home. Corporation switches and NPC-corporation membership are handled through observed event-time evidence. The history tables and ID-based API are implemented; the complete character-search product is still future work.

A historical residency record is an **episode**: a time interval for one corporation or character in one system, with first/last observed dates, confidence, status, and departure evidence. The status may be current_resident, likely_moved_out, likely_evicted, or historical_last_observed. The transition rules in backend/app/history/transitions.py require 21 *covered inactive* days after established residency before labeling a likely departure. Uncovered days pause that count; extended missing coverage yields an uncertain last-observed ending. An episode continuing across the rolling cutoff is clipped and marked window_limited, meaning “observed since at least” that date rather than asserting a true move-in date.

Structure-loss classification comes from CCP SDE types:

- Tier 1 / high_residency: all player Upwell Citadels, Engineering Complexes, and Refineries, including Athanor and Tatara.
- Tier 2 / medium_utility: POS Control Towers. These can be a home and can contribute to an eviction conclusion.
- Tier 3 / low_poco_pos: POCOs and secondary POS modules. They are not shown in the System Search structure-loss list and cannot start an eviction assessment alone.

Loss correlation can attribute an owner-held structure to a resident corporation through direct ownership, same alliance, co-defender battle participation, or established local residency. A Tier 1 or Tier 2 owner with no confirmed residency may appear as a **possible past resident**, with no inferred occupancy dates or eviction. A likely eviction requires established pre-loss residency, a qualifying correlated home-capable loss, adequate EVE Ref coverage, and sustained post-loss inactivity. The eviction assessment in backend/app/evictions/assessment.py has a 7-day immediate hold and a 21-day zero-activity threshold, with possible, maintained, pending, and uncertain outcomes. “Likely moved out” is used when covered inactivity supports departure but qualifying eviction evidence does not. All such labels remain public-evidence inferences.

## 7. Ruleset replay and the rolling data lifecycle

The public history is versioned by a ruleset ID derived in backend/app/history/ruleset.py from corporation, character, and eviction configuration plus ALGORITHM_VERSION. If calculation code changes without a configuration change, increment ALGORITHM_VERSION. The history service builds new score snapshots, observations, episodes, correlations, and eviction events under a candidate ID while requests continue to read active_history_ruleset. Checkpoints are committed so an interrupted candidate can resume. Source revisions from late R2Z2 events, filled EVE Ref gaps, and type reclassification cause a stale candidate to restart. Promotion validates the selected archive days and source revision, then switches the public pointer in one transaction. Failure keeps the previous public projection. Only the active and immediately previous completed projections are retained, plus a current candidate.

Daily reconciliation advances the visible window to the newest 365 completed available archives, clips continuing intervals, and removes ended residency and eviction conclusions older than the cutoff. Public reports also filter older structure losses. The rolling window is **logical** at an exact day; monthly partition cleanup can leave extra old source rows in the partially retained oldest month. Do not promise exact-day physical deletion. After a year of successful daily updates, the initial year's facts and conclusions leave the public rolling picture as their dates expire.

During algorithm tuning, HISTORY_TUNING_MODE=true (the default) keeps normalized J-space killmail and participant facts for replay through the rolling archive cutoff. Raw JSON is still removed after 14 days. Daily aggregates and archive coverage follow the 365-archive window. This extra source retention is **temporary by product decision**: when scoring and eviction rules are considered reliable, an operator may set HISTORY_TUNING_MODE=false after checking a completed history. Detailed combat then returns to approximately 90-day partition retention while one-year aggregates and derived history remain. A later rules change without retained detailed facts would require reimporting archives before a full replay. Never disable tuning mode or discard its source facts merely because time has passed.

The active and one previous history projection can be inspected and rolled back. Rollback accepts only the immediately previous ruleset and pauses automatic promotion. Resume automation after diagnosis. PostgreSQL backups are required before large rebuilds or destructive maintenance; the Compose volume is persistent storage, not a backup.

## 8. PostgreSQL data model

Alembic owns schema changes. Use additive migrations and test against PostgreSQL, not SQLite.

| Domain | Main tables and relationships |
| --- | --- |
| Reference | wormhole_systems, wormhole_celestials, wormhole_types, wormhole_system_statics, wormhole_effects, eve_type_classifications, reference_imports. CCP SDE is authoritative; Anoik adds optional static metadata. |
| Identities | characters, corporations, alliances, character_corporation_memberships. IDs may exist before names resolve. |
| Event facts | Monthly-partitioned killmails and killmail_participants; J-space foreign key on killmails.solar_system_id; raw_json is short-lived. |
| Daily facts | Monthly-partitioned corp_system_daily and character_system_daily; data_coverage_daily and archive_import_runs record archive-covered days separately from R2Z2 counts. |
| Current intelligence | corp_residency_scores, character_home_scores, structure_loss_correlations. Public queries select the active ruleset. |
| History and eviction | residency_observations, residency_history, structure_loss_events, eviction_events, eviction_event_structure_losses, eviction_assessments, historical_residency_runs, historical_replay_runs, active_history_ruleset, source_fact_revisions. |
| Operations | ingestion_cursors, ingestion_source_stats, maintenance_runs, operational_metrics, initial_intelligence_bootstrap. |
| Private future area | private_follow schema tables for users, authorized characters, OAuth tokens, sessions, and location events. These are not wired into public functionality. |

Do not add foreign keys from long-lived structure or history tables to partitioned killmails: dropping expired monthly partitions must remain possible. Raw event facts and derived conclusions have different lifecycles. Exact table definitions and constraints are in backend/migrations/versions/.

## 9. Public API and browser behavior

All active routes have the /api/v1 prefix:

| Route | Meaning |
| --- | --- |
| GET /api/v1/healthz | HTTP process liveness. |
| GET /api/v1/readyz | Database connectivity; returns 503 when unavailable. It does not mean the 365-day foundation is complete. |
| GET /api/v1/setup-status | First-run phase, imported/required days, active/candidate rulesets, replay checkpoints and errors. |
| GET /api/v1/systems/{J123456 or Thera} | System metadata, current/potential residents, historical and possible past residents, opposing interactions from the 24 hours ending at request time, the interaction snapshot timestamp, covered days, public structure losses and eviction assessments. |
| GET /api/v1/systems/{J123456 or Thera}/recent-interactions | Lightweight, no-cache rolling 24-hour kill feed for an open system page; returns grouped opposing interactions and a snapshot timestamp. |
| GET /api/v1/corporations/{id}/residency-history | Active-ruleset corporation/system episodes by ID; NPC corporations are rejected. |
| GET /api/v1/characters/{id}/residency-history | Active-ruleset direct character/system episodes by ID. |

The frontend checks setup status every 5 seconds. On first install it displays progress and hides search until phase=ready. During later candidate replay it leaves the last completed search results visible and displays an updating notice. An open system page polls only the lightweight Recent Interactions endpoint every 10 seconds and immediately after a hidden tab becomes visible. It shows newest individual public kills first, deduplicates a killmail involving multiple opposing corporations, keeps the previous grouped view available, and displays the last successful update time. The 24-hour cutoff moves with each response. Other report data refreshes every 15 seconds while names are pending; the rest of the residency report continues to use its own scoring windows. Unresolved corporations are labeled “Corporation name pending”; a numeric ID must not replace the display name. The interface separates observed losses from inferred eviction conclusions, hides Tier 3 structure clutter, and links public killmails to zKillboard. It is a responsive dark HUD using CSS variables in frontend/src/styles.css (orange accent, muted blue, high-contrast focus, reduced-motion support). Update that file and its tests when changing visual behavior.

## 10. Operations and troubleshooting

Use the project root for these commands. Check the browser, API, and service state before changing data:

~~~sh
docker compose ps -a
docker compose logs --tail=100 bootstrap foundation names live history worker
curl http://localhost:8000/api/v1/healthz
curl http://localhost:8000/api/v1/readyz
curl http://localhost:8000/api/v1/setup-status
~~~

- If first-run progress stops, inspect foundation logs and historical_residency_runs.status/failure_summary. A missing indexed archive can be replaced with an older one; a source outage or processing error is different. Re-running Compose preserves the database volume and saved range. The foundation CLI accepts --resume and --as-of for deliberate recovery; do not edit the completed marker manually.
- If search is still gated at 365/365, the materialization checkpoints may still be running. The archive count alone is not readiness. Confirm the completed run marker and phase=ready.
- If a name is pending, inspect names logs and corporations.resolution_status. ESI bulk requests are limited to 1,000 IDs and split on 400/404 to isolate invalid IDs. The shared ESI client observes the error budget and pauses when remaining capacity falls below 20.
- If history updating stalls, inspect history logs, historical_replay_runs.failure_summary, source_fact_revisions, and /api/v1/setup-status. The last completed public view remains available. A candidate can be invalidated by source changes; do not force the active pointer to a partial candidate.
- If a report's residency or eviction conclusion looks wrong, inspect coverage and the raw public loss separately; use the read-only verification CLIs below. Avoid per-system or per-corporation exceptions in scoring. Change general rules, check real counterexamples (farm holes, roaming hunters, Thera, shattered systems, holding corps), and replay the year.
- If maintenance is deferred during replay, the worker retries ten minutes later. Check partition and disk growth; the imported staging year occupied roughly 1.1 GB of combat and participant partition data before raw-payload pruning. Actual usage varies.

Useful operator commands (run from a backend container with access to the intended database):

~~~sh
docker compose exec backend python -m app.cli.verify_residency --system J123456 --limit 10
docker compose exec backend python -m app.cli.verify_history --system J123456 --show-observations
docker compose exec backend python -m app.cli.verify_history --corporation-id 123456789
docker compose exec backend python -m app.cli.verify_history --character-id 123456789
docker compose exec backend python -m app.cli.rebuild_history_ruleset
docker compose exec backend python -m app.cli.rebuild_history_ruleset --rollback RULESET_ID
docker compose exec backend python -m app.cli.rebuild_history_ruleset --resume-automation
~~~

For a manual current-score, correlation, or eviction refresh, see backend/app/cli/refresh_residency_scores.py, refresh_structure_loss_correlations.py, and refresh_eviction_events.py. For a manual daily aggregate or maintenance run, see aggregate_activity.py and run_maintenance.py. For a complete foundation re-run, take a database backup first, then use rebuild_historical_residency.py with the intended DATABASE_URL. Never run destructive maintenance against an unspecified database.

## 11. Development and verification rules

1. Read this specification, the relevant code, migrations, and tests before changing behavior. Treat old unimplemented ideas as future work, not existing contracts. Update SPEC.md when the architecture, data lifecycle, user-visible behavior, operations, or accepted constraints change.
2. Preserve J-space-only ingestion, Thera/shattered eligibility, NPC corporation filtering, Follow privacy isolation, source provenance, coverage-aware uncertainty, and the distinction between public structure losses and eviction inference.
3. Probe live source contracts before changing CCP SDE, EVE Ref, R2Z2, or ESI integrations. scripts/probe_sources.py performs read-only requests; sanitized JSON in tests/fixtures/source_contracts/ documents response shapes and headers only.
4. Keep scoring and eviction math pure and deterministic where possible. Version configurations and the history algorithm fingerprint; a rule change must produce a reproducible year replay. Validate against real examples and counterexamples instead of tailoring a result for one named system.
5. Make migrations additive; test deduplication, foreign keys, partition creation/drop, history promotion/rollback, and private/public boundaries on real PostgreSQL. Do not modify synced material under sources/ if that directory is present.
6. Run backend, worker, and frontend checks relevant to the change. Backend database tests require TEST_DATABASE_URL pointing to an isolated migrated PostgreSQL database. The repository's package scripts are:

~~~sh
cd backend && pip install -r requirements-dev.txt && pytest
cd ../frontend && npm install && npm test && npm run build
cd ../worker && python -m pytest -q tests
~~~

The Docker images do not necessarily include test dependencies; use a disposable test database, not the active app database. A passing unit suite alone does not establish scoring accuracy on real wormhole examples. Check the browser's first-run and later-rebuild states when changing setup or replay behavior.

## 12. Known limits and future direction

- Public killmail coverage cannot prove a corporation or character was physically absent. Missing EVE Ref dates remain uncovered, and active farm-hole residents may have sparse combat. All residency, move-out, and eviction labels are probabilistic descriptions of public evidence.
- The first build and future full replays can take hours. Search is unavailable on a fresh install until the first complete year is built; subsequent replay serves the prior verified history.
- The project currently has a System Search UI and ID-based corporation/character history APIs. User-friendly corporation and player search, complete character mobility analysis, private SSO Follow, and deployment hardening remain separate development work.
- The tuning source-fact retention policy is temporary. Its eventual removal requires an explicit product decision and a tested rebuild path using EVE Ref archives.
- The public 365-archive picture is clipped precisely for reports and derived history, but monthly partition boundaries can temporarily retain extra source rows. The source archive itself may omit combat events, and a missing archive day can widen the calendar span of the visible year.
