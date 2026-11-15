# Tuning Evidence Replay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Maintain a rolling 365-archive residency and eviction picture, with replayable source evidence and automatic recalculation during rule tuning.

**Architecture:** Keep the newest 365 completed archive days of normalized combat and participant evidence during tuning, while pruning raw JSON after 14 days. Derive versioned history and eviction projections, promote a single active pointer after verification, and prune source and conclusions outside the one-year logical window. After tuning, retain only the recent 90-day combat detail needed by live scoring, while one-year daily aggregates and derived history continue to roll forward.

**Tech Stack:** Python 3.12, PostgreSQL 16, Alembic, FastAPI, React/TypeScript, Docker Compose, pytest.

**Spec:** `docs/superpowers/specs/2026-11-15-permanent-replay-evidence-design.md`

## Global Constraints

- Only public J-space combat facts enter replay; no private Follow data or per-entity ESI during ingestion.
- `raw_json` remains short lived (14 days). During tuning retain normalized event and participant facts through the oldest of the newest 365 completed archives; afterward keep detailed combat for 90 days. Daily aggregates, archive coverage, and derived history roll over the newest 365 completed archives (which may span more than 365 calendar days when EVE Ref has gaps).
- Only completed EVE Ref archive days support covered inactivity. R2Z2 adds positive evidence, never a quiet day.
- Keep the last verified view available during later rebuilds, and change the active view in one transaction.
- Document the temporary tuning-mode exception in `EVE_INTEL_SPEC.md` and `AGENTS.md`; do not remove the normal bounded-storage invariant.
- Run against isolated PostgreSQL and staging; leave `main` and its Docker project untouched.

## Review Focus

1. A completed archive with no local killmail still counts as covered; an unavailable date does not (Task 2 test).
2. A late R2Z2 event on an already imported day is replayed before promotion (Task 4 test).
3. A loss during resident A's tenure is not assigned to later resident B (Task 3 test).
4. Interrupted rebuild resumes without changing the active view or duplicating derived rows (Task 4 test).
5. Tuning-mode retention preserves replay facts through the oldest selected archive; final-mode retention keeps 90-day combat and one-year daily/history (Tasks 1 and 5 tests).

---

### Task 1: Tuning-mode source retention and authoritative spec

**Files:** `backend/app/maintenance/retention.py`, `backend/app/core/config.py`, `backend/app/cli/run_maintenance.py`, `backend/tests/test_retention.py`, `backend/tests/test_retention_database.py`, `backend/migrations/versions/0014_tuning_source_revisions.py`, `docker-compose.yml`, `EVE_INTEL_SPEC.md`, `AGENTS.md`, `docs/operations/historical-residency.md`.

**Interfaces:** Existing `run_retention(connection, config=RetentionConfig())`; new `RetentionConfig(tuning_mode: bool=True, archive_window_days: int=365)` switch; `source_fact_revisions(day, kind, changed_at)` ledger populated by ingestion and classification paths in Task 2.

- [ ] Write a PostgreSQL retention test with 366 completed archive dates and an isolated missing day. Assert tuning mode preserves the newest 365 available dates (including the older replacement), prunes anything older, and strips 14-day raw JSON. Assert final mode keeps 90-day combat detail but one-year daily/coverage facts after a verified active history exists.
- [ ] Run the tuning-mode test and confirm it fails because combat partitions and archive rows are dropped.
- [ ] Add migration for source revision ledger and indexes; add rolling-window retention and verified-history guard, with tuning/final combat detail limits. Amend authoritative spec and operator docs with measured disk use and the eventual tuning exit.
- [ ] Run the focused and complete backend suites; commit.

### Task 2: Replay input and coverage correctness

**Files:** `backend/app/importers/everef.py`, `backend/app/importers/r2z2.py`, `backend/app/activity/aggregates.py`, `backend/app/residency/materialize.py`, `backend/app/history/materialize.py`, `backend/app/evictions/materialize_events.py`, `backend/tests/test_replay_inputs.py`.

**Interfaces:** Produce `record_source_change(connection, day: date, kind: str) -> None`; consume `archive_import_runs(status='completed')` as global full-day coverage; retain source revision watermark for imports, gap fills, late events, and reference reclassification.

- [ ] Write tests for completed empty archive coverage, missing-day noncoverage, late event revision, and deterministic daily aggregate rebuild from retained normalized records.
- [ ] Run them red; add source-change writes and replace per-system archive coverage assumptions in historical scoring/eviction with completed-day ledger joins.
- [ ] Run focused/full backend tests; commit.

