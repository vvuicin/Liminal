# Liminal — Product and Implementation Specification

**Status:** implementation-ready baseline  
**Version:** 2.2  
**Audience:** product engineers, data engineers, and coding agents

## 1. Purpose

Liminal is a web application that turns *public, wormhole-only* EVE Online combat history into explainable intelligence about likely wormhole residents. It answers three questions:

1. **Character:** Where does this character most likely live?
2. **System:** Which corporations, alliances, and characters likely live or previously lived in this J-system?
3. **Follow:** Who likely lives in the wormhole currently occupied by an EVE SSO-authorized character?

The product uses transparent statistical and rule-based inference. It must present observed evidence separately from conclusions and preserve uncertainty. It is not a system for discovering hidden structures or tracking private player location.

## 2. Scope, non-goals, and invariants

### Functional scope

- Ingest, normalize, deduplicate, and retain public killmails that occurred in **wormhole space (J-space)** within a **bounded, non-growing storage footprint**.
- Infer corporation residency, character home candidates, mobility, historical residency changes, and possible evictions.
- Offer System, Character, and Follow experiences through a React/TypeScript frontend and FastAPI backend.
- Use EVE SSO solely for authenticated user/character access and the Follow location feature.

### Non-goals

- No k-space, Pochven, or Abyssal combat ingestion, storage for analysis, scoring, reporting, or residency inference.
- No claim of certain residency, eviction, or current occupancy from incomplete public data.
- No private structure discovery, structure enumeration, asset lookup, or ESI structure inventory access.
- No use of structure ownership/existence as a general residency signal. Public **structure-destruction killmails** are used only for eviction assessment.
- No sharing, publishing, or feeding authorized Follow locations into public intelligence or scoring.
- No unbounded disk growth from hoarding historical raw killmail JSON or unpruned combat tables indefinitely.
- No AI/ML requirement for v1; do not introduce opaque models where configurable, explainable rules suffice.
- No microservice requirement. Start as a modular monolith.

### Hard invariants

1. Every combat-derived record accepted by the pipeline has a verified J-space solar-system ID (`wormhole_systems` foreign key).
2. Raw observation, derived feature, and inference/conclusion data remain separate and traceable.
3. A destroyed structure is a confirmed loss, **not** proof of an eviction.
4. A lack of killmails is absence of observed combat, **not** proof of absence.
5. Every user-visible inference states its confidence, evidence provenance, and observation limitations.
6. Anchorability and residency eligibility are separate concepts. Thera (`solar_system_id = 31000005`; it has no J-code) is non-anchorable but has NPC stations, so it is eligible for permanent residency inference from sustained activity; it is simply ineligible for player-structure-based residency and eviction signals. Shattered/C13 wormholes without NPC stations are not eligible for permanent-residency inference and their combat activity is classified as visiting/roaming.
7. NPC corporations (`corporation_id < 2000000`, e.g., starter corps like `Hedion University`, `Center for Advanced Studies`, `Doomheim`, and Sleeper/Drifter NPC entities) can **never** be scored as resident or visitor corporations or used for `corp_inferred_resident`. Characters in NPC corporations are evaluated strictly on direct character evidence.
8. Killmail ingestion never performs individual per-character or per-corporation ESI HTTP calls.
9. High-volume combat and daily aggregate tables operate on a rolling retention window using PostgreSQL table partitioning so disk usage remains bounded over time, while compact historical summaries (`residency_history`, `eviction_events`, `structure_loss_events`) are retained long-term without foreign keys pointing back to partitioned raw tables.
10. **Historical residency extension:** The current approved product picture is the newest 365 completed available EVE Ref archive days. During rule tuning, normalized J-space combat and participant facts remain replayable within that rolling window; after tuning, detailed combat returns to 90-day retention while daily aggregates, archive coverage, residency, and eviction conclusions continue to roll for 365 completed archive days. Raw JSON is pruned after 14 days. No conclusion older than the rolling window is permanently retained.

## 3. Users and user journeys

### 3.1 Character tab

Input: an EVE character name (or resolved character ID).

The service resolves the character through local cache or ESI `POST /universe/ids/`, looks up public J-space history, relevant player-corporation membership history, and precomputed residency data. Return:

- ranked probable home J-systems, including direct and corporation-inferred evidence;
- classification: `likely_resident`, `corp_inferred_resident`, `resident_with_roaming`, `likely_nomad`, `multiple_candidates`, `unknown`, or `former_probable_resident`;
- confidence, evidence factors, alternative candidates, activity/mobility distribution, and relevant corporation status;
- historical home changes where evidence supports them.

Characters with little or no combat evidence who belong to a player corporation (`corporation_id >= 2000000`) with strong residency may receive an **indirect** corporation-based assessment (`corp_inferred_resident`). A recently evicted corporation must turn an affected indirect current-home conclusion into a former-home or unresolved conclusion unless direct evidence supports continued residence.

### 3.2 System tab

Input: a J-system identifier such as `J123456`.

Return a precomputed report containing:

- system metadata including wormhole class, effect, statics, and whether player structures can be anchored (`can_anchor_structures`);
- current likely resident player corporations, alliances, and associated active characters (observed in combat or resolved);
- historical resident corporations and dated residency periods;
- ranked residency candidates with evidence and confidence;
- visitors/roaming groups clearly separated from residents;
- individual structure-loss observations and grouped eviction events (including holding-corp/alliance-correlated structure losses);
- eviction status: `structure_lost`, `assessment_pending`, `possible_eviction`, `likely_evicted`, `residency_maintained`, or `uncertain`;
- potential replacement residents only as a separately scored, uncertainty-labelled inference.

The UI must never display “evicted” merely because a structure killmail exists, must never list NPC starter corporations as residents/visitors, and must never display permanent residents for shattered/C13 systems that lack NPC stations. It may display evidence-based permanent residents for Thera.

### 3.3 Follow tab

