# Residency Episodes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver explainable corporation residency episodes, holding attribution, campaign assessment and read-only calibration.

**Architecture:** A pure chronological engine consumes daily facts, event-time opposing combat, home losses and archive dates. A database adapter loads those facts and projects results into existing ruleset-scoped tables; all live, historical and diagnostic entry points use the same engine.

**Tech Stack:** Python, dataclasses, PostgreSQL/psycopg2, FastAPI, React/TypeScript.

**Spec:** docs/superpowers/specs/2026-11-16-residency-episodes-design.md

## Global Constraints

- Public J-space only; Thera allowed and other shattered systems excluded.
- NPC corporations excluded. No private Follow inputs.
- Unique pilot count has zero classification weight.
- Candidate history is source-version checked and promoted atomically.
- No entity-specific scoring exceptions; character algorithm remains separate.

## Review Focus

- Sparse holding corporations must not be interpreted as recovered because another corporation returns.
- Current alliances and future combat must not contaminate historical campaign roles.
- Structure-only cleanup must not advance occupancy clocks.
- Low coverage must postpone departure; R2Z2 positives do not prove quiet days.
- Infill fights and attacker-owned structures must not manufacture residential footholds.

### Task 1: Pure chronological engine

**Files:** Create backend/app/residency/episodes.py, backend/app/residency/episode_config.json, backend/tests/test_residency_episodes.py.

**Interfaces:** `evaluate_system(activities, losses, combats, covered_dates, eligibility, as_of, config) -> dict[int, CorporationAssessment]`; pure dataclasses `HomeLoss`, `Combat`, `EpisodeConfig`, `CorporationAssessment`.

- [ ] Write tests for one-pilot persistence, large fleet rejection, gaps/returns, incidental visits, calendar boundaries, missing archives, individual recovery, holding homes, staging, long infill and visitor fractions.
- [ ] Run pytest; confirm missing engine fails.
- [ ] Implement chronological activity episodes, time-local campaign role inference, ownership and per-corporation assessments using approved values.
- [ ] Run tests and verify passing; commit engine and tests.

### Task 2: Shared database projection and diagnostics

**Files:** Create backend/app/residency/episode_store.py, backend/app/cli/evaluate_residency.py, backend/tests/test_episode_store_database.py. Modify residency/materialize.py, history/materialize.py, history/replay.py, history/ruleset.py, evictions/materialize.py, evictions/materialize_events.py, cli/verify_residency.py.

**Interfaces:** `load_assessments(connection, as_of, system_id=None, config=...)` returns pure assessments; `refresh_episode_projection(connection, as_of, ruleset_id, commit)` materializes scores, episodes and campaigns. Preserve legacy call signatures for explicitly supplied legacy configurations and character paths.

- [ ] Add failing PostgreSQL tests for idempotent multi-corporation attribution, evidence dates, isolated rulesets and read-only evaluation.
- [ ] Implement bounded loaders and adapters, deterministic event IDs and shared diagnostics. Fingerprint every new parameter.
- [ ] Run unit and isolated PostgreSQL tests; compare all seven example systems at current and historical dates; record differences rather than tailor rules.
- [ ] Commit integration after checks pass.

### Task 3: Public report, evaluation and rollout

**Files:** Modify backend/app/api/routes/systems.py, frontend/src/App.tsx, relevant frontend tests, SPEC.md. Create dated example evaluation fixture and report under docs/superpowers/.

**Interfaces:** Preserve report fields and expose new evidence through existing evidence JSON; map pending campaign assessments to Potentially evicted copy. Read active config from the projection rather than filtering out an old active ruleset during replay.

- [ ] Add failing tests for pending labels and retained old active results.
- [ ] Implement presentation and operational configuration documentation.
- [ ] Run backend suite, real PostgreSQL integration, worker suite, frontend tests/build; independently review the full diff and fix consequential findings.
- [ ] Build/evaluate a candidate using intended database only after verification; retain prior projection and report any rollout limits.
- [ ] Commit verified changes; record actual checks and final status.
