# Residency v12 calibration record

User-supplied expectations from the design discussion, evaluated against public source facts on 2026-11-16. These are calibration examples, not a held-out accuracy estimate or scoring overrides.

## Results

The read-only evaluator passed all 23 dated assertions in `backend/tests/fixtures/residency_calibration_2026_11_16.json`.

| System | Assertions | Covered behavior |
| --- | ---: | --- |
| J211908 | 8 | Small persistent groups, sporadic residents, newcomer establishment, departures, K162'S September departure and current return |
| J105433 | 5 | EVE University departure despite isolated returns; active, holding and sporadic residents; repeated hunter exclusion |
| J124109 | 2 | Genghis Khan eviction and Black Hole Drifters residency |
| J214854 | 1 | Recent losses remain Potentially Evicted |
| J231710 | 3 | Nevermore, Atlantis and Oskold assessed individually; holding attribution; insufficient post-loss duration |
| J113059 | 3 | Previous establishment plus associated homes; Failure is an Option; attacker staging excluded |
| J141043 | 1 | Shadow Moses Holding infrastructure residency without combat persistence |

Source archives: 365 completed entries from 2025-11-13 to 2026-11-13. Positive live events are also available through the requested observation date. Historical assertions use only facts dated on or before their observation date.

## Verification

- Backend: 171 tests passed on clean isolated PostgreSQL; additional focused reruns verified fixes after review.
- New behavior: 23 pure engine contracts plus PostgreSQL projection/report tests, including historical immutability, sparse continuation, holding recovery, staging exclusions and infill bridges.
- Frontend: 33 tests passed; TypeScript/Vite build passed.
- Worker: 4 tests passed.
- Independent review completed; consequential findings reproduced and corrected with failing-then-passing tests.
- Full retained-year read-only timing: 2,604 systems and 228,947 corporation/system pairs, 52.53s before event/anchor indexing and 14.21s afterward. This is an observed local timing, not a guaranteed runtime.

## Tuning

Use `python -m app.cli.evaluate_residency --assertions tests/fixtures/residency_calibration_2026_11_16.json`. Pass `--config FILE` to merge candidate JSON parameters without altering public conclusions. Tune against both corrected and newly broken assertions. Add independently confirmed Potential Residents, additional farmholes and unseen hostile campaigns before claiming broad accuracy. Pilot count has zero classification weight. Campaign timing remains provisional at 30-day lookback, 14-day quiet gap and 90-day span.

The active projection is switched only after the existing source-revision/coverage checks succeed. Pre-rollout recovery backup: `/private/tmp/liminal-pre-residency-v12-20261116.dump`; one previous completed projection is retained for rollback.

## Deployment result

Promoted `history-f10277b2f52b1023` after 53 checkpoints. Previous projection `history-90307eb290ee47d5` remains the rollback target. A live-date refresh materialized 3,816 corporation/system conclusions through 2026-11-16. All 22 current expectations passed through the published HTTP API across seven systems; K162'S earlier departure is also preserved in published history. All normal services have resumed. Implementation commit: `59c274f`.