The user authenticates through EVE SSO and grants `esi-location.read_location.v1`. The user selects one authorized character to follow. The backend polls ESI for that character’s location, detects solar-system changes, and loads the normal System report if the new system is J-space.

- Target detection latency: roughly 5–10 seconds after a jump, subject to ESI’s 5-second location cache timer (`Expires` header), rate limits, and connectivity.
- Show selected character, tracking state, last successful check, last system change, and current J-system report.
- If the location is k-space (or non-J-space), show an out-of-scope state; do not perform or display k-space combat analysis.
- **Zombie-session prevention (Heartbeat Lease TTL):** Each `GET /follow/sessions/{id}` request from the active browser tab refreshes a `last_client_heartbeat_at` timestamp. If the client stops polling for `> 90 seconds` (e.g., closed laptop or tab), the background worker automatically pauses ESI location polling for that session until the user reconnects, preventing indefinite background ESI drain.
- Stop tracking immediately on user action, `401`/`403` token revocation/failure, logout/session expiry, or expired heartbeat lease.

## 4. Data sources, API contracts, and provenance

| Source | Use | Constraints & Guardrails |
|---|---|---|
| EVE Ref historical archives | Historical public killmails (`data.everef.net/killmails/`) | Stream `.tar.bz2` in memory; filter to J-space immediately; delete tarball after batch completes; run daily post-midnight UTC catch-up job to heal any live R2Z2 gaps |
| zKillboard R2Z2 | Recent public killmail updates (`r2z2.zkillboard.com/ephemeral/`) | Sequential polling (`sequence.json` -> `{id}.json`); never use deprecated `RedisQ`; deduplicate with archives |
| EVE ESI | Bulk entity names (`POST /universe/names/`), name-to-ID (`POST /universe/ids/`), & on-demand corp history | Central error-limit circuit breaker (`X-ESI-Error-Limit-Remain`); zero individual ESI calls during killmail ingestion; never use removed `GET /search/` endpoint |
| EVE SSO + ESI location endpoint | Authorized Follow character location | Private session data only; respect 5s `Expires` cache header and 90s client heartbeat lease |
| CCP SDE | Solar-system, region (`11000001`–`11000033`), celestial hierarchy/layout, ship group, and structure type metadata | Authoritative J-space filter, system/celestial, and ship/structure classification dataset |
| Anoik bulk reference metadata | Permanent system-to-static assignments, wormhole type/destination/mass/lifetime attributes, and effect modifier reference | Supplemental source only; retain URL/version/hash/retrieval headers. A static identifies a spawn type and destination class/security category, never the current destination system. Do not import Anoik's dynamic zKillboard activity. |
| Wormhole eligibility metadata | Class, effects, shattered/anchorable flags, NPC-station availability | Retain source/version; mark Thera as `can_anchor_structures = false`, `has_npc_stations = true`, and `residency_inference_allowed = true`; mark shattered/C13 systems without NPC stations as residency-ineligible |

For every imported killmail, retain source name, source key/URL where available, retrieval timestamp, payload hash, and normalized version. Preserve event-time participant affiliations when supplied; never overwrite historical facts with current ESI affiliation. To prevent unbounded disk growth, `raw_json` payloads are optional or pruned after a short debugging window (7–14 days) once normalized records and `payload_hash` are persisted.

## 5. Architecture

Use a Docker Compose-deployed modular monolith:

```text
Public sources / ESI / SSO / SDE
              |
Ingestion + normalization workers --> PostgreSQL <-- scoring & retention workers
              |                         |                  |
              +--- wormhole filter ------+--- reports ------+
                                                   |
                                            FastAPI API
                                                   |
                                      React + TypeScript UI
```

Logical backend modules:

| Module | Responsibility |
|---|---|
| `ingestion` | Streaming archive importer, daily post-midnight archive catch-up, live R2Z2 poller, temporary file cleanup |
| `normalization` | J-space filter, NPC corp filter (`>= 2000000`), canonical models, deduplication, ship/structure classification, partition management |
| `identity` | Fault-tolerant batch ESI entity resolution (`POST /universe/names/` with binary-split fallback), `POST /universe/ids/`, and lazy affiliation-history refresh |
| `activity` | Daily aggregates (preserving exact pilot sets), encounters, data-coverage measurements, rolling partition retention |
| `residency` | Pure, deterministic corporation and character candidate scoring and residency-history distillation |
| `mobility` | Concentration/diversity features and operating profile classification |
| `evictions` | Structure-loss tier recognition, holding-corp/alliance/defender correlation, event grouping, multi-window post-loss state machine |
| `auth` | SSO v2 OAuth2+PKCE authorization, JWKS validation, encrypted token lifecycle, single-flight token refresh |
| `follow` | Heartbeat-leased ESI polling, change detection, private session state |
| `api` | Request validation, report serialization, authorization, observability |

## 6. Database schema and bounded storage strategy

PostgreSQL is the source of truth. Use UUID/internal IDs where useful, EVE numeric IDs as unique external keys, UTC timestamps, and migration-managed DDL (Alembic).

### 6.1 Core observations (Rolling Retention via Monthly Partitions)

The historical residency extension in invariant 10 overrides the older 90/180-day values in the tables below for the rolling one-year picture. During tuning, detailed combat is kept through the oldest of the newest 365 completed available archive days; afterward its 90-day cleanup resumes.

