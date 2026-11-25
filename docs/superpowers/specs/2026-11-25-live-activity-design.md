# Live activity page — design for review

## Intent

Give a quick picture of where public J-space combat has happened in the last hour. The page is a way to browse recent killmails by system, not a claim that a fight is still underway.

## User-visible behavior

- A **Live** link in the ready application's header opens a dedicated page. The page uses the existing app navigation and links each system name to its system report.
- Include a system when Liminal has **at least 10 distinct public killmails whose event times fall within the previous 60 minutes**. There is no team, alliance, or reciprocal-loss requirement.
- List qualifying systems by most recent killmail time, newest first. Each system shows its name, killmail count for the hour, and age of the latest killmail. Expanding a system shows its killmails, newest first, with the existing Recent activity killmail card design. A system with 17 qualifying kills shows all 17; if a large burst needs pagination, the total remains exact and older cards can be loaded on demand.
- Show the window and the time of the last successful page refresh. Refresh automatically while visible and on return to the tab, following the existing ten-second feed pattern. On refresh failure, retain the last successful view and identify it as stale. Show an explicit empty state when no system reaches 10.
- Use “recent public killmails” language near the page heading. Event time determines the one-hour window; publication can lag, so a displayed event does not establish that combat is still happening.

## Approach

**Selected: direct read-only query.** A new public API route reads the existing partitioned `killmails` table over the server's rolling 60-minute UTC window, groups by `solar_system_id`, filters at 10, and loads the matching killmail previews using the current victim/final-blow display fields. It returns an `as_of` timestamp, exact per-system counts and latest kill times, and the cards (with pagination only if required for a large result). The browser uses that route for the Live page and reuses the current killmail card component. No ingestion, residency algorithm, or data model change is intended. Query performance should be measured on the local database before adding an index.

**Alternative considered: ingestion-maintained rolling summary.** This would reduce repeated read cost but add write-side state and expiry rules, including late publications. Use it only if measurement shows the direct query is too costly.

## Boundaries and verification

- Use only public J-space killmails already accepted by Liminal. Do not use private Follow data or infer residency from this page.
- Preserve the existing setup gate: the page appears once the application is ready.
- Verify the 10-kill boundary, exact 60-minute cutoff, duplicate prevention, event-time ordering, late publication, empty and failed-refresh states, in-app navigation, and narrow-screen layout. Update `SPEC.md` when the behavior is implemented and verified.
