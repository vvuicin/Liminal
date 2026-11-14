# Task 9 — SDE type/group contract probe

**Probe date:** 2026-11-13 UTC  
**Observed build:** `3693310` (`2026-11-12T11:07:00Z`)

The live, read-only probe confirmed CCP's current build record at
`https://developers.eveonline.com/static-data/tranquility/latest.jsonl` and the
immutable JSONL archive URL pattern documented by CCP. The archive advertised
byte-range support and a content length of 99,832,965 bytes. The build's change
record contained the `types` dataset.

CCP's Static Data documentation confirms that integer-keyed JSONL records use
`_key`, and its official usage guide identifies `types` and `groups` as the
datasets used to map type IDs through group IDs to category IDs. Step 9 uses
only these public static records; it performs no ESI type or group calls.

Production import remains local/streamed from the immutable SDE ZIP and records
the SDE build as classification provenance.