| Table | Required columns / intent | Retention Policy |
|---|---|---|
| `wormhole_systems` | `solar_system_id` PK, `j_name`, `region_id`, `wormhole_class`, `effect`, `statics`, `is_shattered`, `can_anchor_structures`, `has_npc_stations`, `residency_inference_allowed`, source/version | Permanent (~2,604 rows) |
| `reference_imports` | Source/version/URL, payload SHA-256, retrieval time, HTTP ETag/Last-Modified, record counts | Permanent provenance ledger |
| `wormhole_celestials` | CCP star/planet/moon/asteroid-belt/NPC-station IDs and types, orbital parent/index, XYZ position, radius, attributes/statistics, reference import | Permanent |
| `wormhole_types` | Wormhole code/type ID, source and destination classes, static flag, lifetime and mass limits/regeneration | Permanent |
| `wormhole_system_statics` | System-to-wormhole-type assignment and stable ordinal | Permanent |
| `wormhole_effects` | Named effect and class-indexed modifiers | Permanent |
| `characters` | `character_id` PK, `name` (nullable until batch-resolved), `resolution_status` (`pending`, `resolved`, `unresolvable`), resolution timestamps | Permanent / pruned if unreferenced |
| `corporations` | `corporation_id` PK, `name` (nullable until batch-resolved), `alliance_id` nullable, `is_npc` (`corporation_id < 2000000`), `resolution_status` | Permanent |
| `alliances` | `alliance_id` PK, `name` (nullable until batch-resolved), `resolution_status` | Permanent |
| `character_corporation_memberships` | character/corporation IDs, `valid_from`, `valid_to`, source/confidence | Permanent for resolved characters |
| `killmails` | `PRIMARY KEY (killmail_id, occurred_at)`, `solar_system_id`, `payload_hash`, source/provenance, normalized version, optional short-lived `raw_json` | **Monthly partitioned (`occurred_at`); drop partitions older than rolling window (default 90–120 days)**; prune `raw_json` after 7–14 days |
| `killmail_participants` | `killmail_id`, `occurred_at`, `participant_index`, role (`victim`/`attacker`/`final_blow`), character/corporation/alliance IDs, `ship_type_id`, `ship_group_id`, `is_home_utility_signal`, event-time affiliation | **Monthly partitioned (`occurred_at`); co-dropped with `killmails` partitions** |
| `combat_encounters` | related-event grouping, system, time range, participant summary | **Rolling window (90–120 days)** |

**Partitioning & Foreign Key Rules:**
1. Require a foreign key from `killmails.solar_system_id` to `wormhole_systems.solar_system_id`; records outside J-space (`region_id` between `11000001` and `11000033`) cannot physically enter the database’s combat domain.
2. In PostgreSQL, partitioned tables require the partition column (`occurred_at`) in their `PRIMARY KEY (killmail_id, occurred_at)`.
3. **Never create a foreign key from permanent tables (`structure_loss_events`, `eviction_events`, `residency_history`) to the partitioned `killmails` table**, as that would block `DROP TABLE killmails_YYYY_MM` during rolling retention cleanup.

### 6.2 Features, scores, and permanent residency history

| Table | Required columns / intent | Retention Policy |
|---|---|---|
| `character_system_daily` | `character_id`, `corporation_id` (event-time), `solar_system_id`, `day`; kill/loss/utility-loss/encounter counts and active-day facts | **Monthly partitioned (`day`); rolling 120–180 days** |
| `corp_system_daily` | `corporation_id` (`>= 2000000` only), `alliance_id`, `solar_system_id`, `day`; activity counts, `active_pilot_ids BIGINT[]`, utility/ratting/pod/structure losses, encounter facts | **Monthly partitioned (`day`); rolling 120–180 days** |
| `data_coverage_daily` | system/day/source coverage (`everef_imported`, `r2z2_count`) and ingestion-health indicators | Rolling 180 days |
| `corp_residency_scores` | corp, system, score, confidence, `system_concentration_ratio`, feature breakdown JSONB, config version, computed time | Current active snapshot per config version |
| `character_home_scores` | character, system, direct/corp components, candidate rank, rationale, computed time | Current active snapshot per config version |
| `character_mobility_metrics` | character/window, system diversity, concentration, return/persistence metrics | Current active snapshot |
| `character_operating_profiles` | character/window, classification, confidence, explanation | Current active snapshot |
| `residency_history` | entity type/ID, system, `valid_from`, `valid_to`, status (`current_resident`, `former_resident`), confidence, summary evidence JSONB, config version | **Permanent** (compact ~200B/row historical record preserved after raw partitions expire) |

**Exact Multi-Week Unique Pilot Rollup Rule:** Because daily `unique_pilots` integers cannot be summed across days without double-counting the same pilot on different days, `corp_system_daily` must store `active_pilot_ids BIGINT[]` (and `character_system_daily` stores `corporation_id`) so exact `COUNT(DISTINCT pilot_id)` and multi-week pilot recurrence can be computed over any 30/60/90/180-day window even after raw `killmail_participants` partitions are dropped.

### 6.3 Eviction intelligence (Permanent Distilled Records)

| Table | Required columns / intent | Retention Policy |
|---|---|---|
| `structure_loss_events` | `killmail_id` (`BIGINT UNIQUE`, no FK to `killmails`), `occurred_at`, `solar_system_id`, `owner_corporation_id`, `owner_alliance_id`, `structure_type_id`, `structure_tier` (`high_residency`, `medium_utility`, `low_poco_pos`), `co_defender_corp_ids BIGINT[]`, attacker summary | **Permanent** |
| `eviction_events` | event ID, `affected_corporation_id` (resident corp or owner corp), `structure_owner_corp_ids BIGINT[]`, system, first/last loss, status, confidence, assessment timestamps, pre/post metrics, rationale | **Permanent** |
| `eviction_event_structure_losses` | eviction-event to individual structure-loss mapping | **Permanent** |
| `eviction_assessments` | append-only assessment snapshots: window, metric values, conclusion, config version | **Permanent** |

Group related structure losses in one J-system over a configurable interval into one possible eviction event. Because `structure_loss_events` and `eviction_events` are compact summary rows without foreign keys to `killmails`, they remain queryable forever even after the underlying `killmails` partition is dropped.

### 6.4 Private Follow data (Strict Isolation Boundary)

Keep in a dedicated PostgreSQL schema (`private_follow`) separate from public reporting:

- `users` and `authorized_characters`;
- `oauth_tokens` (encrypted refresh/access tokens, scope, expiry, revocation state);
- `follow_sessions` (owner, chosen character, enabled state, `last_client_heartbeat_at`, last poll/status);
- optional short-retention `follow_location_events` (auto-purged after 24 hours or session stop) only for the owner’s UX/debugging.

**Hard boundary:** Public API routes, scoring workers, and report serializers must never query or join `private_follow` tables.

## 7. Ingestion, normalization, and ESI rate-limit requirements

1. **Live API Probe Gate:** Before writing ingestion or ESI client logic, verify live payloads against CCP SDE, EVE Ref, zKillboard R2Z2 (`https://r2z2.zkillboard.com/ephemeral/sequence.json`), and ESI (`POST /universe/names/` and `POST /universe/ids/`), storing real sample fixtures for tests. Never use deprecated APIs (`RedisQ`, CREST, XML, or removed `GET /search/`).
2. **Load SDE J-space metadata first:** Populate `wormhole_systems` (regions `11000001`–`11000033`). Set `can_anchor_structures = false` for Thera (`solar_system_id = 31000005`; it has no J-code), C13 small-ship shattered holes, and other shattered systems; separately set Thera `has_npc_stations = true` and `residency_inference_allowed = true`, while shattered/C13 systems without NPC stations are residency-ineligible, before accepting killmails.
3. **Stream archives without disk/RAM bloat + Daily Catch-up:**
   - Stream EVE Ref `.tar.bz2` files iteratively in Python (`tarfile.open(..., mode="r|bz2")`). Check `solar_system_id` in memory against a cached `set[int]` of the ~2,604 J-space IDs, discard non-J-space records immediately, batch-upsert accepted J-space killmails and participants in chunks of 500–1,000 rows, and delete temporary archive files immediately.
   - Run a scheduled **daily post-midnight catch-up job** (e.g., `02:00 UTC`) that imports the newly published EVE Ref archive for the previous UTC day (and any recent day missing `everef_imported = true` in `data_coverage_daily`) to heal any gap between zKillboard R2Z2's short ephemeral window and EVE Ref's daily release.
4. **Zero individual ESI calls during ingestion:** Never call ESI for individual characters, corporations, or alliances inside the killmail ingestion or normalization path. Insert placeholder entity rows with numeric IDs (`name = NULL, resolution_status = 'pending'`) and resolve missing names asynchronously.
5. **Fault-Tolerant Batch Name Resolution (`POST /universe/names/` Binary-Split Fallback):**
   - `POST /universe/names/` accepts up to 1,000 unique IDs, but **fails the entire batch with HTTP `400`/`404` if even a single ID is invalid, deleted, or an unresolvable NPC entity**.
   - Before calling `POST /universe/names/`, deduplicate IDs, exclude `id <= 0` and Sleeper/Drifter NPC IDs, and query only `resolution_status = 'pending'`.
   - If a batch returns HTTP `400`/`404`, **recursively split the batch in half** (binary search) to isolate the offending ID(s), resolve the valid halves, and mark the offending ID(s) `resolution_status = 'unresolvable'` so they never poison future batches or burn ESI error budget.
6. **Central ESI Error-Budget Circuit Breaker:** Route all ESI requests through a shared client that monitors `X-ESI-Error-Limit-Remain` and `X-ESI-Error-Limit-Reset`. If `X-ESI-Error-Limit-Remain < 20`, immediately pause background entity resolution and backoff until reset so the application IP is never banned.
7. **Deduplicate on `(killmail_id, occurred_at)`:** Use `ON CONFLICT (killmail_id, occurred_at) DO NOTHING` so overlapping EVE Ref backfills and live R2Z2 polls never duplicate participants, daily aggregates, or structure losses.
8. **Classify structure tiers, NPC corps, and utility ships from SDE metadata:**
   - Filter out NPC corporations (`corporation_id < 2000000`) from `corp_system_daily`.
   - Identify structure losses only when victim `category_id` / `group_id` matches player-owned structures, categorized into tiers:
     - `high_residency`: Upwell Citadels (`Astrahus`, `Fortizar`, `Keepstar` / Faction Fortizars) and Engineering Complexes (`Raitaru`, `Azbel`, `Sotiyo`).
     - `medium_utility`: Upwell Refineries (`Athanor`, `Tatara`) and Starbase Control Towers (POS).
     - `low_poco_pos`: Customs Offices (POCOs) and secondary Starbase structures.
   - Record `co_defender_corp_ids` on `structure_loss_events` (any player corporation `>= 2000000` that lost ships in the same system within `±6 hours` fighting the same attackers) to link holding-corp structure losses to the system's active resident PvP corporation.
   - Flag participant losses of **home-utility ships** (`is_home_utility_signal = true`) such as rolling HICs/battleships, industrials/haulers (e.g., `Epithal`, `Tayra`, `Badger`, `Iteron`, DSTs/BRs), mining barges/exhumers, scanning/covops frigates, ratting marauders/dreads/praxises, and capsules.
9. **Bounded storage maintenance worker:** Automatically create future monthly partitions and drop `killmails`, `killmail_participants`, and `*_system_daily` partitions older than the configured retention window (default 90–120 days for raw combat, 180 days for daily rollups) after distilling concluded residencies into `residency_history`.

## 8. Intelligence and scoring

All weights, windows, thresholds, and feature definitions must be versioned configuration, implemented as **pure deterministic functions** (no database calls inside scoring math), recorded with each score, and unit/CLI-testable. Scores are rankings and confidence aids, not probabilities unless calibrated and validated as such.

### 8.1 Corporation residency

Score each player corporation (`corporation_id >= 2000000`) and system candidate over configurable trailing windows (e.g., 30/60/90 days) using normalized signals:

- **Multi-week persistence:** number of distinct active calendar weeks and active days (since wormhole connections rotate every 16–24 hours, appearing in the same J-system across 3+ distinct weeks is a primary residency separator);
- **System concentration ratio (Anti-"Hunter Corp" Gate):** ratio of the corporation's active days and losses in *this* J-system relative to the corporation's total J-space active days/systems over the same window. A roaming PvP hunter corporation active across 25 wormholes in a month must be damped by low per-system concentration unless strong home-utility/defensive signals exist in its true home system;
- **Home-signature losses & Asymmetric Victim vs. Attacker Weighting:**
  - Local losses of utility/industrial/rolling/ratting ships (`is_home_utility_signal`), capsules, and structures strongly distinguish home systems from down-the-chain PvP targets.
  - **Single-day attacker vs. victim rule:** A corporation with **only offensive kills and zero local losses on 1–2 days** must receive **zero residency score** (pure roaming visitor). Conversely, a quiet farm/krab corporation that suffers **local ratting/utility/pod losses** in a system (even across only 1–2 days when no multi-week resident exists) may be surfaced as a `low_confidence` resident candidate;
- **Unique active corporation pilots** (`COUNT(DISTINCT pilot_id)` from `active_pilot_ids` across the window) recurring across multiple days/weeks;
- **Recurring activity versus one-off fleet spikes:** a one-day 100-kill fleet battle or eviction fleet must always rank below sustained multi-week presence;
- **System eligibility & NPC constraints:** if `wormhole_systems.residency_inference_allowed = false` (shattered/C13 systems without NPC stations) or `corporation_id < 2000000` (NPC corp), cap resident score at `0`. Do not cap Thera merely because it is non-anchorable; sustained activity there can support residency. Structure-loss eviction signals remain unavailable in Thera because players cannot anchor structures there.

Emit structured feature contributions (`persistence_score`, `concentration_multiplier`, `utility_loss_score`, `pilot_breadth_score`, `spike_penalty`) and evidence links/IDs needed by the UI. When a corporation transitions into or out of residency, upsert its dated tenure into `residency_history`.

### 8.2 Character home and mobility

Character candidates combine direct evidence (their recurring kills/losses, home-utility losses, multi-week persistence, and concentration) with corporation evidence (candidate player-corporation residence and membership relevance). Exclude the target character’s own observations from corporation corroboration where practical to avoid circular evidence.

- Resolve character names via local cache first, falling back to ESI `POST /universe/ids/` (never removed `GET /search/`).
- Fetch `GET /characters/{id}/corporationhistory/` lazily (on Character lookup or for active resident candidates) and cache for 24 hours.
- Membership duration and event-time affiliation influence corporation evidence (ignoring NPC corporations `< 2000000`).
- Characters with zero or sparse J-space killmails who belong to a high-confidence resident player corporation receive `corp_inferred_resident`, explicitly marked as indirect evidence.
- If direct and corporation evidence materially disagree, return `multiple_candidates` rather than forcing a single home.
- **Uncertainty rule:** Sparse direct and corporate data (or pure k-space activity) must return `unknown`, **never** `likely_nomad`. `likely_nomad` requires positive evidence of sustained J-space combat across many systems without a dominant home concentration.
- **Roaming resident rule:** A high-mobility pilot with strong repeated home evidence (direct or corroborated corporate residency) is classified `resident_with_roaming`, not nomadic.

### 8.3 Eviction assessment (Including Holding-Corp & Alliance Correlation)

**Precondition & Holding-Corp Correlation:**
In EVE wormholes, resident groups frequently anchor structures (`Astrahus`, `Fortizar`, `Keepstar`, `Raitaru`, `Azbel`, `Sotiyo`) inside an **alt holding corporation** (which has little or no combat history of its own) while living and fighting on their main PvP corporation(s). Therefore, when a qualifying structure (`high_residency` or `medium_utility`; single `low_poco_pos` POCO kills do not trigger evictions) is destroyed in an anchorable J-system, associate the eviction event with `affected_corporation_id` using this priority:
1. **Direct resident owner:** The victim corporation itself had meaningful prior residency in that J-system;
2. **Same-alliance resident:** The victim holding corporation shares an `alliance_id` with a current resident corporation in that J-system;
3. **Co-located resident / defender:** The destroyed structure is a `high_residency` Citadel or Engineering Complex (`Astrahus`, `Fortizar`, `Keepstar`, `Raitaru`, `Azbel`, `Sotiyo`) in a J-system that has an established current resident corporation (`corp_residency_scores`), especially if that resident corporation appears in `co_defender_corp_ids` or experiences a simultaneous post-loss activity collapse.

Evaluate configurable windows against the affected resident corporation(s), initially:

| Window | Use |
|---|---|
| 30–90 days before first loss | Baseline local activity, active weeks, utility losses, and coverage of the resident corp |
| Days 0–7 after | Immediate change; hold at `structure_lost` or `assessment_pending` (never conclude eviction yet) |
| Days 8–14 after | Short-term persistence/recovery (`assessment_pending` or early `possible_eviction` / `residency_maintained`) |
| Days 15–20 after | Continue observing a meaningful decline (`possible_eviction`) or recovery (`residency_maintained`) |
| Day 21 onward | Confirm `likely_evicted` only when the qualifying correlated resident has zero observed local active days after the loss, with adequate baseline and coverage; otherwise retain `possible_eviction` for reduced but continuing activity |
| Beyond day 30 | Longer-term confirmation and possible relocation |

Compare post-loss local active days, active pilots, losses/encounters, and persistence against the baseline while accounting for data coverage and the corporation’s normal killmail frequency. Weight `high_residency` structure losses (`Fortizar`, `Keepstar`, `Azbel`, `Sotiyo`, `Astrahus`, `Raitaru`) higher than `medium_utility` losses (`Athanor`, `Tatara`, `POS`). Independently look for sustained activity elsewhere as possible relocation evidence.

State rules:

| State | Minimum interpretation |
|---|---|
| `structure_lost` | Confirmed qualifying structure kill; no residency conclusion |
| `assessment_pending` | Insufficient post-loss time (<7–14 days) or insufficient ingestion coverage |
| `possible_eviction` | Meaningful local decline after loss, but post-loss window or evidence is incomplete |
| `likely_evicted` | At least 21 days since loss, zero observed local active days after the loss, and adequate pre-loss baseline plus post-loss coverage |
| `residency_maintained` | Continued or recovered local activity across subsequent weeks supports ongoing residency |
| `uncertain` | No established resident corp in system, weak pre-loss baseline, or poor data coverage |

Multiple related losses strengthen the event but never independently prove eviction on day 0. Attackers during an assault must not be treated as replacement residents without separately satisfying normal multi-week residency scoring. A `likely_evicted` conclusion closes the affected resident corporation's active `residency_history` period (`valid_to = last_loss_at`) and demotes corporation-derived current homes for its characters to `former_probable_resident` or `unknown`; strong post-loss direct character evidence remains visible.

## 9. API contract

Prefix all endpoints with `/api/v1`. Return UTC ISO-8601 timestamps, stable IDs, report/config versions, and machine-readable evidence objects. Use pagination/cursors for lists and RFC 7807-style error responses.

| Method and path | Behavior |
|---|---|
| `GET /systems/{j_name}` | Validate J-name and return current/historical System intelligence report |
| `GET /systems/{j_name}/history` | Paginated residency and eviction history from `residency_history` and `eviction_events` |
| `GET /characters/resolve?name=` | Resolve an EVE character by name via cached DB `ILIKE` or ESI `POST /universe/ids/` |
| `GET /characters/{character_id}` | Character home candidates, classification, mobility, corporation/eviction context |
| `GET /characters/{character_id}/history` | Historical candidate/home periods |
| `GET /healthz`, `GET /readyz` | Liveness/readiness including DB connectivity and ingestion/ESI circuit-breaker health; no sensitive details |
| `GET /auth/eve/login` | Start OAuth with state, PKCE (`S256`), and requested minimum scope (`esi-location.read_location.v1`) |
| `GET /auth/eve/callback` | Validate state/PKCE and EVE SSO v2 JWT against CCP JWKS, store encrypted token, redirect safely |
| `GET /me/characters` | Authorized characters available to the signed-in user |
| `POST /follow/sessions` | Create/enable a Follow session for an owned authorized character (sets `last_client_heartbeat_at`) |
| `GET /follow/sessions/{id}` | Owner-only current Follow status/report reference (refreshes `last_client_heartbeat_at` lease) |
| `DELETE /follow/sessions/{id}` | Stop Follow and immediately purge transient location state |

Example report fields: `observed_facts`, `inferences`, `confidence`, `evidence`, `coverage`, `as_of`, `score_version`, `limitations`. Do not expose raw OAuth tokens, private locations, or unredacted internal exceptions.

## 10. Security and privacy

- Implement EVE SSO v2 OAuth authorization-code flow with PKCE (`S256`), state validation, exact redirect allowlists, JWKS signature verification (`https://login.eveonline.com/.well-known/oauth-authorization-server`), and minimal requested scopes.
- Use single-flight locking (e.g., PostgreSQL row lock `SELECT ... FOR UPDATE` on `oauth_tokens`) during token refresh so concurrent Follow polls never race and invalidate refresh tokens.
- Encrypt tokens at rest with managed/rotatable keys (e.g., Fernet / AES-GCM); never log tokens, authorization codes, location responses, or secrets. Restrict decryption to Follow/auth workers.
- Authenticate all Follow endpoints and verify resource ownership server-side. Rate-limit login, search, and polling control endpoints.
- Poll only user-authorized characters with active sessions whose `last_client_heartbeat_at` lease is fresh (`<= 90 seconds`). Follow location data is strictly private, stored in isolated `private_follow` tables, excluded from public tables/scoring, not shareable, and purged when the session ends.
- Store/operate in UTC; use parameterized database access, input validation, CSRF protection where cookie authentication is used, secure cookies, strict CORS, security headers, and dependency/secrets scanning.
- Audit security-relevant actions without sensitive payloads: login, token revocation, Follow start/stop, and administrative recomputes.

## 11. Performance and operations

Initial targets (validate under real data): System report 100–300 ms; Character report 150–500 ms after resolution; first-time resolution 0.5–2 s; aggregate refresh 1–5 minutes; scoring refresh 15–30 minutes; Follow change detection about 5–10 seconds when ESI permits; steady-state PostgreSQL disk footprint ~300–800 MB for a 90–120 day rolling combat window.

Use indexes for external IDs, `killmails(solar_system_id, occurred_at)`, daily aggregate `(corporation_id, solar_system_id, day)` and `(character_id, solar_system_id, day)` keys, score lookup/rank paths, and active Follow-session polling. Cache immutable/report snapshots with explicit `as_of` timestamps; invalidate by aggregate/scoring version. Instrument ingestion lag, rejection/dedup rates, partition disk usage, scoring duration, report latency, ESI error-limit remaining (`X-ESI-Error-Limit-Remain`), and Follow poll freshness.

## 12. Phased implementation plan & verification gates

Coding agents must implement the system incrementally and pass each phase’s verification gate against a **real PostgreSQL instance and real external API fixtures** before advancing.

### Phase 0 — Foundation & Live API Probe
- Repository, Docker Compose, PostgreSQL migrations (with monthly partitioning on combat/daily tables, no FKs from permanent tables to partitioned `killmails`, and `private_follow` schema isolation), configuration/secrets conventions, lint/type/test baseline.
- **Verification Gate 0:** Run a live probe script to fetch and inspect real CCP SDE wormhole metadata, 1 real EVE Ref `.tar.bz2` sample, 1 real zKillboard R2Z2 `sequence.json` sample, and real ESI `POST /universe/names/` and `POST /universe/ids/` responses. Populate all ~2,604 J-systems into `wormhole_systems`, marking Thera non-anchorable but NPC-station resident-eligible and marking shattered/C13 systems without NPC stations residency-ineligible; prove via an integration test that PostgreSQL rejects k-space `solar_system_id` inserts.

