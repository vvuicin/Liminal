# Liminal — project specification

This is the single project document for understanding, operating, and extending Liminal. It describes the chronological corporation residency rebuild (2026-11-16). When code and this document disagree, inspect the code and tests, then update this document with the verified behavior. AGENTS.md directs agents here.

## 1. Purpose and boundaries

Liminal turns **public EVE Online wormhole combat** into explainable, uncertain intelligence about likely residents, historical residency, and structure-loss-related evictions. The public database is a rolling picture of the newest **365 completed, available EVE Ref archive days**, which may span more than 365 calendar days when an archive date is missing. Individual residency scores use a 90-day activity window at each observation date. The system does not claim to know every resident or every departure: public killmails are incomplete, and a quiet day is meaningful for departure assessment only when EVE Ref coverage exists for that day.

Hard boundaries:

- Accept only combat in the 33 J-space regions (11000001–11000033). The killmails table has a foreign key to the SDE-derived wormhole_systems table. Never analyze k-space, Pochven, or Abyssal combat.
- Thera (system ID 31000005) has NPC stations and may have activity-based residents even though player structures cannot be anchored there. Shattered systems without that exception must not acquire permanent residents from combat alone.
- Exclude NPC corporations (ID below 2,000,000) from corporation activity and residency. Their characters can still have direct character evidence.
- Keep observations, daily features, scores, and conclusions separate. Expose provenance, coverage, confidence, and limitations. A structure killmail is a fact, not proof of eviction or occupancy.
- Never use private ESI structure inventories or discover hidden structures. Never feed authorized Follow locations into public scores or reports. The private_follow schema is reserved for future private features and is not queried by public routes.
- Use bulk ESI name lookup after ingestion; never make individual ESI lookups on the killmail ingestion path. Do not use RedisQ, CREST, XML, or removed ESI search endpoints.

## 2. What is implemented

The running application provides:

- First-run setup with an immediately available progress page. The packaged CCP-derived minimum and complete Anoik v11 static reference import locally before the 365 archive and historical materialization jobs; a live CCP/Anoik download is not needed to begin. Search remains hidden until history is ready.
- A System Search page for a six-digit J-system, Thera, J1226-0, or a named Drifter system. Anoik aliases also resolve by system ID. It shows system metadata and local reference details, an exact CCP-derived mini system map when positioned celestial data is available, a weekly corporation activity timeline bounded by the earliest and latest completed archive dates in the database and ordered by total observed active days, an Occupancy section with Resident and Potential Resident labels, recorded former residents, possible past residents from home-capable structure losses, all public kills from the previous 24 hours, public structure-loss killmails, coverage, and limitations. Eviction inferences remain available as corporation status labels rather than a separate report section.
- Read-only API history by corporation ID and character ID, with separate corporation/system and character/system evidence. The web UI does **not** yet offer corporation or character search pages.
- Resumable EVE Ref foundation import, sequential zKillboard R2Z2 live polling, daily EVE Ref catch-up, automatic maintenance, batch name resolution, and candidate history replay after rule changes.
- A versioned public historical projection with an active pointer. Later rebuilds keep the last completed API projection available; the browser shows the history-update loading screen until replay completes. One previous projection is kept for rollback.

The full Character Search experience, mobility/operating-profile UI, EVE SSO, and live private Follow mode described in earlier planning are **not implemented**. Database tables for some of those features exist, but table existence is not a working feature. Do not describe them as available to users.

## 3. Repository and runtime architecture

| Location | Responsibility |
| --- | --- |
| backend/app/main.py and backend/app/api/routes/ | FastAPI application and public read-only routes. |
| backend/app/bootstrap/ and backend/app/importers/ | CCP/Anoik reference bootstrap, EVE Ref and R2Z2 ingestion, SDE type classification. |
| backend/app/reference_data/ and backend/app/cli/refresh_reference.py | Hash-verified packaged Anoik and minimum CCP snapshots, complete local catalog import, system reference report, and safe background source checks. |
| backend/app/activity/, residency/, evictions/, history/ | Daily evidence, deterministic scoring, structure correlation, historical episodes, replay, pruning. |
| backend/app/identity/ and esi/ | Asynchronous bulk name resolution and ESI error-budget handling. |
| backend/app/maintenance/ and observability/ | Monthly partitions, retention, ingestion counters, operational snapshots. |
| backend/app/cli/ | Operator commands used by Docker services and manual verification. |
| backend/migrations/versions/ | Alembic PostgreSQL migrations; 0022_recent_kill_values is the current migration head. |
| worker/app/live.py and worker/app/main.py | Independent six-second R2Z2 polling and the UTC scheduler for catch-up, maintenance, and current-score refresh. |
| frontend/src/App.tsx, styles.css, vite.config.ts | React/TypeScript System Search and setup UI; Vite proxies /api to the backend. |
| docker-compose.yml, docker-compose.dev.yml | Portable service graph and optional live-code development override. |
| backend/tests/, frontend/tests/, worker/tests/ | Unit, integration, and UI checks; database tests require real PostgreSQL. |
| scripts/probe_sources.py and tests/fixtures/source_contracts/ | Read-only source probes and sanitized response-shape fixtures, never production combat evidence. |

