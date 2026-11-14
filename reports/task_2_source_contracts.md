# Task 2 — Live Source Contract Probe

**Probe date:** 2026-11-13 UTC  
**Status:** completed with public, read-only requests

## Confirmed sources

| Source | Confirmed contract | Implementation consequence |
|---|---|---|
| CCP SDE | `latest.jsonl` is JSON Lines and returns an `sde` record with `buildNumber` and `releaseDate`. Build-specific JSONL archives are available at `eve-online-static-data-<build>-jsonl.zip`. ETag, Last-Modified, byte ranges, and five-minute cache headers were present. | Fetch the lightweight build record before any SDE import; use the immutable build URL and persist the build/version provenance. |
| EVE Ref | Daily archives are at `/killmails/<year>/killmails-YYYY-MM-DD.tar.bz2`. A sampled archive contained tar members named `killmails/<killmail_id>.json`; each JSON object included `killmail_id`, `killmail_hash`, `killmail_time`, `solar_system_id`, `victim`, and `attackers`. | Stream the tar+bzip2 archive, filter by cached J-space IDs before normalization, and retain source URL plus payload hash. |
| zKillboard R2Z2 | `GET /ephemeral/sequence.json` returned `{ "sequence": <integer> }`; `GET /ephemeral/<sequence>.json` returned an envelope with `killmail_id`, `hash`, and nested `esi` killmail data. | Poll sequentially and deduplicate after extracting the nested ESI killmail. Do not use RedisQ. |
| ESI bulk names | `POST /latest/universe/names/` accepts a root JSON array of IDs and returned `{category,id,name}` objects. | Batch numeric IDs only; retain `X-ESI-Error-Limit-Remain` and `X-ESI-Error-Limit-Reset` in the shared client. |
| ESI bulk IDs | `POST /latest/universe/ids/` accepts a root JSON array of names and returned category-keyed result arrays, e.g. `regions`. | Use it for character-name resolution; do not use the removed search endpoint. |

## Observed safeguards and failures

- The R2Z2 source is public, GET-only, and its response advertises `Cache-Control: no-store`; the probe captured a current sequence and one event only.
- Both ESI probes returned the error-budget headers at an error budget of `100`. Production background work must pause when the remaining value is below `20`.
- An initial EVE Ref probe using the current calendar date returned `404`: the index had published archives only through 2026-11-10. The probe therefore selects a date listed by the archive index, rather than assuming same-day availability.
- Fixtures redact IDs and hashes. They demonstrate format, not data coverage or a residency conclusion.

## Artifacts

- Repeatable probe: `scripts/probe_sources.py`
- Sanitized fixtures: `tests/fixtures/source_contracts/`

## Non-goals

No ingestion pipeline, ESI client, database import, scoring, or private ESI
access was implemented in this task.