### Phase 1 — Streaming Historical & Live Ingestion + Bounded Storage
- Streaming EVE Ref `.tar.bz2` importer, daily post-midnight catch-up scheduler, zKillboard R2Z2 sequential poller, canonical normalization, deduplication, ship/structure classification, fault-tolerant `POST /universe/names/` batch resolver (with binary-split fallback on 400/404), central ESI error-budget circuit breaker, and partition retention manager.
- **Verification Gate 1:** Ingest at least 7–30 days of real EVE Ref archives + live R2Z2 updates without memory spikes or individual ESI calls. Verify deduplication idempotency, verify that a poisoned batch in `/universe/names/` splits and isolates bad IDs without failing the valid IDs, and verify that dropping an old `killmails` partition succeeds cleanly without FK errors.

### Phase 2 — System Intelligence & CLI Ground-Truth Check
- Daily aggregates (`corp_system_daily` with `active_pilot_ids` and NPC corp exclusion `>= 2000000`), pure corporation residency scoring (multi-week persistence, system concentration ratio, home-utility loss weighting, single-day attacker vs. victim rule, non-anchorable system guard), `residency_history` distillation, `/api/v1/systems/{j_name}` API, and React System Tab UI.
- **Verification Gate 2 (Ground-Truth CLI Gate):** Run the scorer on real ingested J-space data and output a CLI verification summary across real wormholes confirming:
  1. Known active resident corporations rank #1 in their home wormhole;
  2. Large roaming hunter corporations are classified as *visitors* (not residents) in wormholes they merely rolled into;
  3. Quiet farm/indy wormholes with recurring weekly utility/ratting losses identify their resident corp;
  4. Thera (`solar_system_id = 31000005`) can return evidence-based permanent residents despite being non-anchorable; shattered/C13 systems without NPC stations report zero permanent residents; and zero NPC starter corps (`< 2000000`) appear in residency scores.

### Phase 3 — Character Intelligence
- On-demand ESI name/character resolution (`POST /universe/ids/` and `GET /characters/{id}/corporationhistory/` with 24h caching and error-budget respect).
- Pure character candidate scoring, mobility profiles (`likely_resident`, `corp_inferred_resident`, `resident_with_roaming`, `likely_nomad`, `multiple_candidates`, `unknown`, `former_probable_resident`), `/api/v1/characters/*` API, and React Character Tab UI.
- **Verification Gate 3:** Verify against real characters: a resident pilot with roaming kills (`resident_with_roaming`), a zero-killmail alt in a resident wormhole player corp (`corp_inferred_resident`), a pilot in an NPC starter corp (evaluated on direct evidence only), and a k-space/inactive pilot (`unknown`, never `likely_nomad`).

### Phase 4 — Eviction Intelligence
- Structure-loss tier classification (`high_residency`, `medium_utility`, `low_poco_pos`), holding-corp/alliance/defender correlation, event grouping, baseline/post-loss multi-window state machine, reassessment scheduler, `residency_history` closure, corp-inferred character home demotion, and System/Character UI integration.
- **Verification Gate 4:** Verify against real structure-loss killmails in the dataset that:
  1. Single losses start at `structure_lost`/`assessment_pending`;
  2. A `high_residency` structure owned by an alt holding corp in a resident corp's home hole properly correlates with the resident corp's post-loss activity;
  3. Sustained post-loss absence transitions to `possible_eviction`/`likely_evicted` and demotes indirect character homes, while continued activity transitions to `residency_maintained`;
  4. Single POCO kills (`low_poco_pos`) do not trigger false evictions.

### Phase 5 — EVE SSO v2 & Follow Tab
- Secure SSO v2 OAuth2+PKCE lifecycle, JWKS token verification, encrypted token storage with single-flight refresh locking, private location polling service (respecting 5s `Expires` and 90s client heartbeat lease TTL), k-space out-of-scope state, and React Follow Tab UI.
- **Verification Gate 5:** Verify PKCE/state rejection, single-flight token refresh under concurrent polls, automatic polling pause when client heartbeat expires (`> 90s`), k-space out-of-scope display, and automated query-isolation tests proving `private_follow` data cannot be accessed by public API/scoring modules.

### Phase 6 — Validation and Hardening
- Run full acceptance test suite against PostgreSQL, verify steady-state disk bounds, calibrate configurable weights, and verify Docker Compose end-to-end health.

## 13. Acceptance tests

### Data boundary, ingestion, and bounded storage

- A k-space, Pochven, or Abyssal killmail is rejected at the ingestion gate and by the PostgreSQL `wormhole_systems` foreign key, and cannot affect any score or report.
- A J-space killmail is idempotently stored once when received from both historical EVE Ref and live R2Z2 sources, retaining provenance.
- Re-running a date-range backfill does not duplicate participants, daily aggregates, structure losses, or reports.
- Ingesting 10,000+ killmails triggers **zero** individual `/characters/{id}` or `/corporations/{id}` ESI calls; entity names are resolved only via batched `POST /universe/names/`.
- When a `POST /universe/names/` batch contains an invalid/deleted ID, the resolver binary-splits the batch, resolves all valid IDs, and marks the invalid ID `unresolvable` without retrying it endlessly.
- When `X-ESI-Error-Limit-Remain` drops below threshold (`< 20`), the ESI client circuit-breaks background requests until reset.
- Dropping an expired monthly partition (`killmails`, `killmail_participants`, `*_system_daily`) succeeds without foreign-key constraint errors and preserves `residency_history`, `structure_loss_events`, and `eviction_events`.

### System and character intelligence

