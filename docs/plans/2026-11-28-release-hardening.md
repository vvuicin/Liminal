# Liminal Release Hardening Implementation Plan

> **For agentic workers:** Use `superpowers:executing-plans` to implement this plan task by task. Each task has checkboxes for tracking. Keep the application serving its last verified projection during recovery. Read `AGENTS.md` and `SPEC.md` first.

**Goal:** Make Liminal a reproducible, recoverable release whose status accurately describes live ingestion, daily archive coverage, and residency history, with no known test or retired-feature residue.

**Architecture:** Keep R2Z2 live evidence, complete daily archive coverage, and derived residency history as separate persisted watermarks. Run recent gap recovery first; process late historical corrections through a bounded durable queue; build history against a stable, verifiable source snapshot and promote atomically. Give tests and restore drills their own database and credentials. Define retention by the evidence needed for replay, then remove only proven-unused data and code.

**Tech Stack:** Python 3.12, FastAPI, PostgreSQL 16, Alembic, Docker Compose, React/TypeScript/Vite, pytest, Node test runner.

**Spec:** `SPEC.md` is the single technical specification. Update it with each implemented behavior. This plan is a handoff and release checklist, not a statement that the work is already done.

## Starting point: verify, do not assume

The read-only audit on 2026-11-28 around 01:49 UTC found:

- All seven continuous Compose services running; bootstrap and foundation had exited successfully. Search, a system report, n0madix's corporation/recent-activity reports, and Live returned HTTP 200. R2Z2 had a freshly checked target and current cursor; n0madix showed eight 24-hour J-space killmails.
- November 26's complete archive existed. November 27 was unpublished by both complete daily sources, recorded as one failed archive row. `daily_reconciliation_state.completed_through` remained November 25. `GET /api/v1/database-status` nevertheless reported `current` because archive status checks running progress, not coverage completeness.
- Active public history was `history-f8bc8f5fe1c28e07-ref1`, with no candidate. CCP reference generation was 2; the ref2 replay had not been promoted. Current score snapshots were being refreshed independently of the full history replay.
- No invalid PostgreSQL constraints, blocked queries, or failed maintenance/replay rows were found. There were 367 completed archive dates, two more than the 365-day retained target because maintenance had not yet run after the outage. The last valid maintenance run was November 26.
- One test-created `maintenance_runs` row had a November 30 start and November 13 completion, and two tiny `2020_01` test partitions remained. Eviction tables were empty, while aggregation/pruning/replay code still referenced them. No synthetic wormhole systems, test-sourced killmails, or unused derived rulesets remained.
- PostgreSQL reported about 3.45 GB for the database; Docker reported about 4.97 GB for its single active volume. These are snapshots, not proof of bloat. Full backend tests had **not** been rerun safely after the earlier live-database test mistake. The focused backend/worker tests and frontend tests/build had passed.

Recheck every fact before acting. Source publication, cursors, and scheduled jobs can change. Record the new baseline and `git status` in the first execution turn. Do not copy the dated values above into code or a migration.

## Global constraints and release contract

- Never run pytest, a migration rehearsal, fixture loading, or destructive maintenance against the application database. A test container must not have credentials that can write to production. The existing `backend/tests/conftest.py` name check is a second line of defense, not isolation.
- Do not edit, move, or delete `sources/`. Preserve J-space-only evidence, Thera/shattered eligibility, NPC filtering, Follow privacy, source provenance, and the distinction between a public loss and inferred residency.
- Do not mark a day covered from R2Z2 alone. Only a validated, complete EVE Ref or zKillboard daily source supplies absence coverage. An expected unpublished day is a waiting state; corruption, authentication, and persistent rate limits are failures.
- Keep the last promoted history available until a candidate passes verification and is promoted in one transaction. Preserve one verified rollback projection until the replacement has passed the release gate.
- Keep year-scale detailed evidence while a full historical replay still depends on it. Raw JSON, combat facts, daily facts, derived history, reference data, audit records, and backups need separate explicit retention rules. `HISTORY_TUNING_MODE=true` currently extends combat retention to the archive cutoff; do not turn it off solely to shrink the volume.
- User manually decides when to publish a GitHub release. An installer/update client follows a pinned tested release, never `main`; updates prompt while the app is running and support **Skip this version** and **Do not show again**.
- For every behavioral task: write a failing test, confirm the failure, implement, rerun focused tests, update `SPEC.md`, review the diff, and commit. Do not expand tests to production. No task is complete because only `readyz` returns 200.
- Before any irreversible live cleanup or schema removal: identify exact rows/dependencies, take and restore-verify a current backup, run the change in staging, present the concrete deletion set, then apply the guarded change. Use additive migrations by default; explicitly document and gate the later destructive removal of empty retired tables.

