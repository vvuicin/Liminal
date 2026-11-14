# Task 12 verification — System Intelligence API

## Verdict

**Task 12 is complete and signed off.** The public System Intelligence API is
read-only, uses only materialized public score data, and does not begin Task
13 UI work.

## Delivered behavior

- `GET /api/v1/systems/{j_name}` accepts a six-digit J-name (case-insensitive)
  or `Thera`; malformed identifiers receive FastAPI validation errors and
  unknown valid-shaped identifiers receive `404`.
- A report returns permanent J-space metadata, permanent static wormhole
  destination classes, current likely residents, lower-confidence candidates,
  visitors, historical corporation residency records, public structure-loss
  fact count, source coverage, score version, snapshot timestamp, and explicit
  observation limitations.
- Scores are materialized from `corp_system_daily` by a versioned, atomic
  replacement job. The worker refreshes the current configuration every 15
  minutes; `python -m app.cli.refresh_residency_scores` permits a safe manual
  refresh.
- The endpoint makes no ESI requests, does not calculate scores on request,
  and never reads `private_follow`. It only queries public metadata, coverage,
  public structure-loss facts, materialized scores, and public history.
- NPC corporations are excluded by the aggregate-table constraint and by the
  report query. Thera remains resident eligible despite being non-anchorable;
  shattered/C13 systems never expose current resident conclusions.
- The score and history lookup indexes make the system/configuration lookup
  efficient without changing raw data or static metadata semantics.

## Automated verification

An isolated PostgreSQL 16 database was recreated, migrated through
`0009_system_report_indexes`, and used for the full backend test suite.

- Focused materialization/API integration tests: `2 passed`.
- Full clean real-PostgreSQL suite: `48 passed`.
- `ruff check app tests`: passed.
- `ruff format --check` for all six Task 12 source/test files: passed.

The API integration coverage includes a normal J-system with a materialized
resident, malformed input, Thera's non-anchorable but resident-eligible state,
and a shattered system whose resident output is suppressed.

## Imported-data reconciliation and live-stack check

The existing imported J-space window was materialized with
`corp-residency-v1`:

| Check | Result |
|---|---|
| Materialized scores | 21,361 |
| NPC corporation scores | 0 |
| Current resident candidates | 102 |
| Thera metadata | non-anchorable, NPC stations present, residency eligible |
| `J231710` endpoint | HTTP 200 in 0.018 seconds |

The live `J231710` response exposed permanent `C247 -> c3` and `H900 -> c5`
static metadata, public source coverage, candidate evidence, and the required
public-combat uncertainty limitation. Static metadata is permanent destination
class information; it is never presented as a currently live destination.

## Remaining operational limitation

Public killmail coverage is incomplete (the current real report displays its
coverage ratio and absence limitation). Consequently the API provides
evidence-based candidates, not certainty of presence or absence. Historical
residency appears when the later history workflow writes records; an empty
history is reported as an empty list rather than invented from raw combat.