Docker Compose services are db (PostgreSQL 16), backend (FastAPI on 8000), frontend (Vite on 3000), bootstrap (one-shot migration and reference setup), foundation (one-shot 365-day build), names (continuous ESI resolution), live (continuous R2Z2 polling), history (ruleset watcher), and worker (daily scheduler). The browser and API start while setup is in progress. bootstrap must complete before foundation, names, and live. The live service ingests R2Z2 events during the historical build independently of long-running daily jobs. The history watcher and daily worker start after foundation completes successfully. Docker uses a persistent named PostgreSQL volume. A volume is not a backup.

For a portable installation, from the project root:

~~~sh
docker compose up --build
~~~

Open http://localhost:3000 immediately; the page changes from setup progress to System Search when the foundation is complete. To run against files in the local checkout during development:

~~~sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
~~~

The dev override bind-mounts backend and frontend code and enables backend reload. The worker receives changed code on restart. The default ports and credentials are in .env.example; copy it to .env to override them. Within Docker, DATABASE_URL points at db:5432. A host-side command normally uses localhost:5432 instead. Do not commit credentials or assume the example password is suitable beyond local development.

## 4. Sources, normalization, and first build

1. bootstrap applies Alembic migrations and verifies the hashes of two packaged assets: the complete Anoik v11 static snapshot and a compact CCP SDE build 3693310 derivative with 2,604 J-space systems and 53,925 type classifications. It validates shared system IDs, region/constellation IDs, class/effect/type references, static codes, and celestial array shape before importing in one transaction. A new installation can start its EVE Ref build while both Anoik and CCP HTTP are unavailable. Existing installations get a one-time local Anoik backfill without rerunning the 365-day foundation. The CCP baseline remains authoritative for system identity, residency eligibility, and scoring type classes; Anoik supplies static connection types, named regions/constellations, class/effect definitions, and a compact celestial layout. A static describes a connection type and destination class, never the currently spawned system. The bundled asset is kept for recovery; its public redistribution rights still need confirmation before publishing the repository or image.
2. foundation fixes the last complete UTC day as its end date and reads EVE Ref yearly index.json files. It selects the newest 365 listed archive entries, probes unlisted dates in the candidate span because an index may lag, and replaces a listed 404 archive with the next older available entry. A missing date remains uncovered; it does not imply inactivity.
3. Each .tar.bz2 archive is streamed through Python tarfile rather than unpacked to disk. Non-J-space killmails are discarded before database insertion. Accepted killmails and victim/attacker participants share the same normalizer as R2Z2. Entity IDs are inserted as pending name rows; no ESI name call is made during ingestion.
4. Each completed day is marked in archive_import_runs and data_coverage_daily and has its daily aggregates recomputed. The foundation then reconstructs historical observations and conclusions at approximately weekly checkpoints (every seventh calendar day plus the last day), including date-specific corporation and character scoring, structure-loss correlation, and eviction assessment.
5. historical_residency_runs records running, failed, or completed state. Completion is written only after all selected days and materialization succeed; the completed row is the durable first-run readiness marker. The build uses a PostgreSQL advisory lock. The CLI automatically resumes an existing incomplete run using its saved date range and skips completed archive days. Docker retries the one-shot foundation service after failures; inspect the failure before assuming a source is recoverable.

The initial foundation is a long-running operation. The live service keeps ingesting new R2Z2 events during this build, even though search is still gated. Its archive count is a count of *available completed archives*, not an unbroken calendar interval. The progress API counts imported days; historical processing may continue after the count reaches 365.

## 5. Continuous ingestion and scheduling

The live and daily-worker UTC schedules are defined in worker/app/live.py and worker/app/main.py:

| Work | Frequency / trigger | Behavior |
| --- | --- | --- |
| R2Z2 live service | Every 6 seconds if the previous poll is idle, including during first-run setup and long daily jobs | Read sequence.json, then numbered events in order; persist ingestion_cursors. Requests are paced at 10 per second by default, capped at the source's 15-per-second ceiling. A missing next numbered event stops that poll without moving past it. |
| Names and metrics | Once per minute in worker; separate names service also loops | Resolve pending IDs in ESI bulk batches; refresh bounded operational snapshots. The names service sleeps about 5 seconds after productive batches, otherwise about 30 seconds. |
| EVE Ref catch-up | Once daily at 02:00 UTC after foundation completion | Find every uncompleted archive day in the preceding 90 calendar days, import available archives, and retry missing days on later runs. A 404 leaves that day uncovered and does not stop later days; other errors fail the run. Then refresh scores, correlations, evictions, and historical state. |
| Retention | Once daily at or after 03:00 UTC after foundation completion | Prune raw payloads, coverage and archive tracking outside the rolling window; create future monthly partitions and drop expired partitions. A replay lock defers maintenance; worker retries after 10 minutes. |
| Current score snapshot | Every 15 minutes after foundation completion | Refresh residency scores, holding-corp structure-loss correlations, eviction events, then residency scores again so confirmed eviction changes are reflected promptly. |
| History rule watcher | Every 60 seconds after foundation | Compare current scoring/eviction fingerprint with active ruleset; replay a candidate on change. |
| Anoik/CCP reference refresh | Once daily at or after 04:00 UTC after foundation completion | Check sources independently in a child process. Anoik's complete snapshot is validated and replaced atomically when its hash changes. CCP metadata is checked first; the large SDE is downloaded for a new build or to fill the bundled baseline's missing exact celestial layout. A failed check keeps the last verified local data and records a status/error for reports. Scoring-relevant CCP changes reaggregate affected daily facts, advance the history generation, and cause a candidate replay; name/geometry-only changes do not. A CCP update with missing types/layout or removed known types/structure tiers is rejected for review. |