## Review focus

Each case must have an executable regression test in the owning task:

1. A test runner receives a production URL or a production-capable role: it refuses to start before collection or any write (Task 1).
2. Live is current while yesterday's complete archive is unpublished: the UI says **Live current; daily archive awaiting source**, never **Database current** (Tasks 4–5).
3. An offline gap of two days coexists with 80 changed older totals: startup checks only the missing recent dates; old corrections run later without losing their baseline (Tasks 5–6).
4. Source revisions change during checkpoint 20 of a 53-checkpoint replay: the public pointer remains stable, work resumes deterministically, and no fourfold full rebuild occurs (Tasks 8–9).
5. An old test record or legacy eviction table is removed: active score/history/report results and the one intended rollback remain identical (Tasks 10–12).

## Code and artifact map

| Area | Existing owners | Planned additions or changes |
| --- | --- | --- |
| Test isolation | `backend/tests/conftest.py`, `backend/pytest.ini`, `worker/tests/`, `frontend/tests/` | `docker-compose.test.yml`, `scripts/run_backend_tests.sh`, CI workflow, safety regression tests. |
| Backup and audit | `backend/app/maintenance/retention.py`, `backend/app/observability/metrics.py`, `SPEC.md` | `scripts/backup_database.sh`, `scripts/restore_smoke.sh`, read-only release-audit command/report. |
| Freshness | `backend/app/setup/catchup_status.py`, `backend/app/api/routes/setup.py`, `frontend/src/App.tsx`, `frontend/tests/setup-status.test.mjs` | Explicit live/archive/history states and source timestamps; migration if persisted source availability is needed. |
| Daily ingestion | `backend/app/history/daily_coverage.py`, `backend/app/cli/run_live_ingestion.py`, `backend/app/importers/zkill_history.py`, `worker/app/catchup.py`, `worker/app/main.py` | Per-date source checks, contiguous recent watermark, bounded historical correction queue, restart-safe progress. |
| Live and replay | `backend/app/importers/r2z2.py`, `backend/app/history/replay.py`, `backend/app/history/ruleset.py`, `backend/app/cli/rebuild_history_ruleset.py` | Cursor/aggregate recovery tests, scoring-relevant fingerprint tests, source-snapshot/replay convergence tests. |
| Retention and retired code | `backend/app/maintenance/retention.py`, `backend/app/activity/aggregates.py`, `backend/app/history/prune.py`, `backend/app/history/replay.py`, `backend/migrations/versions/` | Evidence inventory, guarded cleanup migration, removal of empty eviction compatibility paths after rollback audit. |
| Distribution | `docker-compose.yml`, `backend/Dockerfile`, `worker/Dockerfile`, `frontend/Dockerfile` | Pinned tagged release artifacts, Mac/Linux/Windows launchers, opt-in in-app update flow, clean-install checks. |

## Phase A — make development and recovery safe

### Task 1: Physically isolate all database tests

**Files:** Create `docker-compose.test.yml`, `scripts/run_backend_tests.sh`, and `backend/tests/test_test_database_guard.py`; modify `backend/tests/conftest.py` and CI configuration (create `.github/workflows/verify.yml` if none exists).

**Interface:** The test runner creates a distinct Compose project, database volume, network, and role. It passes both `DATABASE_URL` and `TEST_DATABASE_URL` pointing only to that test database. The production Compose network/credentials are absent. Tests needing `CREATEDB` use only the test role.

- [ ] Write safety tests: the runner rejects the application URL, a different spelling of the same database, and an unmarked database; a valid isolated URL can create/drop its own fixture database.
- [ ] Run them and observe the intended failures against the current guard. Use `--collect-only` for negative cases; never let a negative case execute integration tests.
- [ ] Implement the isolated Compose runner and strengthen the collection guard using actual connection identity/role plus an explicit test-database marker. Do not rely on database-name string comparison alone.
- [ ] Run the complete backend and worker suites using `scripts/run_backend_tests.sh`; run `cd frontend && npm test && npm run build`. Verify the live database's schema version, archive count, active ruleset, and test-row counts are unchanged before/after.
- [ ] Document the sole supported test command in `SPEC.md` and commit this task. Treat any newly failing test as a real failure or an isolated-fixture defect; do not point tests at live data to make them pass.

