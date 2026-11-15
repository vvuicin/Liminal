# Permanent evidence and historical recalculation

## Intent

Residency and eviction thresholds will change as real wormhole examples expose false positives and misses. A rule change must be able to recalculate corporation and character residency, departures, and eviction conclusions from the original public evidence. The app should retain the last verified results while the replacement is built.

## Approaches

1. **Retain normalized J-space combat events and participants permanently (chosen).** Keep the existing deduplicated `killmails` and `killmail_participants` rows, while pruning bulky `raw_json` after its short retention period. Preserve a permanent completed-archive ledger. Recompute daily aggregates and all derived results from those facts. This retains the participant relationships used by the current resident-conflict filter and allows new scoring features that can be derived from existing event fields. Storage grows with history; the imported year in staging currently holds about 539,000 killmails and 2.4 million participant rows, with roughly 1.1 GB in those partition trees before raw payload pruning.
2. Retain only daily corporation and character summaries. This uses less space, but loses the event-level relationships used by the current conflict filter. It would force another archive download whenever a rule needs an omitted fact.
3. Discard combat facts and re-download EVE Ref for every rules change. This minimizes local storage, but makes tuning slow and dependent on archives remaining available.

## Goals and constraints

- This is a deliberate product-spec change. `EVE_INTEL_SPEC.md` and `AGENTS.md` currently require bounded combat storage and 90-day partition cleanup. Amend both in the implementation so they describe permanent normalized J-space replay facts, short-lived raw JSON, measured linear disk growth, and an operator disk-capacity check. The user's explicit request for tunable historical replay supersedes the older bounded-storage rule.
- A parameter change automatically starts a historical rebuild. An algorithm change uses an explicit algorithm-version bump so its results are also rebuilt.
- The source record is public J-space evidence only. Deduplication by killmail ID and occurrence time remains intact. No private Follow data enters public history.
- Keep normalized event and participant facts without a fixed expiry. Keep daily completed EVE Ref archive status without expiry, including unavailable dates as uncovered until they are actually imported. Continue to prune `raw_json` after 14 days. Retain current 90-day search and report windows unless a separate product change widens them.
- Initial installation keeps the setup screen until its first verified history is ready. Later rebuilds leave the previous verified results searchable with an “Updating history” status; no API response mixes old and new rules.
- A missing EVE Ref date never counts as a quiet day. Only completed archives support absence conclusions. A structure loss cannot by itself establish eviction; the qualifying resident, Tier 1 or Tier 2 structure loss, and covered post-loss inactivity must all be present.
- Rebuilds must resume after interruption, avoid duplicate derived facts, and leave the previous active result intact on failure. Main and user data are never reset to tune rules.

## Data and rebuild flow

1. **Evidence migration and retention.** Change maintenance so the normalized `killmails` and `killmail_participants` partitions are not dropped. Preserve completed `archive_import_runs` and missing-day status; do not delete historical coverage needed for replay. Daily aggregate partitions can be rebuilt from events; they may be kept for speed or regenerated into a working set. Record a stable input schema version and source provenance. On an existing database, audit the earliest retained fact and archive ledger. Reimport missing archive days from EVE Ref before claiming full replay coverage; if a source day is unavailable, mark the affected interval incomplete instead of inventing quiet activity. Keep backups and provide an explicit disk-use estimate before migration.
2. **Rule and input identity.** Build a `ruleset_id` from canonical corporation, character, eviction, and departure parameter values plus explicit algorithm versions. Store the exact parameters and version with each run. Compare the active ID at startup and on worker startup; a changed ID queues one rebuild. Track reference/type-classification revisions separately: if a classification or system eligibility change alters a scored fact or structure tier, mark affected days dirty and rebuild from their earliest affected date. A new deployment with unchanged rule and input identities does not rebuild unnecessarily.
3. **Consistent replay.** Take a fixed evidence cutoff and lock the rebuild. From the earliest retained complete day, regenerate the daily activity and coverage inputs needed by the scoring engine, then process dated checkpoints in order. Use the existing weekly checkpoint cadence for the first implementation; dates between checkpoints are observation-bounded approximations, not known move-in/move-out dates. Correlate each qualifying structure loss against residency evidence available at or before that loss, never against a later/current score snapshot. Assess eviction using only evidence through the checkpoint. Rebuild corporation and character observations, residency intervals, departures, structure correlations, event grouping, and assessments for the candidate ruleset. Partial 90-day scoring and 60-day pre-loss windows at the left edge remain explicitly uncertain.
4. **Versioned output and switch.** Store the candidate results separately by `ruleset_id`, including correlations and eviction events, while the active ruleset continues to receive daily updates. Record an evidence-change watermark or dirty-day ledger for late R2Z2 events, newly completed archives, gap fills, and reference reclassification. Before activation, replay every changed day and its affected scoring/eviction windows through a short ingestion handoff lock; do not rely only on newly completed archive dates. Verify input coverage, chronological intervals, no duplicate links, and representative resident/eviction cases. Switch a single active-ruleset pointer in one database transaction. APIs filter all current and historical derived records by that pointer. Retain the previous derived ruleset for immediate rollback; raw evidence remains permanent.
5. **Recovery and operations.** Persist phases, counts, last completed checkpoint, error, and active/candidate IDs. Restart resumes the candidate run without deleting the active view. Show rebuild progress and failure in the UI and operator documentation. A failed rebuild does not promote partial results. A completed run is idempotent. Provide an operator command to rebuild the active ruleset deliberately after correcting source data, even when its parameters did not change.

## Anti-goals and limitations

- Do not equate archive presence with complete knowledge of every encounter: public killmail evidence can still be incomplete.
- Do not treat a date missing from EVE Ref as covered or fill it with R2Z2 silence.
- Retained normalized fields support parameter tuning and new formulas over those fields. If a future rule needs a field not stored in the normalized facts, reimport the relevant EVE Ref archives and extend the evidence schema before rebuilding.
- Disk usage grows with each year of retained J-space events. Expose measured usage in operations docs; do not silently discard replay evidence.

## Acceptance checks

- Change one scoring threshold and one eviction threshold in separate tests. Each change starts a new candidate rebuild, alters only its expected derived results, and leaves the active API output unchanged until promotion.
- A completed archive with zero local kills counts as covered for absence; a missing archive does not. A gap does not stop processing later archives.
- A structure loss is correlated only with the resident evidenced at the loss time. Tier 3 loss alone never yields `likely_evicted`.
- If corporation A leaves a system and corporation B arrives later, a structure loss during A's tenure is never attributed using B's later score. A reference/type-classification correction also triggers an affected historical replay.
- Late R2Z2 events for a previously completed archive day and a subsequently filled archive gap are included before candidate promotion.
- Interrupt and resume a rebuild; verify no duplicate observations, history intervals, or eviction links and an unchanged active view during recovery.
- After promotion, system, corporation, and character lookups all read the same ruleset. Rollback restores the prior result without re-downloading archives.
- Run retention past 90 and 180 days in a disposable database; retained event/participant facts and archive coverage still reproduce the same historical result.