R2Z2 and EVE Ref overlap intentionally. The killmails primary key is (killmail_id, occurred_at), and ingestion uses ON CONFLICT DO NOTHING; participants also have a conflict-safe key. A duplicate source event does not become a second killmail. Counters in ingestion_source_stats distinguish seen, accepted, rejected, and deduplicated events. New source facts record per-day revisions for history replay. R2Z2 supplies timely *positive* evidence; only a completed EVE Ref archive supplies a covered day for absence-based conclusions. The application polls promptly after source publication, but cannot control when zKillboard publishes a killmail. New R2Z2 records preserve the public totalValue when supplied. For recent records without that field, the worker checks zKillboard's public per-system kill API each minute in batches of at most 30 systems, with one-second spacing, a five-minute publication delay, and a fifteen-minute retry interval. It matches kill ID, system, and event time before filling the separate nullable killmails.total_value_isk display column. This does not change original event payloads, hashes, scoring facts, or retention. The recent_kill_value_checks table records the last system attempt and error. Missing values can remain unavailable when the source does not provide them. Rate limits honor Retry-After where available and use bounded retry/backoff settings for ingestion; a value-fill error stops its current batch and is retried at the next eligible interval.

## 6. Evidence, scoring, and history

### Algorithm terminology

Use **residency algorithms** as the umbrella term for the two distinct entity/system scoring rules. Do not use “the corporation algorithm” or “the character algorithm” without specifying the determination being made:

| Name | Implemented determination |
| --- | --- |
| **Corporation Residency Algorithm** | Replays corporation/system episodes from direct activity, persistence, ownership, campaigns and coverage. Implemented in `residency/episodes.py` and projected by `episode_store.py`. Pilot count has zero classification weight. `scoring.py` retains legacy v11 compatibility. |
| **Character Residency Algorithm** | Scores a character/system pair from that character's direct activity, with supporting evidence from corporations the character was observed in. It has its own formula and thresholds and is applied only to systems where the character has direct observations. Implemented in `backend/app/history/character_scoring.py`. It does not simply inherit every corporate home. |
| **Eviction Algorithm** | V12 assesses campaigns inside `episodes.py`, including infill combat and per-corporation recovery. `evictions/` retains the legacy path for old projections and explicit legacy callers. Character residency is separate. |
| **History Transition Algorithm** | Corporation evidence dates and departure/return episodes come from chronological replay. `history/materialize.py` retains the existing separate character/21-covered-day path. The pure `history/transitions.py` helper is not the active database implementation. |

Daily materialization produces corp_system_daily and character_system_daily from public combat. Corporation rows preserve exact active_pilot_ids, useful losses, pods, ratting losses, encounters, and structure losses; NPC corporations are excluded. Character observations retain their event-time corporation association but are evaluated separately from the corporation/system history.

Corporation v14 is configured in `backend/app/residency/episode_config.json`, validated by `EpisodeConfig`. It replays retained public facts chronologically. Potential residency requires 3 direct active days in 3 distinct ISO weeks spanning 14 days within 90 days; new residency requires 6 days in 4 weeks spanning 28 days. Quiet weeks are allowed. Direct activity requires pilot participation; structure-only destruction does not count. Pilot counts and local losses are diagnostics. A corporation can reside in multiple systems.

Once established, continuation and return require either 2 actual eligible active days within 30 days spanning 6 days (`continuation_span_days=6`), or 3 distinct eligible active days within 30 days (`continuation_dense_days=3`). The six-day span accommodates repeated activity just short of a full week; one isolated visit or a two-day burst less than six days apart cannot restore residency. The dense route does not waive newcomer establishment requirements. The same predicate evaluates post-loss recovery using only post-loss eligible days. Supporting actual evidence retains Resident through day 60, then Potential Resident. Ordinary departure becomes possible from day 90 with >=90% completed archive coverage of the entire gap. Preserve the first qualifying detection date, even if later archives are missing. Recalculation never advances evidence dates; later returns form separate episodes and do not reverse prior evictions. R2Z2 provides positive evidence only.

Home-capable ownership can establish holding-corporation residency without combat minimums when supported by multiple homes (default 2), local persistence within 180 days, or established local residents. Check campaign sides first: when established local residents destroy a home and the owner had no established residency before the campaign, ownership cannot establish residency, even with multiple losses. V15 also recognizes attackers in an established resident's event-time alliance; the rule applies equally to every Tier 1 Upwell structure and Tier 2 POS tower. Persist `destroyed_by_established_residents` or `destroyed_by_resident_alliance` as a negative correlation; attacker staging is also excluded. Attacking alliance members cannot simultaneously supply friendly ownership anchors or receive an associated eviction assessment from that loss.

