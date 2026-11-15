# Rolling one-year history and replay during tuning

## Intent

The tool maintains a clear, evidence-based picture of the newest 365 **available** EVE Ref archive days, refreshed by daily EVE Ref catch-up and live zKill/R2Z2 events. As a new completed archive day enters, the oldest completed archive day leaves the logical source window. Residency observations, resident intervals, and eviction conclusions outside that window also expire. A year from now, today's imported evidence and conclusions have aged out. If a resident was already established at the boundary, show “resident for at least a year” rather than retaining an older start date.

During algorithm tuning, scoring and eviction parameters will change. Keep enough source detail for the rolling year to rebuild that year without downloading all archives again. After the algorithm is validated, the extra long-lived event detail can return to short rolling retention; daily aggregates and the derived one-year picture continue to update.

## Approaches

1. **One-year replay window during tuning (chosen).** Retain deduplicated J-space `killmails` and `killmail_participants`, daily aggregates, and archive coverage for the rolling 365 available archive days. Keep `raw_json` for only 14 days. Recompute candidate history from those facts when rules change. The current conflict filter needs participant-level relationships, so daily totals alone are insufficient for tuning.
2. Keep event facts indefinitely. This would make older history replayable, but conflicts with the desired one-year picture and bounded storage.
3. Drop event detail after each build and download 365 archives after every rules change. This saves space but slows tuning and depends on EVE Ref availability.

## Rules and data lifecycle

- Public J-space only, deduplicated by `(killmail_id, occurred_at)`; no private Follow data or per-entity ESI ingestion calls.
- The 365 archive count means 365 **completed available** EVE Ref dates, not necessarily 365 consecutive calendar dates. An unavailable date remains uncovered and can extend the calendar span. zKill adds positive evidence but cannot establish a quiet day.
- While tuning: retain normalized combat and participant facts through the oldest of those 365 completed dates. Keep daily aggregates and archive completion/coverage for that span. Prune `raw_json` after 14 days.
- After tuning: keep detailed combat facts needed by the live/current conflict filter for 90 days; keep daily aggregates and completed archive coverage for the rolling 365 available dates. The one-year derived picture remains the same. A future full rule rebuild would require reimporting older EVE Ref event detail.
- Daily import updates the affected day, scores, eviction assessments, and historical records. The entry of a new completed archive day moves the logical cutoff forward; retention removes source and derived records older than it. Monthly partitions may hold a few extra physical days until their month expires, but APIs never expose conclusions outside the logical window.
- Current scoring may still use a 90-day trailing window. “One-year picture” means searchable historical residency/eviction results within the rolling year, not a one-year current-resident score.
- A resident episode crossing the left boundary is clipped to the cutoff and labeled left-censored. Its original start date is not retained in the public result. Ended episodes and eviction events entirely before the cutoff are removed. Keep no permanent summary of an old eviction.

## Rule-change rebuild

1. Derive a `ruleset_id` from corporation, character, eviction, and departure parameters plus explicit algorithm versions. A parameter change queues one candidate rebuild. Reference/type-classification corrections mark affected dates dirty.
2. Rebuild only the rolling source window, in chronological order, using a fixed cutoff and consistent input snapshot. Correlate structure losses against residency evidence available at or before the loss, never against a later/current score. Use completed archive coverage for inactivity. Initial/bootstrap checkpoints may be weekly; daily updates continue afterward. Dates between checkpoints are estimates, not known move dates.
3. Store candidate scores, observations, residency intervals, structure correlations, and eviction results under one ruleset identity. Keep the last verified result searchable with an “Updating history” notice. Track late R2Z2 events, filled gaps, and reference changes during the rebuild; replay affected dates before promotion. Switch one active-ruleset pointer transactionally after verification. Failure leaves the previous view intact; restart resumes the candidate.
4. Once tuning ends, disable extended combat retention only after a verified active history exists. This is an operator decision, not an automatic time-based switch. Future parameter changes after that point can trigger a fresh 365-archive reimport before replay.

## Acceptance checks

- An initial import selects 365 completed available archives; a missing day is uncovered and does not stop later dates. The browser remains gated until the first build is verified.
- A new completed day enters, the oldest completed day leaves the logical picture, and old observations, ended episodes, and eviction conclusions disappear. An ongoing episode crossing the cutoff becomes “at least a year.”
- Tuning-mode retention keeps normalized combat/participant facts within the rolling archive window and prunes raw JSON after 14 days. Final-mode retention keeps only the 90-day combat detail but preserves one-year daily aggregates and history.
- A changed scoring or eviction threshold rebuilds candidate results while the active result stays unchanged. Late events are included before promotion. Restart does not duplicate data.
- An old structure loss is not attributed to a later resident; Tier 3 loss alone cannot produce `likely_evicted`. Only covered inactivity supports departure.
- A year after initial setup, no initial source fact or derived conclusion outside the current rolling window remains, including in the public APIs.

## Constraints and operational notes

`EVE_INTEL_SPEC.md` and `AGENTS.md` currently state 90-day combat and 180-day aggregate retention. The user's one-year historical picture changes the aggregate/coverage and derived-history windows to the newest 365 completed archive days. Extended participant-level combat retention during tuning is temporary. Document this exception and the measured disk use in both sources. On the current staging year, the imported combat partitions use about 1.1 GB before raw payload pruning; monitor growth during tuning. No source archive or public killmail set proves complete player activity, so all residency and eviction labels remain likely, with coverage and limitations shown.
