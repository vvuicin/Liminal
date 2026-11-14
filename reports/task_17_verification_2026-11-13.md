# Task 17 — Structure-loss classification and correlation

Date: 2026-11-13

## Assessment

The repository already had the Task 9 foundation for this task:

- SDE type classification emits `high_residency`, `medium_utility`, and
  `low_poco_pos` tiers.
- Daily aggregation writes permanent public `structure_loss_events`, records
  attacker summaries, and derives six-hour co-defender corporation candidates.
- The database already preserves these facts without a foreign key to the
  partitioned `killmails` table.

It did not yet correlate an alt holding corporation's structure loss with an
established resident corporation, persist that explainable derivation, or
prevent low-POCO/POS losses from feeding a later assessment.

## Delivered

- Added pure deterministic correlation rules with this required priority:
  direct resident owner, same-alliance resident, then co-defender resident for
  high-residency structures.
- Added permanent `structure_loss_correlations` records, linked only to the
  permanent distilled structure-loss fact. No foreign key targets a partitioned
  raw combat table.
- Low-POCO/POS and non-anchorable-system observations are retained but marked
  `not_assessable`; no eviction event is created in Task 17.
- Added an idempotent refresh CLI and scheduled it immediately after the
  residency refresh.

## Verification

- Focused pure-rule and SDE-tier tests: 6 passed.
- Ruff: passed.
- Real PostgreSQL: Alembic migration `0009 -> 0010` applied and the direct
  owner plus same-alliance holding-corporation integration fixture passed.

## Deferred to Task 18

Event grouping, baseline/post-loss window assessment, eviction status
transitions, residency-history closure, and corporation-derived character-home
demotion are intentionally not implemented here.
