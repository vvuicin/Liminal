# Phase 2 progress — 2026-11-13

## Task 9 — daily activity aggregates

**Status: signed off and data-ready for Task 10.** Task 9 is complete; no Task
10 scoring, API, or UI work was started.

## Verified behavior

- Daily character aggregates are built only from accepted J-space killmails and
  retain the participant's event-time corporation ID.
- Corporation aggregates accept only player corporations (`corporation_id >=
  2000000`), while characters in NPC corporations remain in direct character
  aggregates.
- `active_pilot_ids` is a sorted, distinct `BIGINT[]` and reconciles exactly
  with raw participant IDs for every aggregate row.
- Kills, losses, encounters, utility/pod/ratting loss signals, structure-loss
  facts, and source-coverage rows are produced deterministically.
- Structure-loss facts now include sorted player-corporation co-defenders that
  lost ships in the same system within +/-6 hours to an overlapping attacker
  corporation set. This is an observed fact only; no eviction inference was
  added.
- A re-run reconciles stale, unlinked structure-loss facts when corrected type
  classification no longer identifies the victim as a structure. Facts already
  attached to a future eviction event are retained for that workflow's
  historical-correction policy.

## Changes

- `backend/app/activity/aggregates.py`
  - adds co-defender fact aggregation to public structure-loss observations;
  - reconciles stale unlinked structure-loss facts before upserting the day;
  - keeps daily aggregate replacement and source-coverage behavior unchanged.
- `backend/tests/test_activity_aggregates_database.py`
  - extends the real-PostgreSQL regression test for co-defender evidence and
    corrected-classification reconciliation, while preserving NPC exclusion,
    event-time affiliation, exact pilot-set, Thera, coverage, and idempotency
    checks.
- `backend/app/cli/import_everef_archive.py`
  - validates the daily archive URL and marks a successful manual EVE Ref
    import complete in `archive_import_runs`, closing the source-coverage
    provenance gap.
- `backend/tests/test_everef.py`
  - covers daily archive URL validation without a network call.
- `backend/requirements-dev.txt`
  - uses Starlette's supported `httpx2` test-client dependency, eliminating
    the upstream compatibility deprecation warning.

## Verification evidence

Commands run against a clean PostgreSQL 16 database (`liminal_task9_test`):

```sh
alembic upgrade head
TEST_DATABASE_URL=postgresql://liminal:liminal@db:5432/liminal_task9_test \
  python -m pytest -q tests/test_activity_aggregates_database.py
TEST_DATABASE_URL=postgresql://liminal:liminal@db:5432/liminal_task9_test \
  python -m pytest -q
ruff check app tests
```

Results:

- focused Task 9 real-PostgreSQL test: `1 passed`;
- complete backend suite: `33 passed` with no warnings;
- Ruff: all checks passed.

## Remediation and final readiness gate

The incomplete local snapshot and test-fixture contamination were repaired
without modifying `sources/`:

- The locally retained CCP SDE build `3693310` archive was SHA-256 verified
  against `reference_imports` and restored 53,925 classifications (342
  structure types and 98 home-utility types).
- The EVE Ref archives for 2026-11-05 through 2026-11-11 were restored with
  the Phase 1 daily counts `1,410; 1,282; 2,033; 2,505; 1,148; 1,273; 1,571`,
  totaling 11,222 J-space killmails. All seven archive-completion ledger rows
  are now present.
- All derived daily rows were rebuilt. The archive interval produces 394
  structure-loss facts; the additional current R2Z2 data contributes one
  later public structure-loss fact.
- The proven test rows were removed: zero `source_name='test'` killmails,
  zero test classifications, and zero structure-loss facts without retained
  raw observations remain.
- A complete deterministic rerun produced identical full aggregate,
  coverage, and structure-fact snapshot hashes before and after:
  `becd814093f1ac9566050107fbbc1d38`.
- Raw-to-derived reconciliation found zero missing or unexpected character or
  player-corporation groups and zero `active_pilot_ids` mismatches.
- J-space metadata remains valid: 2,604 systems; Thera is non-anchorable,
  NPC-station-equipped, and residency eligible; 105 systems are residency
  ineligible; and J105934 remains ordinary with permanent static `W237`.

No known Task 9 blocker remains. The pre-repair database dump is retained at
`/private/tmp/liminal-before-phase2-data-repair-2026-11-13.dump` for local
rollback only. The rebuilt backend and worker were restarted successfully;
`/api/v1/healthz` returned `{"status":"ok"}` and `/api/v1/readyz` returned
`{"status":"ready"}`.

## Task 12 — System Intelligence API

**Status: signed off.** The read-only System Intelligence API is implemented
with versioned materialized corporation-residency score snapshots and no UI
work. It validates J-names/Thera and returns permanent system/static metadata,
eligible current candidates, visitors, public historical residency, evidence,
coverage, score version, report timestamp, and limitations.

The score materializer replaces one configuration snapshot atomically from
public daily aggregates; it makes no ESI calls and never accesses
`private_follow`. The worker refreshes it every 15 minutes. Report lookup
indexes cover score and history paths. API tests explicitly verify a normal
resident system, malformed input, Thera as non-anchorable but resident
eligible, and shattered-system resident suppression.

Clean PostgreSQL 16 verification through migration `0009_system_report_indexes`
passed all 48 backend tests; `ruff check app tests` and Task 12 formatting
checks passed. In the imported J-space database, `corp-residency-v1`
materialized 21,361 scores with zero NPC-corporation scores and 102 current
resident candidates. A real `J231710` API request returned HTTP 200 in 0.018
seconds. See `reports/task_12_verification_2026-11-13.md` for the full record.

## Task 13 — System Search screen

**Status: complete and ready for web testing.** The local React/Vite screen at
`http://localhost:3000` searches J-names and Thera and renders an evidence-first
report with resident, visitor, coverage, history, metadata, freshness, and
uncertainty panels. It prominently preserves the distinction between observed
public combat and inference, including permanent static destination classes
rather than live-destination claims.

The UI was browser-checked against real `J231710` and Thera reports. It shows
Thera's NPC-station/resident-eligible state and limits visible candidate lists
for readability. A proven large-payload issue in the API was fixed at the
source: each ranked group is bounded to 24 public candidates before response
serialization. `npm run build` passed; backend Ruff checks passed; frontend,
backend, and worker are running locally. See
`reports/task_13_verification_2026-11-13.md` for evidence.
