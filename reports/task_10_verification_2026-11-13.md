# Task 10 verification — corporation residency scoring

## Verdict

Task 10 is complete. The corporation residency scorer is pure, deterministic,
versioned, and explainable. No CLI, API, UI, character scoring, eviction
inference, ESI call, or database score/history write was added; those remain
separate guide tasks.

## Implementation

- `app.residency.scoring` accepts only daily aggregate values, explicit system
  eligibility, coverage, an optional injected `as_of` date, and configuration.
  It performs no database or network I/O.
- The checked-in `app/residency/default_config.json` contains the versioned
  `corp-residency-v1` parameters (90-day window, two-week minimum persistence,
  concentration and confidence thresholds). Callers may inject another frozen
  config for versioned recomputation.
- Scores return a disposition, score, confidence, system-concentration ratio,
  configuration version, feature contributions, observed activity, and
  coverage limitations. They do not claim that missing combat is proof of
  absence.
- Residency candidates require multi-week persistence, sufficient score, and
  system concentration. Raw kill count has no positive weight; a one- or
  two-day offensive-only attacker receives a zero visitor score.
- Utility, pod, ratting, structure, defensive-loss, and recurring-pilot
  signals contribute explainably. A quiet farm system with a small number of
  utility losses can be a low-confidence candidate rather than being hidden.
- NPC corporations are excluded with a zero score. Shattered/C13 systems with
  `residency_inference_allowed = false` are excluded with a zero score. Thera
  remains eligible when it has NPC stations despite being non-anchorable.

## Tests and checks

Focused unit coverage (`9 passed`) includes:

1. sustained multi-week resident;
2. one-day 100-kill roaming hunter;
3. quiet utility/ratting-loss farm candidate;
4. NPC-corporation exclusion;
5. resident-eligible Thera;
6. residency-ineligible shattered system;
7. deterministic ranking and concentration damping;
8. versioned default configuration;
9. explicit `as_of` windowing.

Full clean PostgreSQL gate:

```sh
alembic upgrade head
TEST_DATABASE_URL=postgresql://liminal:liminal@db:5432/liminal_task10_test \
  python -m pytest -q
ruff check app tests
```

Results: `42 passed` and Ruff passed, with no test warnings.

## Next task boundary

Task 11 owns the real-data ground-truth CLI and the empirical checks against
known resident, roaming, farm, Thera, and shattered systems. This task does
not create that CLI or persist `corp_residency_scores`/`residency_history`;
the scorer is intentionally ready for that controlled wiring step.