- A one-day 100-kill fleet spike (or offensive kills with zero local losses) ranks below sustained multi-week activity with local utility losses.
- A hunter corporation active across 20+ wormholes is classified as a visitor in its roaming targets due to the system concentration ratio, while remaining resident in its true home system.
- NPC corporations (`corporation_id < 2000000`) never appear as resident or visitor corporations, and never grant `corp_inferred_resident` to their members.
- Thera (`solar_system_id = 31000005`) may return current or historical residents when sustained evidence supports it despite `can_anchor_structures = false`; shattered/C13 systems without NPC stations never return current or historical resident corporations.
- System API separates current likely residents, historical residents, and visitors; all conclusions carry `as_of`, confidence, and evidence/coverage.
- A no-killmail character in a strongly resident long-term player corporation receives `corp_inferred_resident`, visibly marked indirect.
- Sparse direct and corporate data (or k-space-only history) returns `unknown`, never `likely_nomad`.
- A roaming character with strong repeated home evidence is classified `resident_with_roaming`.
- Changing scoring configuration produces versioned recomputation without overwriting historical score provenance.

### Eviction intelligence

- One qualifying J-space structure-loss kill creates `structure_lost` or `assessment_pending` during days 0–7, never `likely_evicted` on its own.
- Losing only a `low_poco_pos` structure (e.g., a Customs Office) without a Citadel, Engineering Complex, Refinery, or POS Control Tower does not trigger an eviction assessment.
- A `high_residency` Citadel/EC structure loss owned by an alt holding corp in a system with an established resident corporation evaluates post-loss residency impact against that resident corporation (via alliance match or co-located defender/system residency correlation).
- Related multiple structure losses in the same system group into one event while each underlying loss remains queryable in `structure_loss_events`.
- Adequate pre-loss activity plus 21 days of zero observed post-loss local activity and coverage advances through `possible_eviction` to `likely_evicted`; reduced but continuing activity remains `possible_eviction`.
- Continued/recovered local activity across subsequent weeks yields `residency_maintained`.
- Weak baseline or poor coverage yields `uncertain`/`assessment_pending`.
- Attackers from an eviction are not labelled residents unless independent normal multi-week residency scoring qualifies them.
- A `likely_evicted` corporation converts a purely corporate character-current-home conclusion to `former_probable_resident` or `unknown`; strong post-loss direct evidence remains represented.

### SSO and Follow

- OAuth callback rejects invalid/missing state, invalid PKCE verifier, or invalid JWT signature; tokens and location payloads never appear in logs or public API responses.
- Concurrent polling workers use single-flight locking when refreshing an expired OAuth token.
- If a Follow session receives no client heartbeat (`GET /follow/sessions/{id}`) for `> 90 seconds`, background ESI polling for that session pauses automatically.
- A user can see and control only their own authorized characters and Follow sessions.
- A J-space location change loads that system’s existing report; a k-space change shows only the out-of-scope state.
- Authorized location data in `private_follow` never appears in public report queries, public score tables, exports, or worker inputs outside Follow.

## 14. Implementation guidance for coding agents

1. **Read this file before changing product behavior;** treat hard invariants, non-goals, and phase verification gates as mandatory requirements.
2. **Probe real external APIs before coding integrations:** inspect real CCP SDE, EVE Ref `.tar.bz2`, zKillboard R2Z2 (`r2z2.zkillboard.com`), and ESI (`POST /universe/names/`, `POST /universe/ids/`) responses first; never hallucinate deprecated endpoints (`RedisQ`, CREST, XML, or `GET /search/`).
3. **Test against real PostgreSQL, not mocks or SQLite:** foreign keys, monthly range partitions (`PRIMARY KEY (killmail_id, occurred_at)`), partition `DROP TABLE` without FK blockage, `ON CONFLICT` upserts, and row locks must be tested against a real PostgreSQL instance.
4. **Build deterministic pure scoring functions first:** inject configuration, `as_of` clock, and pre-aggregated data structures so `residency`, `mobility`, and `evictions` rules can be unit-tested and validated via CLI on real wormhole data before wiring up the UI.
5. **Respect ESI limits and storage bounds:** never call per-entity ESI endpoints during ingestion; implement binary-split fallback on `POST /universe/names/`; stream archives in memory without unpacking whole tarballs to disk; keep combat tables partitioned with automated rolling cleanup.
6. **Preserve raw provenance and score versions:** never mutate historical conclusions in place when config weights change.
7. **Prefer explicit types/enums and structured evidence** over UI text parsing or magic status strings.
8. **Do not add private ESI structure access, k-space analysis, hidden-location tracking, or opaque ML** without an explicit approved specification revision.

## 15. Default initial parameters (configurable)

Keep all scoring and retention parameters in a versioned configuration file/table so they can be tuned without schema changes:

- **Rolling retention windows for the historical residency extension:** `raw_json` payload pruning = `14 days`; normalized combat and participants = newest `365` completed available archive days while tuning, then `90 days`; daily aggregates, archive coverage, and derived residency/eviction conclusions = newest `365` completed available archive days. Monthly partitions can temporarily retain extra physical days, but public history is clipped to the logical window.
- **Residency trailing window:** `90 days` primary window (with `30 day` recent activity check); minimum `2` distinct active weeks required for `likely_resident`; NPC corporation threshold `corporation_id >= 2000000`.
- **Eviction windows:** pre-loss baseline = `60 days` (min `30 days`); immediate hold = `0–7 days`; short-term = `8–14 days`; potential-eviction observation = `15–20 days`; eviction confirmation = `21+ days` with zero observed local activity; post-loss observation cap = `30 days`; structure grouping gap = `14 days`; co-defender battle window = `±6 hours`.
- **ESI & Follow parameters:** pause background ESI requests when `X-ESI-Error-Limit-Remain < 20`; bulk `/universe/names/` batch size = `1,000 IDs` (with binary-split fallback on 400/404); Follow poll interval = `5–6 seconds` (aligned with ESI `Expires` header); Follow client heartbeat lease TTL = `90 seconds`.