Alliance side checks use dated, same-system pilot observations directly from normalized killmail participants, never a corporation's present-day ESI membership or the daily rollup's collapsed alliance. Membership observations expire after `alliance_evidence_days=90`; an explicit no-alliance observation clears membership and conflicting same-day observations withhold it. For older unsupported owners, a currently activity-established resident with consistent event-time/current alliance and pre-loss presence can withhold ownership inference as `unconfirmed_owner_opposed_local_alliance`. This conservative ambiguity does not backdate the local's residency, and does not erase an owner's eligible activity preceding that local alliance footprint. Earlier genuine owner residency remains protected. All exclusion reasons suppress ownership-only possible-past suggestions, including for otherwise unclassified owners; their timeline label falls back to **Recorded**. Facts remain visible on the activity timeline and public structure-loss list. Other ambiguous ownership remains possible-past evidence. Infrastructure supports a foothold at destruction, not proof of later physical presence or a definitive farmhole label.

Campaign controls default to 30 days of preceding combat, a 14-day quiet gap (related intervening fights bridge losses), and a 90-day maximum span. Direct ownership remains residential evidence for quiet holding corporations. Associated corporations require eligible recent activity within `association_window_days=30` while locally established, or direct shared-opponent defence within the campaign lookback. Old residency in the same system alone does not establish an association or renew the evidence date. The same recent-associate rule gates ownership anchor seeding. Persist rejected associations as `no_recent_activity_or_defense_link`. Former residents need renewed operation involvement or direct ownership. Associated home losses consolidate supported prior residency and create `possible_eviction`, displayed **Potentially Evicted**. Each corporation must produce its own later recovery; a member's activity cannot restore silent partners. After `eviction_inactivity_days=60` from the latest valid associated home loss, >=90% completed archive coverage and no qualifying recovery support `likely_evicted`, independently of the ordinary 90-day departure clock. Eviction detection is bounded by the first later qualifying recovery or accepted home evidence, so a later return cannot undo a previously justified eviction. Eviction closes its episode even before ordinary departure; later recovery opens a new one. POCO/modules do not restart the clock.

Repeated visitors require >=5 opposing ship killmails on >=3 distinct days with >=70% opposing participation within a rolling 90-day window (`visitor_window_days`, `visitor_minimum_events`, `visitor_minimum_days`, `visitor_opposing_share`). Count opposition in both directions, deduplicated by killmail; structure destruction is assessed separately. One battle or two opposing days cannot meet the filter. Events where no other local residential anchor was yet identifiable are excluded from the fraction denominator, not counted as independent activity. An incumbent exemption requires independent activity establishment before the conflict, with no departure-sized gap; the opposing fights themselves cannot create that exemption. Evaluate opposition at actual combat dates and the assessment cutoff, then rebuild residential support without activity from rejected windows. This prevents expired opposition from reviving false earlier residency, while later independent activity can establish a new period. Expose the current window, counts, share and rejected activity dates. Preserve genuine historical episodes and incumbent defenders. Associations are campaign-specific, not permanent corporate affiliations.

System reports return full dated episodes in `historical_residents` and a separate `past_residents` summary. The summary uses each corporation's latest episode and excludes every currently Resident/Potential Resident corporation, including those beyond the card limit. Returned residents appear only in Occupancy; earlier departures/evictions stay in dated history. The frontend uses the current summary for Past residents and timeline labels, and does not present a historical likely-evicted assessment on a returned occupant's current card. Timeline corporations without an assigned residency or eviction status receive the neutral label **Recorded**; observed activity or structure ownership alone never supplies a residency label. V12 through v15 score payloads remain readable during replay/rollback.

Local anchors include eligible earlier ownership as well as activity. Candidate and ownership dependencies are evaluated together until stable, so a rejected visitor cannot make its opponents look hostile to residents. Mutually dependent claims without an independent anchor are marked ambiguous; only disputed evidence dates are suppressed, preserving stable older episodes. An isolated early clash does not predate all later independent establishment: sustained hostility starts when the complete repeated-opposition test first qualifies. Active projections from an older episode version remain frozen during candidate replay/rollback, including character materialization; new rules are published under their own fingerprint.

Legacy numeric score fields now measure rule evidence (80 for established episodes, 45 for potential establishment, bounded diagnostic values otherwise); they do not determine v12 labels. Confidence is evidence strength scaled by archive completeness, not a calibrated probability. Exact parameters, evidence dates, measurements and attribution are stored in JSON and exposed as `residency_evidence` on occupancy API records. The legacy v11 scorer/config remains available for rollback and explicit callers; old active results stay visible during candidate replay.

Character history in backend/app/history/character_scoring.py uses direct character/system activity separately from corporation evidence. A character's corporation can support a candidate but does not force that character to share every corporate home. Corporation switches and NPC-corporation membership are handled through observed event-time evidence. The history tables and ID-based API are implemented; the complete character-search product is still future work.

