# SDD ledger — plan: docs/superpowers/plans/2026-11-16-residency-episodes.md

Execution authorized by user: "I aprove. Let's execute". Native execution on codex/residency-episodes-v12.

Ruling: use a feature branch in the existing clean checkout — avoid an extra worktree/approval loop; active runtime is changed only after verification.
Ruling: execute the plan without another approval handoff — user explicitly approved the design and execution.
Pre-flight: Task 1 pure assessments feed Task 2 projection; Task 3 uses the existing report evidence envelope. Legacy scorer remains available for explicitly legacy callers. New service path uses a separate versioned config.
Baseline environment: host Python 3.15 cannot import the cached Python 3.9 psycopg extension. Use a disposable Python 3.12 Docker test image instead.

Task 1: complete — pure engine plus 23 behavioral tests, observed RED→GREEN. Covers persistence, short return, stable detection dates, historical eviction immutability, missing archives, staging, incumbent protection and infill bridges.
Task 2: complete — SELECT-only shared evaluator and versioned projection; real PostgreSQL checks cover idempotence, individual holding campaigns, correct ownership and API compatibility. All 23 supplied dated expectations pass against live facts read-only. No hard-coded entity exceptions.
Task 3: implementation complete; rollout in progress. Full clean PostgreSQL backend suite: 171 passed. Frontend: 33 passed and build passed. Worker: 4 passed. Python lint passed after import normalization.
Independent review: engine_review reviewed pure engine and whole integration. All consequential findings reproduced RED→GREEN: continuation versus re-establishment; later returns rewriting eviction; later archive gaps merging closed episodes; stable detection dates; holding continuation; stale Potential visibility; incumbent home protection; infill campaign continuity.
Ruling: parameter defaults for campaign timing remain provisional (30-day lookback, 14-day gap, 90-day cap) — user delegated calibration — unseen campaigns may require adjustment.
Ruling: preserve legacy active service path until the new fingerprint is promoted — prevent configuration changes from partially rewriting active results — a legacy view remains visible during replay.
Ruling: use event/anchor indexes and a single v12 pass per replay checkpoint — whole-year read-only evaluation improved from 52.53s to 14.21s for 2,604 systems / 228,947 corporation-system pairs — no classification change.
Ruling: project conclusions rather than every unclassified visitor — raw facts and read-only diagnostics retain all candidates — visitors remain visible through public combat, without bloating history projections.
Pre-rollout database backup: /private/tmp/liminal-pre-residency-v12-20261116.dump (115MB). Old history/score workers stopped temporarily; live ingestion and search remain running. New candidate: history-f10277b2f52b1023; previous active: history-90307eb290ee47d5.