### Task 2: Prove backup and restore before cleanup

**Files:** Create `scripts/backup_database.sh`, `scripts/restore_smoke.sh`, and `backend/tests/test_backup_manifest.py`; update the operations section of `SPEC.md`.

- [ ] Write tests for a backup manifest: source database identity, schema revision, UTC start/end, checksum, and active ruleset must be recorded; a truncated dump must fail validation.
- [ ] Implement a consistent PostgreSQL custom-format backup to an ignored path, with no secret printed. Check `pg_restore --list` and checksum before accepting the artifact.
- [ ] Restore it to a newly created, isolated database and verify Alembic revision, 2,604 reference systems (or current legitimate count), completed archive count, active projection, representative n0madix/system reports, and basic FK/coverage invariants. Never restore over live data in this task.
- [ ] Save a dated restore report outside `sources/`; document the restore command and recovery time; commit scripts/tests/docs. Re-run a restore drill before every later live destructive operation.

### Task 3: Capture a reproducible release baseline

**Files:** Create `backend/app/cli/audit_release.py` and `backend/tests/test_audit_release.py`; update `SPEC.md`.

- [ ] Write tests for a read-only audit that distinguishes live cursor lag, complete archive gaps, active/target history generation, pending work, failed jobs, test markers, invalid constraints, old partitions, retention lag, and physical/logical sizes.
- [ ] Implement JSON and human-readable output with UTC timestamps and no secrets; use read-only transactions/queries. Do not count expected K-space rejection as an error.
- [ ] Run against the live database read-only and save a dated baseline in `docs/release/`; reconcile every discrepancy with raw tables and `SPEC.md`; commit the audit tool and documentation.

## Phase B — make freshness truthful and recovery bounded

### Task 4: Replace the misleading database status contract

**Files:** Modify `backend/app/setup/catchup_status.py`, `backend/app/api/routes/setup.py`, `backend/tests/test_database_catchup_status.py`, `frontend/src/App.tsx`, `frontend/tests/setup-status.test.mjs`; add a migration only for state that cannot be derived reliably.

**Interface:** Expose separate `live`, `daily_archive`, and `history` state objects, each with `phase`, last verified timestamp/watermark, and reason. Preserve old response fields temporarily if existing clients need them. Top-level `current` requires all required components to be current; `awaiting_source` is distinct from processing and failure.

- [ ] First test the state matrix: fresh R2Z2 + missing yesterday; stale target + complete archive; complete archive + target ruleset mismatch; running/stalled history; source 404; all current. Include the 45-second live-target freshness boundary currently in code.
- [ ] Confirm current code fails the missing-archive and pending-history cases; implement source-backed status, then render exact dates and reasons in the header. Label global R2Z2 sequence counts as feed entries, not J-space kills.
- [ ] Verify API and browser states against fixture data, including an actually unpublished day. `readyz` must retain its connectivity meaning; the status endpoint carries freshness.
- [ ] Update the API contract and operational interpretation in `SPEC.md`; commit.

### Task 5: Make recent archive recovery a true gap repair

**Files:** Modify `backend/app/history/daily_coverage.py`, `backend/app/cli/run_live_ingestion.py`, `worker/app/catchup.py`, `backend/tests/test_reconciliation_plan.py`, `backend/tests/test_daily_reconciliation_database.py`; add a state migration if the existing pointer cannot represent contiguous progress.

- [ ] Test a two-day outage with November 26 already complete, November 27 unpublished, and 80 older changed totals: only November 27 is attempted at startup; November 26 is not downloaded again; old dates are untouched.
- [ ] Test source availability separately: 404/410 absent is `awaiting_source`; a malformed index/raw file is failure; 429 respects `Retry-After`; a source outage preserves last verified coverage and retries with backoff/jitter. Never create absence coverage from R2Z2.
- [ ] Implement a contiguous **recent** watermark based on completed day records, not only a successful whole-pass boolean. Preserve a later completed day if an earlier day is unavailable. Commit each verified day and restart-safe progress atomically.
- [ ] Run isolated PostgreSQL tests and a Docker restart simulation. Measure source calls and wall time against the pre-change baseline; require the two-day repair to scale with missing days rather than 365 retained days.
- [ ] Update `SPEC.md`; commit. Do not manually mark an unpublished day complete to satisfy this gate.