A historical residency record is an **episode**: a time interval for one corporation or character in one system, with first/last supporting dates, confidence, status, and departure evidence. Corporation episodes use the v12 chronological rules above; character episodes retain the existing 21-covered-day materializer. The status may be current_resident, likely_moved_out, likely_evicted, or historical_last_observed. An episode continuing across the rolling cutoff is clipped and marked window_limited, meaning “observed since at least” rather than asserting a true move-in date.

Structure-loss classification comes from CCP SDE types:

- Tier 1 / high_residency: all player Upwell Citadels, Engineering Complexes, and Refineries, including Athanor and Tatara.
- Tier 2 / medium_utility: POS Control Towers. These can be a home and can contribute to an eviction conclusion.
- Tier 3 / low_poco_pos: POCOs and secondary POS modules. They are not shown in the System Search structure-loss list and cannot start an eviction assessment alone.

V12 persists one campaign event per affected corporation, so a holding loss can support several independent assessments. The older single-corporation correlation slot retains a primary affected corporation plus every affected ID in rationale. Insufficiently supported owners remain possible-past evidence without inferred dates or eviction. Legacy `evictions/assessment.py` retains its older 7/21-day behavior only for legacy projections. All labels remain public-evidence inferences.

## 7. Ruleset replay and the rolling data lifecycle

The public history is versioned by a ruleset ID derived in backend/app/history/ruleset.py from corporation, character, and eviction configuration plus ALGORITHM_VERSION. If calculation code changes without a configuration change, increment ALGORITHM_VERSION. The history service builds new score snapshots, observations, episodes, correlations, and eviction events under a candidate ID while requests continue to read active_history_ruleset. Checkpoints are committed so an interrupted candidate can resume. Source revisions from late R2Z2 events, filled EVE Ref gaps, and type reclassification cause a stale candidate to restart. Promotion validates the selected archive days and source revision, then switches the public pointer in one transaction. Failure keeps the previous public projection. Only the active and immediately previous completed projections are retained, plus a current candidate.

Daily reconciliation advances the visible window to the newest 365 completed available archives, clips continuing intervals, and removes ended residency and eviction conclusions older than the cutoff. Public reports also filter older structure losses. The rolling window is **logical** at an exact day; monthly partition cleanup can leave extra old source rows in the partially retained oldest month. Do not promise exact-day physical deletion. After a year of successful daily updates, the initial year's facts and conclusions leave the public rolling picture as their dates expire.

During algorithm tuning, HISTORY_TUNING_MODE=true (the default) keeps normalized J-space killmail and participant facts for replay through the rolling archive cutoff. Raw JSON is still removed after 14 days. Daily aggregates and archive coverage follow the 365-archive window. This extra source retention is **temporary by product decision**: when scoring and eviction rules are considered reliable, an operator may set HISTORY_TUNING_MODE=false after checking a completed history. Detailed combat then returns to approximately 90-day partition retention while one-year aggregates and derived history remain. A later rules change without retained detailed facts would require reimporting archives before a full replay. Never disable tuning mode or discard its source facts merely because time has passed.

The active and one previous history projection can be inspected and rolled back. Rollback accepts only the immediately previous ruleset and pauses automatic promotion. Resume automation after diagnosis. PostgreSQL backups are required before large rebuilds or destructive maintenance; the Compose volume is persistent storage, not a backup.

## 8. PostgreSQL data model

Alembic owns schema changes. Use additive migrations and test against PostgreSQL, not SQLite.

| Domain | Main tables and relationships |
| --- | --- |
| Reference | wormhole_systems, wormhole_celestials, wormhole_types, wormhole_system_statics, wormhole_effects, eve_type_classifications, reference_imports, wormhole_regions, wormhole_constellations, wormhole_class_definitions, wormhole_celestial_types, wormhole_system_reference, reference_refresh_state. CCP-derived data owns scoring fields; Anoik supplies the local descriptive catalog. The compact Anoik celestial arrays are separate from optional exact CCP celestial rows. |
| Identities | characters, corporations, alliances, character_corporation_memberships. IDs may exist before names resolve. |
| Event facts | Monthly-partitioned killmails and killmail_participants; J-space foreign key on killmails.solar_system_id; raw_json is short-lived. |
| Daily facts | Monthly-partitioned corp_system_daily and character_system_daily; data_coverage_daily and archive_import_runs record archive-covered days separately from R2Z2 counts. |
| Current intelligence | corp_residency_scores, character_home_scores, structure_loss_correlations. Public queries select the active ruleset. |
| History and eviction | residency_observations, residency_history, structure_loss_events, eviction_events, eviction_event_structure_losses, eviction_assessments, historical_residency_runs, historical_replay_runs, active_history_ruleset, source_fact_revisions. |
| Operations | ingestion_cursors, ingestion_source_stats, maintenance_runs, operational_metrics, initial_intelligence_bootstrap. |
| Private future area | private_follow schema tables for users, authorized characters, OAuth tokens, sessions, and location events. These are not wired into public functionality. |

