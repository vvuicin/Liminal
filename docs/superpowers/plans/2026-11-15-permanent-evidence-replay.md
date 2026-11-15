# Permanent Evidence Replay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Retain replayable J-space evidence and automatically rebuild a consistent historical residency and eviction view when rule parameters change.

**Architecture:** Keep normalized killmail and participant partitions plus a permanent archive-day ledger. Derive versioned history and eviction projections into a candidate ruleset, then promote a single active pointer after verification and catch-up. Preserve the previous projection during rebuild and for rollback.

**Tech Stack:** Python 3.12, PostgreSQL 16, Alembic, FastAPI, React/TypeScript, Docker Compose, pytest.

**Spec:** `docs/superpowers/specs/2026-11-15-permanent-replay-evidence-design.md`

## Global Constraints

- Only public J-space combat facts enter replay; no private Follow data or per-entity ESI during ingestion.
- `raw_json` remains short lived (14 days); normalized event and participant facts and completed EVE Ref archive status have no fixed expiry.
- Only completed EVE Ref archive days support covered inactivity. R2Z2 adds positive evidence, never a quiet day.
- Keep the last verified view available during later rebuilds, and change the active view in one transaction.
- Amend `EVE_INTEL_SPEC.md` and `AGENTS.md` where their old bounded combat retention rules conflict with this approved design.
- Run against isolated PostgreSQL and staging; leave `main` and its Docker project untouched.

## Review Focus

1. A completed archive with no local killmail still counts as covered; an unavailable date does not (Task 2 test).
2. A late R2Z2 event on an already imported day is replayed before promotion (Task 4 test).
3. A loss during resident A's tenure is not assigned to later resident B (Task 3 test).
4. Interrupted rebuild resumes without changing the active view or duplicating derived rows (Task 4 test).
5. Retention after 180 days preserves normalized replay facts and archive-day status (Task 1 test).

---

### Task 1: Permanent source facts and authoritative spec

**Files:** `backend/app/maintenance/retention.py`, `backend/app/core/config.py`, `backend/tests/test_retention.py`, `backend/migrations/versions/0014_permanent_replay.py`, `EVE_INTEL_SPEC.md`, `AGENTS.md`, `docs/operations/historical-residency.md`.

**Interfaces:** Existing `run_retention(connection, config=RetentionConfig())`; new `source_fact_revisions(day, kind, changed_at)` ledger populated by ingestion and classification paths in Task 2.

- [ ] Write a PostgreSQL retention test that creates old killmail, participant, daily, and archive rows, runs retention beyond 180 days, and asserts combat and completed-archive rows survive while raw JSON is pruned.
- [ ] Run that test and confirm it fails because combat partitions and archive rows are dropped.
- [ ] Add migration for source revision ledger and indexes; change retention to preserve normalized combat and archive ledger, with daily aggregates rebuildable; amend authoritative spec and operator docs with linear disk growth and capacity check.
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

### Task 5: UI and release verification

**Files:** `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/types.ts` (if present), `frontend/src/*.test.*` (existing style), `README.md`, `docs/operations/historical-residency.md`.

**Interfaces:** Setup status adds active and candidate ruleset, phase, checkpoint progress, and error fields; first installation remains gated, later rebuild keeps search visible with an “Updating history” notice.

- [ ] Add a UI test that starts with an active ruleset and a running candidate, confirms search remains available, and shows update status; add a first-install gated case.
- [ ] Run red; implement the status banner, build/recovery messages, and docs for tuning/rebuild/rollback/disk monitoring.
- [ ] Run frontend build and complete backend suite. In isolated staging verify import coverage, representative historical results, late-data catch-up, active-pointer switch, worker continuation, and browser behavior; commit.

## Release gate

- [ ] Confirm `main` is an ancestor and feature branch is clean; review diff and migration safety.
- [ ] Record observed 365-archive completion and source gaps; never infer quiet activity from a missing day.
- [ ] Report exact test/build results and any unresolved accuracy limitations.
