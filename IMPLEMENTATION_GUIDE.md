# Liminal — AI-Agent Implementation Guide

**Purpose:** Build Liminal incrementally, beginning with a reliable System Search product and preserving a foundation for later Character Search, eviction intelligence, and Follow mode.

**Authoritative product rules:** Read `EVE_INTEL_SPEC.md` and `AGENTS.md` before acting. If this guide conflicts with the specification, the specification wins.

## How to use this guide

Run one numbered task at a time. Do not ask an AI coding agent to combine major tasks or skip verification gates.

Start every implementation prompt with this instruction:

> Read `AGENTS.md` and `EVE_INTEL_SPEC.md` completely before changing anything. Inspect the repository first. Implement only this task, keep changes small, add or update tests, run the relevant checks, and finish by reporting: files changed, tests run, results, and unresolved risks. Do not change the product specification unless explicitly asked.

## Delivery roadmap

```text
Foundation
  -> System Search (first usable release)
  -> Character Search
  -> Eviction intelligence
  -> EVE SSO and Follow
  -> Hardening and public deployment
```

The first release ends after Task 13. It answers: **“Who likely lives in this wormhole system?”**

---

## First release: Foundation + System Search

### 1. Create the local application environment

> Set up the initial Liminal repository structure: React and TypeScript frontend, FastAPI backend, PostgreSQL service, background-worker service, Docker Compose configuration, environment-variable template, formatting/linting, test baseline, and a concise README with local startup instructions. Do not build product features yet.

**Done when:** all local services start and a health endpoint responds.

### 2. Probe live EVE data sources

> Create a small, safe probe tool that checks the real response formats for CCP SDE metadata, EVE Ref killmail archives, zKillboard R2Z2 sequence data, ESI bulk name resolution, and ESI name-to-ID resolution. Save small sanitized fixtures for tests. Do not build production ingestion yet. Document confirmed endpoints, payload fields, cache/rate-limit headers, and failures.

**Done when:** the project has test fixtures and a documented source-contract report.

### 3. Import wormhole-system metadata

> Implement the database migration and importer for J-space systems and celestial layout from CCP SDE, supplemented by a versioned bulk wormhole-reference source for permanent static assignments and wormhole-type attributes. Store J-name, system ID, region/constellation, class, effects and modifiers, static types and destination classes, stars/planets/moons/asteroid belts/NPC stations and orbital layout, shattered status, anchorability, NPC-station availability, residency-inference eligibility, and reproducible provenance. A static never identifies the currently spawned destination system. Apply the special rule: Thera is non-anchorable but resident-eligible because it has NPC stations; shattered/C13 systems without stations are residency-ineligible. Add tests.

**Done when:** J-space metadata imports correctly and k-space systems cannot enter the combat domain.

### 4. Implement the core database schema

> Implement the V2 core schema with Alembic migrations: entities, monthly-partitioned killmails and participants, daily aggregates, coverage records, residency history, and eviction records. Enforce the J-space foreign key. Follow the retention and foreign-key rules in the specification: permanent history must not depend on partitioned raw killmail tables. Test against real PostgreSQL, not SQLite.

**Done when:** migrations run from an empty database and an expired partition can be removed without breaking permanent history.

### 5. Build the historical archive importer

> Implement a resumable EVE Ref historical importer. Stream compressed archives without unpacking the full archive, discard non-J-space events immediately, normalize accepted killmails and participants, preserve provenance, and use idempotent upserts. Do not call ESI per killmail. Add tests using the saved fixtures.

**Done when:** a chosen historical period can be imported twice without duplicates or excessive disk/RAM use.

### 6. Add live updates and daily catch-up

> Implement the zKillboard R2Z2 live updater using the current sequence endpoint, plus a daily EVE Ref catch-up job that fills missed data after midnight UTC. Add source-coverage tracking so missing days are detectable. Do not use deprecated RedisQ or other deprecated EVE APIs.

**Done when:** live and archive paths overlap safely, and coverage reports show whether every recent day was imported.

### 7. Add batch ESI identity resolution

> Implement asynchronous entity resolution. Store character, corporation, and alliance IDs immediately as pending; resolve names using bulk ESI endpoints only. Use batches of up to 1,000 IDs and recursively split failed batches to isolate invalid or deleted IDs. Add the shared ESI error-budget circuit breaker. Do not make individual ESI requests during ingestion.

**Done when:** one invalid ID does not block valid IDs and a low ESI error budget pauses background work.

### 8. Add retention and observability

> Implement automated future-partition creation, raw-payload pruning, rolling combat-data retention, and operational metrics: ingestion lag, deduplication count, rejected events, coverage gaps, partition size, and ESI error budget. Preserve long-term residency and eviction summaries.

**Done when:** a retention run safely removes old temporary data while keeping intelligence history intact.

### 9. Build daily activity aggregates

> Build deterministic daily activity aggregation from imported J-space killmails. Produce corporation and character system/day records, recurring-pilot sets, local losses, utility-ship signals, structure-loss facts, and source coverage. Exclude NPC corporations from corporation aggregates but retain direct character observations.

**Done when:** aggregate results reconcile with known fixture killmails.

### 10. Implement corporation residency scoring

> Implement the pure deterministic corporation-residency scoring functions described in the specification. Include multi-week persistence, system concentration, recurring pilots, home-utility losses, one-day attacker exclusion, NPC-corporation exclusion, and Thera/shattered special rules. Return structured evidence and score-version metadata. Do not build the UI yet.