Do not add foreign keys from long-lived structure or history tables to partitioned killmails: dropping expired monthly partitions must remain possible. Raw event facts and derived conclusions have different lifecycles. Exact table definitions and constraints are in backend/migrations/versions/.

## 9. Public API and browser behavior

All active routes have the /api/v1 prefix:

| Route | Meaning |
| --- | --- |
| GET /api/v1/healthz | HTTP process liveness. |
| GET /api/v1/readyz | Database connectivity; returns 503 when unavailable. It does not mean the 365-day foundation is complete. |
| GET /api/v1/setup-status | First-run phase, imported/required days, active/candidate rulesets, replay checkpoints and errors. |
| GET /api/v1/systems/{system name or Anoik alias} | System metadata and local reference details (names, effects, static/wandering types, star/planet/moon schematic and optional exact CCP records), current/potential and historical residents, all system killmails from the 24 hours ending at request time, coverage, structure losses and eviction assessments. `system.celestial_layout` contains finite CCP star, planet, and moon coordinates for the header map, or an empty list when no usable layout exists. CCP star rows omit coordinates, so the report supplies the solar-system origin `(0, 0, 0)` for that row while retaining the measured body positions. The report reads one consistent reference snapshot. |
| GET /api/v1/systems/{J123456 or Thera}/recent-interactions | Lightweight, no-cache rolling 24-hour kill feed for an open system page; returns public kills grouped by the final-blow corporation when known, then another involved corporation, plus a snapshot timestamp and zKill value when available. A scored resident is not required. The browser shows kill age to the minute, refreshes the age every 30 seconds, and preserves the exact UTC event time as a tooltip. The legacy field name opposing_killmails remains in the response for frontend compatibility but now counts all grouped public kills. |
| GET /api/v1/wormholes/{code} | Local wormhole connection type, destination/source classes, lifetime, jump/total mass, and mass regeneration. |
| GET /api/v1/corporations/{id}/residency-history | Active-ruleset corporation/system episodes by ID; NPC corporations are rejected. |
| GET /api/v1/characters/{id}/residency-history | Active-ruleset direct character/system episodes by ID. |

The frontend checks setup status every 5 seconds. On first install it displays progress and hides search until phase=ready. During later candidate replay it shows the history-update loading screen with checkpoint progress and hides search; the API continues serving the last completed projection. An open system page polls only the lightweight Recent Interactions endpoint every 10 seconds and immediately after a hidden tab becomes visible. It shows newest individual public kills first, including structure final blows and kills without a scored resident; each killmail appears once. Live kill cards show the victim and corporation, ship, system and region, final-blow pilot/corporation/ship when available, ISK value when available, relative age, and zKillboard link, with the lost ship image in a right-side media rail. The 24-hour cutoff moves with each response. Other report data refreshes every 15 seconds while names are pending. The reference area displays region/constellation, class, effect modifiers at the system's class power, static and possible wandering connection types, and a star/planet orbit schematic with validated planet and moon counts. That lower reference schematic is explicitly not to scale; CCP exact celestial records, when available, are listed separately.

Dynamic report collections use a shared result-card anatomy: explanatory content and links remain on the left, while corporation logos, ship or structure renders, and stable missing-image placeholders appear on the right. This applies to likely, recorded, possible-past, and potential residents; the live kill feed and its corporation grouping; and the structure-loss killmail feed, which uses the same killmail-card format as the live feed. These collections use three columns above 1100 px, two columns from 761–1100 px, and one column at 760 px or narrower. Card rows have a fixed responsive height so any collection that can extend beyond two rows is presented as a labeled, keyboard-focusable, vertically scrollable viewport capped at two visible rows; one- and two-result collections remain ordinary non-scroll regions. Static reference panels, telemetry, notices, modals, and the solar-system map do not use this result-grid contract.

When usable CCP coordinates include a star and at least one other permanent body, the report header places an accessible SVG mini map to the right of the J-code on desktop and below it at 760 px or narrower. The map centers the star at the origin and projects the three-dimensional body vectors onto a deterministic two-dimensional basis aligned to the furthest body and the largest remaining orthogonal component. Coordinates, the 14.3 AU D-scan circle, outer bodies, and the 5 AU scale bar share one physically linear AU scale. Coverage is always classified from each body's full three-dimensional star distance, so projection overlap cannot move a body into or out of coverage. The viewport expands to retain bodies beyond 14.3 AU; the legend reports covered planets, and focusable star/planet/moon glyphs identify indexed bodies and expose type, distance, and coverage through both accessible names and bounded visible hover/focus labels. If no usable layout exists, the existing system identity remains without an empty map shell.