### Task 6: Bound and persist older corrections

**Files:** Modify `backend/app/history/daily_coverage.py`, `worker/app/main.py`, `worker/app/catchup.py`, `backend/tests/test_reconciliation_plan.py`, `backend/tests/test_daily_reconciliation_database.py`; add an Alembic migration for per-date observed/applied totals and queue progress.

**Interface:** Each historical date has an observed source total, an applied/verified total or digest, checked time, and retry state. A batch has a durable cursor, start/finish, processed count, and bounded time/day budget. Recent repair preempts or takes priority over the next historical batch.

- [ ] Test 80 changed dates with a bounded batch, restart after date 5, a bad date 6, and a newly missing recent date. No changed date is forgotten when a totals baseline advances; errors retry later; recent work starts promptly.
- [ ] Implement small committed batches with source rate limits and a progress budget; schedule more background batches while the live feed is current. Do not run a months-long blocking startup pass.
- [ ] Verify eventual drain on fixture archives and truthful progress on the header. Record when a pass is fully verified separately from merely attempted.
- [ ] Update `SPEC.md`; commit. Set a measured correction-drain service target after testing source rate limits.

### Task 7: Prove live cursor and aggregates recover exactly

**Files:** Modify `backend/app/importers/r2z2.py`, `backend/app/activity/aggregates.py`, `worker/app/live.py` only if tests expose defects; add cases to `backend/tests/test_live_aggregation_database.py` and `worker/tests/test_live_service.py`.

- [ ] Test process death after persisting a sequence but before aggregation, duplicate sequence replay, a missing numbered event, stale `sequence.json`, and a late killmail dated before the latest archive.
- [ ] Require cursor and per-day aggregate results to match a clean replay exactly, with no missed J-space facts or double-counted participation. Confirm K-space entries advance the global cursor without becoming J-space records.
- [ ] Fix only demonstrated gaps; benchmark catch-up throughput and source pacing; update `SPEC.md`; commit.

## Phase C — make history converge without repeated rebuilds

### Task 8: Audit scoring-relevant reference fingerprints

**Files:** `backend/app/history/ruleset.py`, reference refresh/classification owners, `backend/tests/test_history_replay.py`, relevant reference tests.

- [ ] Test a cosmetic CCP type addition, a name/layout-only change, a scoring-flag change on an unused type, and a scoring-flag/system change that actually affects retained J-space evidence.
- [ ] Require the first three cases to leave the history generation unchanged and the last case to advance it exactly once with the affected days reaggregated.
- [ ] Compare current `ref1` and target `ref2` inputs in staging; identify the actual scoring-relevant difference before replaying or discarding either. Update `SPEC.md`; commit any fix.

### Task 9: Make candidate replay converge under source changes

**Files:** Modify `backend/app/history/replay.py`, `backend/app/cli/rebuild_history_ruleset.py`, `backend/tests/test_history_replay.py`; add migration only for durable snapshot/checkpoint metadata.

- [ ] Reproduce a source revision at checkpoint 20/53, a new completed archive during replay, and a worker restart. Assert the public pointer never changes to a partial candidate and completed safe checkpoints are not gratuitously rebuilt four times.
- [ ] Choose and implement a verifiable replay boundary: a pinned set of 365 completed days and source revision/digest, plus bounded delta catch-up or checkpoint resume under the existing handoff lock. If a source changes, record why progress paused and resume only the affected work; never loop through four whole-year candidates without a stable source.
- [ ] Compare promoted history, scores, boundary certificates, and representative reports against a clean scratch replay of the same final source snapshot. Verify atomic promotion and rollback.
- [ ] Observe one complete staging replay while live ingestion continues. Update `SPEC.md`; commit. Do not declare this task complete from unit tests alone.

## Phase D — remove residue without losing replay evidence

### Task 10: Establish and enforce the retention inventory

**Files:** Modify `backend/app/maintenance/retention.py`, `backend/tests/test_retention.py`, `backend/tests/test_retention_database.py`, worker maintenance scheduling, and `SPEC.md`.

