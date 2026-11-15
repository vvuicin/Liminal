# Liminal — Agent Instructions

## Authoritative specification

Read `EVE_INTEL_SPEC.md` before implementing, reviewing, or changing Liminal behavior. It is the authoritative product and implementation specification for this project. For task sequencing and ready-to-use prompts, read `IMPLEMENTATION_GUIDE.md`.

## Communication while working

- Do not write interim messages while thinking or executing a task. Do not narrate internal thinking, routine tool calls, or execution steps.
- If a higher-priority instruction requires an update, keep it to the minimum necessary. Give the complete outcome in the final response.

## Hard invariants & requirements that must be preserved

- **J-space combat only:** Analyze public wormhole (J-space, regions `11000001`–`11000033`) combat only. Do not ingest, store, score, or report k-space, Pochven, or Abyssal combat. Enforce a PostgreSQL foreign key from `killmails.solar_system_id` to `wormhole_systems.solar_system_id`.
- **Thera, shattered systems & NPC Corp Exclusion:**
  - Flag Thera (`solar_system_id = 31000005`; Thera has no J-code) with `can_anchor_structures = false` **and** `has_npc_stations = true`. Thera is eligible for permanent residency inference from sustained activity because players can live from its NPC stations; only player-structure-based residency and eviction signals are unavailable there.
  - Flag C13 and other shattered wormholes with `can_anchor_structures = false` and `residency_inference_allowed = false`; never infer permanent residents in those systems solely from combat activity.
  - Exclude NPC corporations (`corporation_id < 2000000`, e.g., starter corps and Sleeper/Drifter entities) from `corp_system_daily`, `corp_residency_scores`, and `corp_inferred_resident`. Characters in NPC corps are scored strictly on direct character evidence.
- **Zero individual ESI calls during ingestion & Fault-tolerant batch resolution:**
  - Never call individual character/corporation ESI endpoints inside the killmail ingestion or normalization pipeline. Store numeric IDs from killmails directly (`resolution_status = 'pending'`).
  - Resolve missing names asynchronously in batches of up to 1,000 via `POST /universe/names/` with **binary-split fallback** on HTTP `400`/`404` (isolating invalid/deleted IDs and marking them `unresolvable` so one bad ID never fails a batch or loops forever).
  - Resolve character names to IDs via `POST /universe/ids/` (never use the removed `GET /search/` ESI endpoint).
- **Central ESI error-limit circuit breaker:** Route all ESI calls through a single client that checks `X-ESI-Error-Limit-Remain` and pauses background work when `< 20` to prevent IP bans.
- **Bounded disk footprint & Partition FK rules:**
  - Stream EVE Ref `.tar.bz2` archives in memory without unpacking full archives to disk, and run a daily post-midnight UTC catch-up job to heal any gap between live R2Z2 and EVE Ref daily bundles.
  - Prune `raw_json` payloads after short-term validation (7–14 days), and partition `killmails` (`PRIMARY KEY (killmail_id, occurred_at)`), `killmail_participants`, and `*_system_daily` by month so expired partitions (default >90–120 days) can be dropped cleanly.
  - **Never** declare foreign keys from permanent tables (`structure_loss_events`, `eviction_events`, `residency_history`) to the partitioned `killmails` table, so `DROP TABLE` on expired partitions never fails.
  - Store `active_pilot_ids BIGINT[]` on `corp_system_daily` (and `corporation_id` on `character_system_daily`) so exact multi-week unique pilot counts (`COUNT(DISTINCT pilot_id)`) work without scanning raw `killmail_participants`.
  - **Historical residency extension:** The approved rolling picture covers the newest 365 completed available EVE Ref archive days. During scoring/eviction tuning, `HISTORY_TUNING_MODE=true` retains normalized combat and participants for that rolling window so it can be replayed; raw JSON still expires after 14 days. After tuning, `HISTORY_TUNING_MODE=false` returns detailed combat to the 90-day window, while daily aggregates, archive coverage, and derived history continue to roll over 365 completed archive days. Derived conclusions older than the rolling window expire. This scoped rule supersedes the earlier 90/180-day defaults above.
- **Wormhole scoring & Holding-Corp Eviction realism:**
  - Require a **system concentration ratio** (to prevent roaming PvP hunter corps from ranking as residents of dozens of wormholes), weight **multi-week persistence** and **home-utility losses** (rolling ships, haulers/Epithals, scanners, pods, ratters) over raw one-day fleet kill counts, and assign `0` residency score to single-day offensive-only attackers.
  - Separate structure losses into tiers (`high_residency`, `medium_utility`, `low_poco_pos`). Correlate `high_residency` structure losses (`Astrahus`, `Fortizar`, `Keepstar`, `Raitaru`, `Azbel`, `Sotiyo`) owned by **alt holding corps** with the system's resident PvP corporation via alliance match, co-defender battle participation (`±6h`), or established system residency.
- **No private structure discovery:** Do not implement private structure enumeration or ESI structure inventory access. Treat public qualifying structure-destruction killmails as eviction evidence only; destruction alone never proves eviction on day 0.
- **Strict Follow privacy boundary & Heartbeat Lease TTL:** Keep Follow-location tables (`private_follow` schema) strictly isolated. Never join, log, export, or feed Follow location data into public intelligence datasets, scores, or reports. Use single-flight row locking when refreshing OAuth tokens, and automatically pause ESI location polling if the client browser heartbeat (`last_client_heartbeat_at`) is older than `90 seconds`.
- **Preserve uncertainty & provenance:** Keep raw observations, derived features, and inferred conclusions separate, versioned, and explainable. Lack of killmails is not proof of absence; sparse or k-space-only data must return `unknown`, never `likely_nomad`.
- **Reference metadata authority:** Treat CCP SDE as authoritative for system identity, hierarchy, effects, and celestial layout. Treat Anoik's versioned bulk reference dataset as supplemental for permanent system-to-static assignments and wormhole-type attributes. A static describes a connection type and destination class/security category, never the currently spawned destination system. Thera is the only named-system exception; do not special-case ordinary named J-systems.

## Mandatory implementation & verification workflow

- **Probe live APIs before coding integrations:** Before writing ingestion or ESI code, run a small probe script to inspect real responses from CCP SDE, EVE Ref (`data.everef.net`), zKillboard R2Z2 (`r2z2.zkillboard.com/ephemeral/sequence.json`), and ESI (`POST /universe/names/`, `POST /universe/ids/`). Never use deprecated APIs (`RedisQ`, CREST, XML, `GET /search/`).
- **Pure scoring functions + CLI ground-truth gate:** Implement `residency`, `mobility`, and `evictions` math as pure deterministic functions first and validate them via CLI against real ingested J-space data (checking known resident holes, roaming hunter corps, farm holes, shattered holes, NPC starter corps, and real holding-corp structure losses) before wiring up the UI.
- **Test against real PostgreSQL:** Make database migrations additive and test foreign keys, monthly partitions, partition drops, deduplication (`ON CONFLICT`), and privacy boundaries against a real PostgreSQL instance (not SQLite or mock-only tests).
- `sources/` contains synced reference material (if present). Do not edit, rename, move, or delete anything under it.
- Do not introduce ML/AI-based scoring without an explicit update to the specification.

