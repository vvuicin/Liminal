# Live Activity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a ready-state Live page showing J-space systems with at least 10 public killmails in the rolling previous 60 minutes and their existing killmail cards.

**Architecture:** A read-only FastAPI endpoint queries `killmails` by event time and groups by system; existing participant/name/type joins supply card previews. React adds a query-string route and header link, polling the endpoint every ten seconds while visible. No data-model or ingestion changes are planned.

**Tech Stack:** Python 3.12, FastAPI, PostgreSQL 16, React 18, TypeScript, Vite.

**Spec:** `docs/superpowers/specs/2026-11-25-live-activity-design.md`

## Global Constraints

- Read `SPEC.md` and update it for the implemented behavior and verified state.
- Use only public J-space killmails; do not edit `sources/` or use private Follow data.
- The 60-minute window uses event time and a server-generated UTC `as_of`; minimum is 10 distinct killmails.
- Preserve the setup gate and existing in-app navigation and killmail card presentation.

## Review Focus

- Boundary timestamps at exactly 60 minutes or just outside must produce consistent inclusion; test the cutoff in the API task.
- A delayed publication with a recent event time should appear on refresh; test event-time filtering in the API task.
- Multiple participants on one killmail must not inflate counts or cards; test distinct killmail counting in the API task.
- Missing public names or ship/value fields must still render a usable card; test frontend rendering.
- A failed refresh or a burst of many killmails must preserve the last successful view and allow all cards to be reached; test frontend behavior and large-result handling.

---

### Task 1: Public Live activity API

**Files:**
- Create: `backend/app/api/routes/live_activity.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_live_activity_api_database.py`

**Interfaces:**
- Produces: `GET /api/v1/live-activity` → `{as_of, window_minutes: 60, minimum_killmails: 10, systems: [{solar_system_id, j_name, killmail_count, latest_kill_at, killmails: KillmailPreview[]}]}`.
- `KillmailPreview` carries the current `LiveKillCard` fields: killmail ID, event time, victim and final-blow names/corporations, victim and final-blow ship names, victim ship type ID, and nullable total value.

- [ ] Write database-backed tests for 9/10-kill boundary, 60-minute cutoff, distinct counts with multiple participants, ordering, missing preview fields, and refreshed late facts.
- [ ] Run the new tests against an isolated migrated PostgreSQL database and confirm the expected failures.
- [ ] Implement the direct query, `Cache-Control: no-store`, server `as_of`, system grouping, and preview serialization.
- [ ] Run the new tests and the relevant existing backend suite; inspect a read-only `EXPLAIN ANALYZE` on the current local database before deciding whether an index is needed.

### Task 2: Live page, navigation, refresh, and specification

**Files:**
- Modify: `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/design-system.css`, `SPEC.md`
- Test: `frontend/tests/live-activity.test.mjs`

**Interfaces:**
- Consumes Task 1's endpoint contract; `/?live=1` selects the page within `IntelligenceApp`.
- Reuses `LiveKillCard` and `startLiveFeedPolling` behavior, with visible stale status on a failed refresh.

- [ ] Write frontend tests for ready-state route and header link, count/ordering/cards, missing fields, empty state, refresh failure, and narrow-screen styling.
- [ ] Run the new frontend tests and confirm expected failures.
- [ ] Implement the page, link, polling, expanded killmail lists, and responsive layout.
- [ ] Run frontend tests and build; update `SPEC.md` with the implemented behavior and limits.
- [ ] Verify the served API and browser if the local stack is available, then commit the feature and plan.
