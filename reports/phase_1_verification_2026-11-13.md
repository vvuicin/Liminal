# Phase 1 verification — 2026-11-13

## Verdict

Phase 1 is complete. Its ingestion, deduplication, identity-resolution,
partition-retention, reference-metadata, and container paths passed their
executable checks. CCP SDE remains authoritative for system identity and
celestial layout; Anoik v11 supplements it with permanent system-to-static
assignments and wormhole-type definitions.

## Automated gate

- Clean PostgreSQL 16 migrations through `0008_celestial_layout`.
- 32 backend tests passed against a dedicated clean PostgreSQL database.
- Ruff passed for backend application and tests.
- TypeScript checking and the Vite production build passed.
- Covered J-space FK rejection, duplicate upserts, binary-split poisoned ESI
  batches, ESI error-budget circuit breaking, old partition drops, permanent
  summary preservation, bounded maintenance, NPC-corporation exclusion, exact
  pilot arrays, and deterministic aggregate reruns.
- One upstream Starlette/httpx deprecation warning remains non-failing.

## Live-source gate

- CCP SDE build `3693310` loaded:
  - 2,604 J-space systems;
  - 53,925 type classifications;
  - zero missing wormhole classes after inheritance resolution;
  - 1,038 systems with secondary-sun effects;
  - Thera: class 12, non-anchorable, NPC stations, residency eligible;
  - 131,916 CCP layout records: 2,604 stars, 21,789 planets, 107,519
    moons, and Thera's four NPC stations, with zero missing type names and
    zero orphaned orbits; the SDE contains no J-space asteroid-belt rows.
- Anoik static dataset v11 loaded:
  - all 2,604 systems have one or more permanent static assignments;
  - 3,772 system/static assignments using 44 referenced codes;
  - 90 wormhole-type definitions and six effect-modifier definitions;
  - zero undefined static codes or missing static destination classes;
  - maximum three statics for a system;
  - Thera has `E587`, `Q063`, and `V898`;
  - J105934 follows the ordinary import path and has `W237`.
- Importing the same CCP/Anoik snapshots twice returned identical counts and
  only two provenance-ledger rows, proving idempotency.
- EVE Ref archives for 2026-11-05 through 2026-11-11 loaded:
  - daily J-space counts: 1,410; 1,282; 2,033; 2,505; 1,148; 1,273; 1,571;
  - total: 11,222 J-space killmails across seven UTC days;
  - exact replay stored zero additional killmails and recorded 11,222
    deduplicated attempts after the metric fix.
- Live R2Z2 polling advanced the persisted sequence cursor and rejected an
  out-of-scope event without inserting it into combat storage.
- Real ESI `POST /universe/names/` resolved a 100-ID batch in one request;
  ingestion itself made no ESI calls.
- Seven real days aggregated successfully, producing character/corporation
  rows and 394 permanent public structure-loss facts.

## Container and operations gate

- Backend `/api/v1/healthz`: HTTP 200.
- Backend `/api/v1/readyz`: HTTP 200 with PostgreSQL connectivity.
- Frontend root: HTTP 200.
- Worker started, polled R2Z2, refreshed operational state, and remained up.
- Manual maintenance completed and operational metric snapshots were present.
- Final rebuilt backend health and PostgreSQL readiness endpoints returned 200;
  the frontend returned 200 and the rebuilt worker remained operational.

## Defects discovered and fixed

1. Bulk `execute_values` ingestion counted only the final 100-row page when
   reporting accepted/deduplicated records. It now uses `RETURNING` across all
   pages, with a 105-row regression test.
2. The SDE importer did not inherit wormhole class from constellation/region,
   leaving 2,599 systems unclassified. It now resolves the documented
   system → constellation → region chain and imports secondary-sun effects.
3. The SDE type CLI parsed arguments during import; it now uses a guarded
   `main()` and passes worker-image smoke testing.
4. Wormhole statics were absent because CCP SDE does not publish system/static
   assignments. A validated, atomic Anoik bulk-reference importer now fills
   normalized static and wormhole-type tables while retaining the compatibility
   `wormhole_systems.statics` value.
5. Anoik v11 predates CCP's renaming of the five Drifter systems. The importer
   now joins strictly by immutable solar-system ID and never lets supplemental
   names overwrite current CCP names.
6. A wormhole type's general `static` flag cannot validate a system assignment:
   some types (for example `D792`) are normally wandering but are a permanent
   static for a particular system. The system-to-type assignment is therefore
   the authoritative relationship.

## Reference provenance

- CCP SDE build `3693310` SHA-256:
  `bed2099bc845ab9393a1ed58df6044c874c049ad667e59ad34796b5e72c4eb80`.
- Anoik v11 SHA-256:
  `3fd4f37d417d614cb6e878ed7ac703e6c1f31f45fe9a34d76811a60baf54697c`.
- URLs, versions, retrieval times, ETags, Last-Modified values, hashes, and
  record counts are persisted in `reference_imports`.

## Remaining risk

Anoik exposes the versioned bulk dataset publicly, but its site does not state
an explicit reuse license. This does not block local development or the Phase 2
engineering gate, but permission/licensing should be clarified before bundling
or redistributing the dataset in a public release. The importer consumes a
separately retrieved snapshot and preserves attribution/provenance; it does not
import Anoik's zKillboard activity or other dynamic intelligence.