### Task 3: Date-correct versioned residency and eviction projections

**Files:** `backend/migrations/versions/0015_versioned_replay_projection.py`, `backend/app/evictions/materialize.py`, `backend/app/evictions/materialize_events.py`, `backend/app/history/materialize.py`, `backend/app/residency/materialize.py`, `backend/app/api/routes/residency_history.py`, `backend/app/api/routes/systems.py`, `backend/tests/test_historical_eviction_projection.py`.

**Interfaces:** `ruleset_id` namespaces observations, history intervals, score snapshots, structure correlations, eviction groups, and assessments. `active_history_ruleset` contains the single public pointer. Historical correlation reads a score/observation at or before each `occurred_at`, limited to source evidence available then.

- [ ] Write a real-Postgres resident-replacement test: A lives in a hole, loses a Tier 1/2 structure, then B arrives; A's loss is never attributed to B. Include Tier 3 and uncovered absence cases.
- [ ] Run red; add additive versioned projection storage and date-bounded historical correlation/assessment. Route public historical and eviction queries through the active pointer, with pre-migration compatibility for the already completed foundation.
- [ ] Run focused/full backend tests and API checks; commit.

### Task 4: Automatic candidate rebuild, catch-up, and promotion

**Files:** `backend/app/history/ruleset.py`, `backend/app/history/replay.py`, `backend/app/cli/rebuild_history_ruleset.py`, `backend/app/history/bootstrap.py`, `worker/app/main.py`, `backend/app/setup/status.py`, `backend/tests/test_history_replay.py`, `backend/tests/test_history_bootstrap.py`.

**Interfaces:** `current_ruleset_id() -> str` hashes canonical parameter values and explicit algorithm versions; `rebuild_candidate(connection, *, ruleset_id: str, resume: bool=True) -> ReplayResult`; `promote_candidate(connection, ruleset_id: str) -> None` validates no dirty source revisions through the handoff lock then atomically changes active pointer.

- [ ] Write tests for threshold fingerprint changes, unchanged-rule no-op, interrupted/resumed replay, late R2Z2 event catch-up, filled archive gap, and failed candidate preserving the active view.
- [ ] Run red; implement candidate scheduler, resumable ordered replay, dirty-day invalidation and catch-up, verification, transactional promotion, rollback command, and operator progress fields.
- [ ] Run focused/full backend tests and a disposable database replay; commit.

### Task 5: Rolling historical picture and daily advancement

**Files:** `backend/app/maintenance/retention.py`, `backend/app/history/materialize.py`, `backend/app/cli/run_live_ingestion.py`, `backend/app/api/routes/residency_history.py`, `backend/app/api/routes/systems.py`, `backend/tests/test_rolling_history_database.py`.

**Interfaces:** `archive_window_start(connection, count: int=365) -> date` provides the oldest completed available date. `prune_history_window(connection, cutoff: date, ruleset_id: str) -> None` removes out-of-window observations and ended episodes, clips spanning episodes, and expires old structure/eviction results only after the daily refresh has incorporated the new archive.

- [ ] Write database tests for 365th available archive cutoff across a gap, a newly completed day advancing the cutoff, an ended eviction aging out, an ongoing resident clipped to “at least a year,” and API queries excluding older conclusions.
- [ ] Run red; implement rolling derived pruning and call it after daily EVE Ref reconciliation, with retention aligned to the same cutoff.
- [ ] Run focused/full backend tests; commit.

### Task 6: UI and release verification

**Files:** `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/types.ts` (if present), `frontend/src/*.test.*` (existing style), `README.md`, `docs/operations/historical-residency.md`.

**Interfaces:** Setup status adds active and candidate ruleset, phase, checkpoint progress, and error fields; first installation remains gated, later rebuild keeps search visible with an “Updating history” notice.

- [ ] Add a UI test that starts with an active ruleset and a running candidate, confirms search remains available, and shows update status; add a first-install gated case.
- [ ] Run red; implement the status banner, build/recovery messages, and docs for tuning/rebuild/rollback/disk monitoring.
- [ ] Run frontend build and complete backend suite. In isolated staging verify import coverage, representative historical results, the rolling cutoff, late-data catch-up, active-pointer switch, worker continuation, and browser behavior; commit.

## Release gate

- [ ] Confirm `main` is an ancestor and feature branch is clean; review diff and migration safety.
- [ ] Record observed 365-archive completion and source gaps; never infer quiet activity from a missing day.
- [ ] Report exact test/build results and any unresolved accuracy limitations.