- [ ] Inventory every table, partition, index, raw payload, audit row, projection, and backup by owner, retention window, size, and replay dependency. Decide the year-scale combat retention explicitly; keep it while full replay needs those facts.
- [ ] Test an offline week, a deferred maintenance run, an active replay lock, month boundaries, and a source cutoff that advances past old partitions. Verify 365 completed covered days remain after pruning and no active/rollback evidence is lost.
- [ ] Fix the maintenance record clock inconsistency, then remove the single identified future-dated test row and the two verified empty `2020_01` test partitions only after Task 2's backup/restore drill and a staging dry run. Guard deletions by IDs/names and observed emptiness.
- [ ] Run maintenance in staging; measure before/after row counts and size. Apply live changes only with a reviewed deletion report; update `SPEC.md`; commit code/migration. Do not run `VACUUM FULL` or bulk `DELETE` merely to make the volume look smaller.

### Task 11: Remove retired eviction paths in stages

**Files:** `backend/app/activity/aggregates.py`, `backend/app/history/prune.py`, `backend/app/history/replay.py`, `backend/app/api/routes/systems.py`, `backend/app/api/routes/corporations.py`, `frontend/src/App.tsx`, relevant tests, a new migration, and `SPEC.md`.

- [ ] First verify all three eviction tables are empty, no active/rollback projection references them, and no supported API/client needs `likely_evicted` or `possible_eviction`. Record the exact queries and report.
- [ ] Write regression tests proving structure-loss facts, residency, historical episodes, and report compatibility still behave correctly after removing the legacy paths. Remove the now-dead aggregate/prune/replay joins and compatibility handling.
- [ ] In staging, apply a separate, explicitly reviewed cleanup migration that drops only proven-empty retired tables. Historical Alembic revisions remain unchanged. Test upgrade from a current backup and a fresh install; define a rollback strategy before live application.
- [ ] Update `SPEC.md`; commit. If a genuine frozen rollback dependency remains, keep and document the minimal compatibility path instead of forcing deletion.

### Task 12: Measure and tune database health

**Files:** Add targeted query/index migrations or maintenance code only when measurements justify them; `backend/tests/test_*database.py`; `SPEC.md`.

- [ ] Capture `EXPLAIN (ANALYZE, BUFFERS)` for system, corporation, Live, recent feed, score refresh, and replay checkpoint queries on staging data. Record p50/p95 API latency, ingestion throughput, table/index sizes, autovacuum, dead tuples, WAL, and disk growth.
- [ ] Set performance budgets from the measured baseline, then change one query/index or maintenance setting at a time with regression tests. Preserve ingest throughput when adding read indexes.
- [ ] Verify cleanup and ordinary VACUUM/ANALYZE reclaim reusable space; schedule a controlled rebuild only if physical bloat is demonstrated and a restored backup/rollback is ready.
- [ ] Add a capacity estimate for a full year of facts plus one candidate and one rollback. Update `SPEC.md`; commit only measured improvements.

## Phase E — prove product behavior and operation

### Task 13: End-to-end behavior and calibration

**Files:** Extend `backend/tests/`, `frontend/tests/`, and a browser smoke harness; modify product code only for reproduced defects.

- [ ] Build a fixture set for search, system/corporation/character reports, Live, 24-hour feeds, Thera/shattered systems, NPC affiliations, structure losses, coverage uncertainty, and known difficult residency counterexamples from `SPEC.md`.
- [ ] Test API and browser states for first install, current data, missing archive, delayed live source, background corrections, candidate replay, failed replay, and restored backup. Confirm n0madix-like recent kills appear once the R2Z2 cursor passes their sequence.
- [ ] Verify key accessibility/responsive states and no stale header claim. Run full suites and production frontend build in Task 1's isolated environment; perform a manual browser review against staging.
- [ ] Fix and commit each distinct defect with its reproducing test and a `SPEC.md` update. No snapshot-only test may substitute for a source-backed correctness assertion.

### Task 14: Make faults visible and recoverable

**Files:** `backend/app/observability/metrics.py`, health/status routes, worker/live/history service entry points, Compose health checks, `SPEC.md`, `docs/release/runbook.md`.

