# Corporation Friends Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the ten corporations that most often appeared with the viewed corporation on the attacker side of public J-space killmails in the last 90 days.

**Architecture:** Extend the existing corporation activity profile with a read-time, distinct killmail pair query. Render its results in a separate Friends section using the established ranked list layout. Keep the feature separate from residency calculations.

**Tech Stack:** FastAPI, PostgreSQL, React, TypeScript, Python pytest, Node test runner.

**Spec:** `docs/superpowers/specs/2026-11-18-corporation-shared-killmails-design.md`

## Global Constraints

- Use only public J-space killmail participants; include roles `attacker` and `final_blow`, not `victim`.
- Use event-time corporation attribution: `COALESCE(event_corporation_id, corporation_id)`.
- Use the same 90-day observation window as Top pilots and Top ships; return at most ten other player corporations, including same-alliance corporations.
- Count each `(killmail_id, occurred_at)` once per pair. Order by count descending, latest shared killmail descending, then corporation ID.
- Keep `SPEC.md` accurate about shipped behavior and limitations; do not alter `sources/`.

## Review Focus

- A killmail with several pilots from both corporations counts once: backend integration test in Task 1.
- A victim corporation never becomes a Friend because it appears on the killmail: backend integration test in Task 1.
- Same-alliance corporations and `final_blow` participants are included: backend integration test in Task 1.
- The exact 90-day boundary excludes older events: backend integration test in Task 1.
- More than ten results or missing activity still renders a bounded, readable list or empty state: frontend test in Task 2.

---

### Task 1: Friends data in corporation report

**Files:**
- Modify: `backend/app/api/routes/corporations.py`
- Test: `backend/tests/test_corporations_api_database.py`

**Interfaces:**
- Produces `activity_profile.friends: list[dict]`, each item `{corporation_id: int, name: str | None, shared_killmail_count: int, last_shared_at: datetime}`; existing `activity_profile.lookback_days` remains 90.

- [ ] **Step 1: Write a failing integration test** with two shared attacker killmails, duplicate pilots, `final_blow`, a same-alliance partner, a victim-only corporation, an NPC, a self-only killmail, and an event older than 90 days. Assert exact friend IDs, counts, last shared dates, and order through `GET /api/v1/corporations/{id}`. Include deterministic tie cases.
- [ ] **Step 2: Run the targeted backend test** against an isolated, migrated PostgreSQL database; confirm it fails because `activity_profile.friends` is absent.
- [ ] **Step 3: Add `_load_corporation_friends(cursor: Any, *, corporation_id: int, observed_at: datetime) -> list[dict[str, Any]]`** and return its result from `_load_corporation_activity_profile`. Derive candidate killmails from the viewed corporation's attacker rows, join other attacker rows on killmail ID and timestamp, deduplicate, group and rank. Resolve names from `corporations` with a left join. Use the existing `ACTIVITY_PROFILE_DAYS` constant.
- [ ] **Step 4: Rerun the targeted backend test and relevant corporation API tests**; confirm they pass. Measure the new query on populated retained data and add an index only if the response time is materially worse than the existing corporation report.
- [ ] **Step 5: Commit the backend and test changes.**

### Task 2: Friends section and project specification

**Files:**
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/styles.css` only if the existing ranked list styles need a Friends-specific layout adjustment.
- Test: `frontend/tests/corporation-search.test.mjs`
- Modify: `SPEC.md`

**Interfaces:**
- Consumes `activity_profile.friends` from Task 1; older reports without the field render an empty Friends section.

- [ ] **Step 1: Write failing frontend tests** for a Friends heading after Top pilots and Top ships and before Activity timeline, the 90-day J-space subtitle, rank/logo/local corporation link/count/last date, at most ten rows, scrolling when there are more than two rows, and an empty message when no friends exist.
- [ ] **Step 2: Run `npm test` in `frontend`**; confirm the new tests fail because the section is absent.
- [ ] **Step 3: Extend `CorporationReport["activity_profile"]` and render `CorporationFriendsSection`** in `frontend/src/App.tsx`. Reuse the established `top-activity-list` styles and the same `lookback_days`; label the section **Friends** and the metric **shared killmails**.
- [ ] **Step 4: Update `SPEC.md`** to describe the 90-day public J-space attacker-side count and its limitation as evidence of co-participation rather than a confirmed relationship.
- [ ] **Step 5: Run the frontend tests and production build, relevant backend tests, and `git diff --check`**; confirm all pass. Review the rendered list at desktop and narrow width if a browser is available.
- [ ] **Step 6: Commit the frontend, tests, and specification.**
