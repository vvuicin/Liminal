# Task 3 Report: Wormhole-System Metadata

## Status

Completed against CCP SDE build `3693310` plus Anoik bulk reference v11.

## Delivered

- Additive Alembic migration for the permanent `wormhole_systems` J-space
  metadata domain, including a J-space region constraint.
- Streaming JSONL-in-ZIP importer and CLI; the SDE is never extracted to disk.
- Explicit Thera rule: `solar_system_id = 31000005`, no J-code,
  non-anchorable, NPC-station-backed, and resident-eligible.
- Shattered/C13 systems are non-anchorable and residency-ineligible.
- Normalized CCP star/planet/moon/asteroid-belt/NPC-station hierarchy,
  positions, orbital relationships, physical attributes, and type names.
- Permanent system-to-static assignments, wormhole type attributes, effect
  modifiers, and reproducible source hashes/HTTP provenance.
- Static assignments describe destination classes/security categories only;
  they never claim to identify a live destination system.

## Real PostgreSQL verification

- Migration applied successfully.
- Imported `2,604` J-space systems.
- The database rejected a fake k-space metadata row using the J-space check
  constraint.
- Thera flags were queried directly after import.
- Imported 131,916 layout records, 90 wormhole types, and 3,772 static
  assignments. The layout includes Thera's four NPC stations; CCP currently
  publishes no J-space asteroid-belt rows.
- All 2,604 systems have statics; all 44 referenced codes resolve.
- A byte-identical second import preserved counts and provenance identities.

## Scope boundary

CCP remains authoritative for IDs, current names, classes, effects, and
celestial layout. Anoik is supplemental for static assignments/type attributes;
its explicit reuse license remains to be clarified before public redistribution.
