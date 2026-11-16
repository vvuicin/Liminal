# Corporation residency episodes — approved design

Approved in chat on 2026-11-16. This is the intended change; SPEC.md remains the authority for deployed behavior.

## Intent and constraints

Use the rolling archive year to infer per-corporation/system residential episodes. Occupancy comprises Resident and Potential Resident; past episodes are Likely moved out or Evicted. Potentially evicted annotates unresolved occupancy. Preserve public J-space boundaries, Thera eligibility, NPC exclusion, Follow isolation, provenance, missing-archive uncertainty, reproducible rulesets and atomic promotion. Character scoring remains separate.

## Approaches

A weighted activity score is compact but obscures persistence, departure and return. The selected approach is chronological explicit rules, with diagnostic measurements rather than pilot-count weighting. Existing ingestion, facts, reports and replay are reused.

## Decisions

- Potential: 3 direct active days / 3 distinct weeks / 14-day span in 90 days. Resident: 6 days / 4 weeks / 28-day span. Quiet weeks are allowed. Unique pilot count has zero classification weight.
- Continuation requires 2 active days in 30 days spanning 7 days; only a supporting actual event advances the evidence clock. Resident through day 60, stale Potential through day 89, departure from day 90 with >=90% completed archive coverage of the entire gap.
- Infer episodes chronologically over retained facts. Returns create new episodes; later information must not leak into earlier determinations. Preserve real activity, supporting evidence, evaluation and departure-detection dates separately.
- Home-capable ownership can establish historical infrastructure residency without combat thresholds when multiple homes or local supporting evidence distinguish it from attacker staging. An isolated ambiguous structure remains possible-past evidence.
- Same-system existing residents can be associated with holding losses; shared opponents and event-time alliance evidence strengthen that association. Former residents need renewed operation involvement or direct ownership. Do not revive every former resident or propagate one corporation's recovery to others.
- Campaigns include infill/timer combat before losses. Builder defaults: 30-day lookback, 14-day related-event quiet gap, 90-day maximum campaign span. These are adjustable, provisional defaults. Home losses extend assessment; POCO/modules do not.
- Prior establishment plus an associated home loss renews residency at the loss date and starts Potentially evicted assessment. Departure requires 90 calendar days after the latest home loss and latest supporting occupancy evidence, sufficient archives, and no re-establishment. Never interpret a silent holding baseline as evidence of maintenance.
- Visitor evidence: >=10 opposing killmails on >=3 days and >=80% opposing participation. Use established opponents at event time, exclude own-home destruction and protect prior defenders from incoming residents. Count unique events, not participants.
- Every label records metrics, rules, relevant events, attribution strength and configuration. Confidence is evidence strength, not a calibrated probability.

## Validation and delivery

Use synthetic boundary/regression tests and dated named examples supplied in chat. Add read-only evaluation against source facts without altering active scores. Candidate replay remains isolated and source-revision checked; changes ship behind the existing active ruleset pointer. Implementation must expose Potentially evicted and preserve old projection availability. No entity-specific exceptions. Builder chooses focused modules and additive persistence using existing JSON evidence where sufficient.