A failed background source check displays a warning while the last verified reference remains available. Unresolved corporations are labeled “Corporation name pending”; a numeric ID must not replace the display name. The interface separates observed losses from inferred eviction conclusions, hides Tier 3 structure clutter, and links public killmails to zKillboard. It is a responsive dark HUD using the Liminal logo from `design/Liminal_Logo.svg`; the theme-aware frontend copy is served as `/liminal-logo.svg` and uses the active yellow square. The browser tab uses an unchanged public copy of the user-supplied `design/favicon.png`; it is the only declared favicon so browsers cannot substitute an older generated variant. The `#101010` background uses a subtle dot field, rather than a line grid. Typography uses IBM Plex Mono at distinct display, label, data, and body sizes/weights for readable instrument-style hierarchy. CSS variables in `frontend/src/styles.css` expose `--liminal-background: #101010`, `--liminal-accent-orange: #E93100`, `--liminal-accent-yellow: #E9E100`, and `--liminal-accent`; the active alias currently selects yellow without requiring component-style changes. The active accent is used for actionable and alert UI. Muted blue, high-contrast focus, and reduced-motion support remain available. Update that file and its tests when changing visual behavior.

## 10. Operations and troubleshooting

Use the project root for these commands. Check the browser, API, and service state before changing data:

~~~sh
docker compose ps -a
docker compose logs --tail=100 bootstrap foundation names live history worker
docker compose exec backend python -m app.cli.refresh_reference
curl http://localhost:8000/api/v1/healthz
curl http://localhost:8000/api/v1/readyz
curl http://localhost:8000/api/v1/setup-status
~~~

- If first-run progress stops, inspect foundation logs and historical_residency_runs.status/failure_summary. A missing indexed archive can be replaced with an older one; a source outage or processing error is different. Re-running Compose preserves the database volume and saved range. The foundation CLI accepts --resume and --as-of for deliberate recovery; do not edit the completed marker manually.
- If search is still gated at 365/365, the materialization checkpoints may still be running. The archive count alone is not readiness. Confirm the completed run marker and phase=ready.
- If a name is pending, inspect names logs and corporations.resolution_status. ESI bulk requests are limited to 1,000 IDs and split on 400/404 to isolate invalid IDs. The shared ESI client observes the error budget and pauses when remaining capacity falls below 20.
- If system reference details are missing or stale, inspect reference_refresh_state and reference_imports, then run the refresh command above. An unavailable Anoik or CCP endpoint does not erase the bundled or last successfully imported snapshot. A failed packaged import is reported on the setup screen. The packaged CCP baseline omits exact celestial rows; the first successful CCP SDE check fills them even if the build number is unchanged. Changes to CCP scoring fields reaggregate affected days and cause a versioned history replay, which keeps the last completed results visible until promotion. The legacy manual full import command is restricted to installations before historical setup; use the background refresh after setup.
- If history updating stalls, inspect history logs, historical_replay_runs.failure_summary, source_fact_revisions, and /api/v1/setup-status. The last completed public view remains available. A candidate can be invalidated by source changes; do not force the active pointer to a partial candidate.
- If a report's residency or eviction conclusion looks wrong, inspect coverage and the raw public loss separately; use the read-only verification CLIs below. Avoid per-system or per-corporation exceptions in scoring. Change general rules, check real counterexamples (farm holes, roaming hunters, Thera, shattered systems, holding corps), and replay the year.
- If maintenance is deferred during replay, the worker retries ten minutes later. Check partition and disk growth; the imported staging year occupied roughly 1.1 GB of combat and participant partition data before raw-payload pruning. Actual usage varies.

Useful operator commands (run from a backend container with access to the intended database):

~~~sh
docker compose exec backend python -m app.cli.evaluate_residency --system J211908 --as-of 2026-11-16
docker compose exec backend python -m app.cli.evaluate_residency --assertions tests/fixtures/residency_calibration_2026_11_16.json
docker compose exec backend python -m app.cli.verify_residency --system J123456 --limit 10
docker compose exec backend python -m app.cli.verify_history --system J123456 --show-observations
docker compose exec backend python -m app.cli.verify_history --corporation-id 123456789
docker compose exec backend python -m app.cli.verify_history --character-id 123456789
docker compose exec backend python -m app.cli.rebuild_history_ruleset
docker compose exec backend python -m app.cli.rebuild_history_ruleset --rollback RULESET_ID
docker compose exec backend python -m app.cli.rebuild_history_ruleset --resume-automation
~~~

`evaluate_residency` is SELECT-only in a read-only repeatable-read transaction. `--config PATH` merges JSON parameter overrides for experiments without altering active conclusions; `--assertions PATH` checks dated expected labels and exits nonzero on mismatch. The checked-in fixture contains 43 dated calibration expectations derived from user examples and chronology checks, used only for evaluation, never as scoring exceptions. Matching calibration examples is not measured general accuracy. Edit `episode_config.json`, rebuild/restart services, then let the ruleset watcher replay and atomically promote changed parameters. Every episode parameter is included in the ruleset fingerprint. `verify_residency` uses the shared engine for episode-model active projections; explicit legacy window experiments retain the old formatter/scorer.

V13 rollout verification on 2026-11-16: 185 backend tests passed against a fresh migrated isolated PostgreSQL database, 35 frontend tests and the production build passed, and 4 worker tests passed. All 30 dated calibration assertions matched. Ruleset `history-a61e7f236b1de194` replayed 365 completed archives (2025-11-13 through 2026-11-13) through 53 checkpoints and was promoted; the projection was then materialized through 2026-11-16. All 29 current-date fixture expectations matched the published reports, returned residents were absent from the current Past residents summary while retaining earlier episodes, and excluded tower losses remained public facts. The previous projection `history-f10277b2f52b1023` is available for rollback. These are checked examples, not a general accuracy measurement.