- [ ] Define alerts and runbook actions for live target age/cursor lag, latest publishable archive gap, deferred-correction backlog age, replay stalled/restarted, maintenance age, backup age, reference failures, disk headroom, and repeated HTTP 5xx. Exclude expected source 404 from crash/error alerts while still showing `awaiting_source`.
- [ ] Test each signal from persisted state, including process death and source recovery. Give each long-running job a heartbeat, last success, last error, and next retry; prevent a silent child-process crash.
- [ ] Add a read-only operator view or report with exact source timestamps and the active history version. Run a restart drill and follow only the documented runbook to recover. Update `SPEC.md`; commit.

### Task 15: Package a reproducible user-approved release

**Files:** release workflow, Compose release file, installer/launcher scripts for macOS, Linux, and Windows, update UI/tests, `SPEC.md`, release runbook.

- [ ] Build from a user-selected, tested GitHub release tag, with pinned image digests and a recorded database migration range. Never install from moving `main`; never publish a release automatically.
- [ ] For a computer with Docker already installed, make each OS launcher download the selected release, verify the artifact, create its data directory, start Compose, and open the setup page without terminal use. Keep the persistent volume across app upgrades and provide a clear repair/rollback path.
- [ ] Test a clean install, restart, upgrade, declined update, **Skip this version**, **Do not show again**, and failed update on all three OSes. Update prompts appear only while Liminal runs; an update applies only after the user chooses it.
- [ ] Audit third-party data/assets, credentials, dependencies, and distribution rights before publishing. Document provenance and any unresolved rights instead of silently bundling uncertain material. Update `SPEC.md`; commit the release machinery separately from the user-controlled tag.

## Phase F — release gate

### Task 16: Execute the release rehearsal and soak

**Files:** `docs/release/<date>-verification.md`, final `SPEC.md` audit snapshot, release checklist. Product changes only for defects found during rehearsal.

- [ ] Create a fresh install with a new volume, a restored install from Task 2, and a staging clone of the current live data. Verify migrations, bootstrap, 365 complete archives, current/live status, and representative reports. No production test data may be introduced.
- [ ] Simulate a two-day outage and a late correction to an old date. Measure: recent gap repaired first; live sequence caught up; old correction eventually applied; one stable history promotion; no false `current` state; the last promoted report stays available throughout.
- [ ] Soak the complete stack for at least 72 hours with controlled source 404/429, process restarts, midnight/month boundaries, maintenance, backups, and restore verification. Record every unexpected error and regression; reset the soak clock after a release-blocking fix.
- [ ] Require: full isolated test suites and frontend build green; zero unexplained failed jobs or invalid constraints; no test or retired-feature residue; measured latency/capacity within agreed budgets; fresh backup and successful restore; all three OS install/upgrade checks; `SPEC.md` matching deployment; clean Git tree.
- [ ] Produce a signed-off release report with observed dates, counts, timings, remaining limitations, rollback steps, and the exact commit. The user decides whether and when to tag/publish the release.

## Execution order and handoff

1. Tasks 1–3 are prerequisites for any broad testing or live cleanup. Task 1 is the immediate priority because the earlier guard still shares a server/role boundary with the running app.
2. Tasks 4–7 fix the user-visible freshness and catch-up contract. Do not let a successful live poll hide an unavailable daily archive.
3. Tasks 8–9 settle the ref1/ref2 history question and prevent repeated full rebuilds. Task 9 depends on the durable source state from Tasks 5–6.
4. Tasks 10–12 remove only proven residue and tune measured bottlenecks. The cleanup migration follows the verified backup/restore drill.
5. Tasks 13–16 prove behavior, observability, distribution, and release readiness. Ship only after Task 16's recorded gate passes.

**Start the next conversation with:**

> Read `AGENTS.md`, `SPEC.md`, and `docs/plans/2026-11-28-release-hardening.md` in `/Users/victorvuicin/_w0rk/_AI/Liminal`. Execute this plan sequentially, beginning with Task 1. Recheck the live baseline first. Never run tests or fixture loading against the live database; create a physically isolated test stack. Keep `sources/` untouched, update `SPEC.md` with each change, and commit completed tasks. Do not mark the release ready until Task 16 passes. Tell me what changed, what was verified, and what remains after each phase.

This is a plan for implementation, not authorization to call a live database clean because a status endpoint returns 200. Source publication delays remain external; honest states and automatic recovery are required outcomes.