**Done when:** unit tests cover residents, roaming hunters, farm systems, NPC corps, Thera, and shattered systems.

### 11. Create the ground-truth CLI verifier

> Build a CLI command that runs residency scoring against real imported data and prints an explainable report for chosen J-systems. Use it to verify known resident holes, roaming groups, quiet utility-loss systems, Thera residents, and shattered systems. Record test cases without exposing private data.

**Done when:** the CLI demonstrates that the scorer distinguishes residents from visitors on real data.

### 12. Build the System Intelligence API

> Implement the System Intelligence API. It must validate J-system input and return metadata, likely residents, visitors, historical residency, evidence, confidence, coverage, and report timestamp. Keep it read-only and fast by using precomputed data.

**Done when:** API tests cover valid J-systems, malformed inputs, resident-eligible Thera, and residency-ineligible shattered systems.

### 13. Build the System Search screen

> Build the React System Search screen for Liminal. A user enters a J-system and sees a plain-language report with likely residents, visitors, confidence, evidence, historical occupancy, data freshness, and limitations. Use the Liminal visual direction: dark industrial/tactical interface, readable evidence-first panels, restrained amber/olive/sand signals. Do not implement eviction UI yet.

**Done when:** a non-technical user can search a system and understand the result without reading raw data.

---

## Later module: Character Search

### 14. Implement character resolution and history

> Implement cached character-name resolution using the approved ESI name-to-ID endpoint, plus on-demand corporation-history retrieval with safe caching and error-budget handling. Do not infer a home yet.

**Done when:** valid, ambiguous, and missing names are handled clearly and repeated lookups use the cache.

### 15. Implement character home and mobility scoring

> Implement pure deterministic character scoring. Combine direct J-space evidence with eligible player-corporation residency; exclude target-character evidence from corporation corroboration where practical. Support likely resident, corporation-inferred resident, resident with roaming, likely nomad, multiple candidates, former probable resident, and unknown. NPC-corporation characters must be evaluated from direct evidence only.

**Done when:** tests cover an NPC-corp scanning alt, a quiet player-corp alt, a resident roamer, a true nomad, and a Pochven-only player returning unknown.

### 16. Build the Character API and screen

> Implement the Character API and React screen. Show ranked candidates, classification, direct versus indirect evidence, mobility, relevant corporation status, uncertainty, and historical changes. Clearly state that non-J-space activity is outside scope.

**Done when:** the result is understandable without exposing internal score formulas.

---

## Later module: Eviction intelligence

### 17. Classify and correlate structure losses

> Implement player-structure-loss detection and tiers: high-residency, medium-utility, and low-POCO/POS. Add holding-corporation correlation using resident-owner history, alliance relationship, and co-defender activity. A single POCO loss must not initiate an eviction assessment.

**Done when:** fixtures demonstrate direct-owner and holding-corp structure-loss cases.

### 18. Implement the eviction state machine

> Implement eviction-event grouping and reassessment. Compare pre-loss baseline with post-loss activity over the specified windows; account for coverage; support structure lost, pending, possible eviction, likely evicted, residency maintained, and uncertain. Update historical residency and corporation-derived character conclusions only when justified.

**Done when:** tests prove one loss never means eviction, sustained absence can become likely evicted, and recovered activity becomes residency maintained.

### 19. Add eviction output to the interface

> Add eviction information to System and Character views. Show observed structure loss separately from inferred eviction status, evidence timeline, confidence, and limitations. Never present a structure loss as a confirmed eviction.

**Done when:** the interface makes the fact-versus-inference distinction obvious.

---

## Later module: EVE SSO and Follow

### 20. Implement EVE SSO and token security

> Implement EVE SSO v2 authorization-code login with PKCE, state validation, JWKS verification, encrypted token storage, minimum location scope, resource ownership checks, and single-flight token-refresh locking. Add security tests.

**Done when:** invalid callback state, bad PKCE, invalid signatures, and concurrent refreshes are safely handled.

### 21. Implement Follow mode

> Implement private Follow sessions. Poll only the user-authorized character, respect ESI caching, pause polling after the documented browser-heartbeat lease, and stop on revocation or logout. For J-space, load the existing System report; for non-J-space, show an out-of-scope result. Keep all Follow tables in the isolated private schema.

**Done when:** automated tests prove private location data cannot reach public APIs, scores, exports, or workers.

---

## Finish and deployment

### 22. End-to-end test and hardening pass

> Run the full acceptance suite against real PostgreSQL and real-source fixtures. Test source outages, deduplication, partition drops, privacy isolation, rate limiting, API errors, and Docker startup from a clean machine state. Fix only verified defects.

**Done when:** every applicable acceptance test passes and known limitations are documented.

### 23. Prepare for deployment

> Prepare a production deployment package: environment documentation, secrets checklist, backups, migration procedure, health checks, monitoring, retention jobs, rollback procedure, and a private-beta launch checklist. Do not deploy without explicit approval.

**Done when:** another person can follow the documentation to operate the service safely.

## User intervention points

The project owner should intervene after Task 13 with known resident, roaming, farm-hole, Thera, and shattered-system examples to validate scoring. EVE SSO credentials are only required before Task 20. Hosting, domain, and public-release decisions are only required before Task 23.