V14 rollout verification on 2026-11-16: 193 backend tests passed against a fresh migrated isolated PostgreSQL database, 37 frontend tests and the production build passed, and 4 worker tests passed. All 35 dated calibration assertions matched, including Space Watermelons as Resident, ElectricalSTAR as Likely Evicted, BobVult as Likely moved out, and the unsupported tower-owner examples remaining unclassified with a neutral Recorded timeline label. Nevermore remains Resident and its four post-loss active days now qualify as residency maintained. Ruleset `history-d30359dab4cb4451` replayed all 365 archives through 53 checkpoints and was promoted, then materialized through 2026-11-16 (14,241 character observations). All 34 current-date fixture expectations matched published reports; earlier episodes and unclassified tower facts were retained. Setup is ready with no pending candidate/error, and normal services are restored. The previous v13 projection `history-a61e7f236b1de194` is available for rollback. These checked cases do not measure general accuracy.

V15 rollout verification on 2026-11-16: 208 backend tests passed against a fresh migrated isolated PostgreSQL database and all 43 dated calibration assertions matched. The global alliance-aware exclusion covers both Upwell structures and POS towers, preserves genuine earlier owners, and leaves Thunder Shield, Dead Fish Inc and Do you even Exist. unclassified in J230959 (neutral Recorded timeline labels). The established-resident continuation span is now six days: Templars of the Covenant in J144913 returns to Resident on its November 14 activity, retaining its earlier departure episode. Ruleset `history-7e2b9b4a5c8c3157` replayed 365 archives through all 53 checkpoints and was promoted, then materialized through 2026-11-16 (14,300 character observations). All 39 current-date fixture expectations matched published reports, with earlier episodes and excluded structure-loss facts retained. Setup and API are ready, frontend responds successfully, no candidate/error remains, and normal services are restored. The previous v14 projection `history-d30359dab4cb4451` is available for rollback. These checked cases do not measure general accuracy.

For a manual current-score, correlation, or eviction refresh, see backend/app/cli/refresh_residency_scores.py, refresh_structure_loss_correlations.py, and refresh_eviction_events.py. For a manual daily aggregate or maintenance run, see aggregate_activity.py and run_maintenance.py. For a complete foundation re-run, take a database backup first, then use rebuild_historical_residency.py with the intended DATABASE_URL. Never run destructive maintenance against an unspecified database.

## 11. Development and verification rules

1. Read this specification, the relevant code, migrations, and tests before changing behavior. Treat old unimplemented ideas as future work, not existing contracts. Update SPEC.md when the architecture, data lifecycle, user-visible behavior, operations, or accepted constraints change.
2. Preserve J-space-only ingestion, Thera/shattered eligibility, NPC corporation filtering, Follow privacy isolation, source provenance, coverage-aware uncertainty, and the distinction between public structure losses and eviction inference.
3. Probe live source contracts before changing CCP SDE, EVE Ref, R2Z2, or ESI integrations. scripts/probe_sources.py performs read-only requests; sanitized JSON in tests/fixtures/source_contracts/ documents response shapes and headers only.
4. Keep scoring and eviction math pure and deterministic where possible. Version configurations and the history algorithm fingerprint; a rule change must produce a reproducible year replay. Validate against real examples and counterexamples instead of tailoring a result for one named system.
5. Make migrations additive; test deduplication, foreign keys, partition creation/drop, history promotion/rollback, and private/public boundaries on real PostgreSQL. Do not modify synced material under sources/ if that directory is present.
6. Run backend, worker, and frontend checks relevant to the change. Backend database tests require TEST_DATABASE_URL pointing to an isolated migrated PostgreSQL database. The repository's package scripts are:

~~~sh
cd backend && pip install -r requirements-dev.txt && pytest
cd ../frontend && npm install && npm test && npm run build
cd ../worker && python -m pytest -q tests
~~~

The Docker images do not necessarily include test dependencies; use a disposable test database, not the active app database. A passing unit suite alone does not establish scoring accuracy on real wormhole examples. Check the browser's first-run and later-rebuild states when changing setup or replay behavior.

## 12. Known limits and future direction

- Public killmail coverage cannot prove a corporation or character was physically absent. Missing EVE Ref dates remain uncovered, and active farm-hole residents may have sparse combat. All residency, move-out, and eviction labels are probabilistic descriptions of public evidence.
- The first build and future full replays can take hours. Search is unavailable on a fresh install until the first complete year is built; subsequent replay serves the prior verified history.
- The project currently has a System Search UI and ID-based corporation/character history APIs. User-friendly corporation and player search, complete character mobility analysis, private SSO Follow, and deployment hardening remain separate development work.
- The tuning source-fact retention policy is temporary. Its eventual removal requires an explicit product decision and a tested rebuild path using EVE Ref archives.
- The public 365-archive picture is clipped precisely for reports and derived history, but monthly partition boundaries can temporarily retain extra source rows. The source archive itself may omit combat events, and a missing archive day can widen the calendar span of the visible year.
