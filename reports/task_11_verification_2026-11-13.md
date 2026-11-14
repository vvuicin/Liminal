# Task 11 verification — residency ground-truth CLI

## Verdict

Task 11 is complete. The project now has a read-only, evidence-first CLI for
running the pure corporation residency scorer against imported public J-space
daily aggregates. It writes neither `corp_residency_scores` nor
`residency_history`, makes no ESI request, and cannot access `private_follow`.

## CLI

```sh
python -m app.cli.verify_residency \
  --system J231710 --as-of 2026-11-13 --limit 5
```

The command accepts repeated `--system` values, optional `--corporation-id`
for an exact public candidate, an explicit `--as-of` clock, a versioned
`--window-days` override, and `--limit`. Output includes system eligibility,
source coverage, configuration version, ranked disposition/score/confidence,
observed aggregate facts, feature contributions, and the public-combat
limitation. It deliberately prints no pilot lists, raw payloads, Follow data,
or private identity data.

## Real public-data verification

The local data window was extended through the existing idempotent EVE Ref
path from 2026-10-14 through 2026-11-11, then all corresponding daily
aggregates were recomputed. The result contains 44,020 J-space killmails over
2026-10-14 through 2026-11-13 and 29 completed archive-import ledger days.

The following public, data-derived cases were evaluated with
`corp-residency-v1` as of 2026-11-13. Corporation IDs are public EVE IDs; no
character names or private data are included.

| Case | CLI observation | Result |
|---|---|---|
| Sustained candidate | `J231710`, corp `98632141`: 6 active days across 4 weeks, 49 losses, 16 utility losses, 0.60 concentration | Ranked #1 as `resident_candidate`, score 53.83 |
| Roaming hunter | `J104517`, corp `98330748`: active in 82 systems, one local active day, 25 kills, zero local losses | `visitor`, score 0.00; single-day offensive-only guard fired |
| Quiet farm/utility | `J121959`, corp `98798125`: 2 local days, 84 losses, 41 utility losses, 0.03 concentration | `low_confidence_candidate`, score 20.00; utility-loss floor surfaced it without granting resident status |
| Thera | `Thera`: non-anchorable, NPC-station-backed, resident eligible; top corp `98551468` had 22 days across 5 weeks | `resident_candidate`, score 66.67; anchorability did not suppress scoring |
| Shattered/C13 guard | `Azdaja Redoubt`: residency inference disabled | all shown candidates `ineligible_system`, score 0.00 |

These are behavioral ground-truth checks against real public observations, not
claims of certain residency. The system owner may later supply independently
known resident examples for calibration after Task 13, as called out in the
implementation guide.

## Automated verification

- CLI formatting/configuration unit tests plus scorer tests: 12 passed.
- Clean PostgreSQL integration test proves the loader reads aggregate facts,
  preserves Thera eligibility, and does not write `corp_residency_scores`.
- Full clean PostgreSQL suite: 46 passed.
- Ruff: passed.
- Expanded-window SQL reconciliation: zero missing/unexpected corporation
  system/day groups, zero exact-pilot-array mismatches, zero NPC-corporation
  aggregate rows, and zero stale structure-loss facts.

## Scope boundary

Task 12 owns persistence of score snapshots/history and the System Intelligence
API. This task creates only the explainable verification CLI and records its
real-data evidence.
