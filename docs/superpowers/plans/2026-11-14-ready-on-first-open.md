# Ready-on-First-Open Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the initial 90-day public-intelligence import and score snapshot before a new installation exposes the browser app.

**Architecture:** Extend the existing one-shot bootstrap command with a durable completion marker and a required historical phase. Reuse the current EVE Ref importer, daily aggregation, and scoring CLIs, while Compose continues to gate all application services on bootstrap success.

**Tech Stack:** Python 3.12, PostgreSQL/psycopg2, Docker Compose, pytest.

**Spec:** `docs/superpowers/specs/2026-11-14-ready-on-first-open-design.md`

## Global Constraints

- CCP and EVE Ref are required for first-run readiness; Anoik remains optional.
- Preserve J-space-only filtering, existing source provenance, and 90-day retention defaults.
- Do not start backend, worker, or frontend before a successful initial score snapshot.
- Do not repeat completed archive imports or overwrite valid data on ordinary restart.

## Review Focus

- An interrupted catch-up resumes only missing/failed days.
- EVE Ref failure exits non-zero and creates no readiness marker.
- Existing completed installations restart without downloading historical archives.
- Scoring runs only after daily data has been aggregated.
- Logs expose current phase and archive-day progress.

---

### Task 1: Durable intelligence-readiness state

**Files:**
- Create: `backend/migrations/versions/0012_initial_intelligence_bootstrap.py`
- Modify: `backend/app/bootstrap/first_run.py`
- Test: `backend/tests/test_first_run_bootstrap.py`

**Interfaces:**
- Produces: `initial_intelligence_ready(connection, lookback_days) -> bool` and `mark_initial_intelligence_ready(connection, lookback_days) -> None`.

- [ ] Write failing tests for missing, matching, and mismatched readiness records; run them and observe failure.
- [ ] Add the migration and minimal readiness helpers; run focused tests to green.
- [ ] Commit: `feat: track completed initial intelligence bootstrap`.

### Task 2: Required historical import and initial score pipeline

**Files:**
- Modify: `backend/app/bootstrap/first_run.py`
- Modify: `backend/app/cli/run_live_ingestion.py`
- Test: `backend/tests/test_first_run_bootstrap.py`

**Interfaces:**
- Consumes: Task 1 readiness helpers and existing `missing_archive_days`, `import_day`, aggregation, residency, correlation, and eviction functions.
- Produces: `bootstrap_initial_intelligence(connection, lookback_days) -> None`.

- [ ] Write failing tests showing every missing day is imported and aggregated before the first score refresh, while a source failure prevents the marker; run red.
- [ ] Implement the pipeline with per-day progress logs and the existing resumable archive-run records; materialize residency, correlation, and eviction snapshots before marking ready; run focused tests green.
- [ ] Commit: `feat: prepare intelligence data during first-run bootstrap`.

### Task 3: Compose configuration and operational documentation

**Files:**
- Modify: `docker-compose.yml`
- Modify: `.env.example`
- Modify: `README.md`
- Test: `backend/tests/test_first_run_bootstrap.py`

**Interfaces:**
- Consumes: `INITIAL_HISTORY_LOOKBACK_DAYS` and Task 2 bootstrap behavior.
- Produces: a documented 90-day default and progress/retry operating instructions.

- [ ] Write failing configuration tests for the 90-day environment default and service gating; run red.
- [ ] Add the setting and documentation, preserving existing Compose success dependencies; run focused tests green.
- [ ] Run Python 3.12 full suite, lint, Compose validation, and a clean-volume integration bootstrap; commit: `feat: make fresh installs ready on first open`.

## Plan self-review

Tasks map directly to durable state, required historical/scoring work, and deployment visibility. Every review-focus condition has a focused test in Tasks 1–3; the plan reuses existing source import and scoring logic rather than duplicating it.
