# Task 13 verification — System Search screen

## Verdict

**Task 13 is complete.** The local web System Search is running at
`http://localhost:3000` and is ready for hands-on testing.

## Delivered experience

- A dark, evidence-first tactical System Search page accepts a six-digit
  J-system or `Thera`, with example searches and clear malformed/unknown/error
  states.
- The report separates likely residents, lower-confidence candidates, and
  visitors. Each visible candidate shows confidence, observed days/weeks,
  distinct pilots, local utility losses, concentration, and score.
- It shows permanent system metadata, static destination classes, anchoring or
  NPC-station state, public structure-loss fact count, historical occupancy,
  source coverage, score snapshot time, and plain-language limitations.
- It explicitly warns on thin coverage and suppresses resident conclusions for
  residency-ineligible shattered/C13 systems. Thera is displayed as an
  NPC-station system with residency inference available.
- The Vite same-origin `/api` proxy talks to the local FastAPI service; no ESI,
  private Follow data, or non-J-space report is involved.

## Proven payload hardening

Real Thera data initially contained 611 total ranked score rows. Returning all
of them made the public response unnecessarily large for the UI. The report
API now bounds each ranked disposition to 24 records before serialization;
the UI then shows the top 12 residents, top 8 lower-confidence candidates,
and top 12 visitors with their visible count. The real Thera response is now
63,066 bytes (19 residents, 24 lower-confidence candidates, 24 visitors),
instead of sending every raw-ranked row.

## Verification

- `npm run build`: passed (`tsc --noEmit` plus Vite production build).
- Backend Ruff check: passed after the bounded-report adjustment.
- Clean PostgreSQL System API/materialization regression tests: `2 passed`.
- Browser-tested against real imported public data:
  - `J231710` displayed two likely residents, visitor separation, permanent
    static classes, and the limited-coverage warning.
  - `Thera` displayed its NPC-station/resident-eligible state, resident
    evidence, visitors, historical occupancy, and freshness details.
- Local frontend and backend services were rebuilt and restarted; frontend
  readiness returned successfully.

No eviction interface, character search, Follow mode, or other later roadmap
work was started.
