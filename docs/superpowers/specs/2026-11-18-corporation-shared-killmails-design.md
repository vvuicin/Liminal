# Corporation shared killmails

## Intent

Help someone viewing a corporation report see which other corporations it most often fights alongside in public J-space combat. This is observed co-participation, not a claim of friendship, diplomacy, or residency.

## Proposed experience

Add a separate **Fought alongside** section below Top pilots and Top ships and before the corporation activity timeline. It uses the same ranked, scrollable list style, with at most ten rows. Each row shows rank, corporation logo and name linked to its Liminal report, the last shared killmail date, and a **shared killmails** count. The heading states **Last 90 days · Public J-space**. Show a clear empty state when there are no qualifying pairs. Corporations in the viewed corporation's alliance remain eligible.

## Counting rule

Count a distinct retained killmail once for a pair when both different player corporations have at least one participant with role `attacker` or `final_blow` on that killmail. Attribute each participant to its corporation at the event, as the existing Top pilots and Top ships rankings do. Multiple pilots from either corporation do not increase the pair's count. Exclude the viewed corporation itself and NPC corporations. Rank by shared killmails descending, then most recent shared killmail descending, then corporation ID for stable ties. The 90-day cutoff and observation time match the existing activity profile. Do not infer shared losses: a killmail has one victim, so the losing side cannot be paired directly from one killmail.

This list describes co-appearance on public killmails. It cannot establish that the corporations intentionally flew together, and missing public killmails can change rankings.

## Approach

**Chosen:** Query the retained killmail participants for the viewed corporation's 90-day window when loading the corporation report, deduplicate by killmail and corporation pair, and return the top ten alongside the existing activity profile. This keeps the count tied to source events and allows corrected archives to update the result. Verify query performance against the populated database and add an appropriate index only if measurement shows it is needed.

**Alternative considered:** Maintain a separate pair-count table during ingestion or daily aggregation. This could reduce report query time but introduces more update and correction logic. Use it only if the direct query cannot meet acceptable response time.

## Scope and verification

This is a corporation report display and API change. It does not affect scoring, residency history, or other reports. Verify distinct counting with multiple same-corporation pilots, `attacker` plus `final_blow`, same-alliance pairs, NPC and victim exclusion, event-time corporation IDs, tie ordering, and the 90-day boundary. Check the API response, list and empty state in the frontend, and query timing on real retained data. Update `SPEC.md` with the shipped behavior.
