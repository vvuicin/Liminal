"""Streaming, J-space-only EVE Ref archive importer; never calls ESI."""
from __future__ import annotations

import bz2
import hashlib
import json
import tarfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, BinaryIO

from psycopg2.extensions import connection as Connection
from psycopg2.extras import execute_values

from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID, record_source_change

from app.observability.metrics import record_ingestion_result


@dataclass
class ArchiveStats:
    rejected: int = 0


@dataclass(frozen=True)
class NormalizedKillmail:
    killmail_id: int
    occurred_at: datetime
    solar_system_id: int
    killmail_hash: str
    payload_hash: str
    raw_json: dict[str, Any]
    participants: list[tuple[Any, ...]]


def normalize(payload: dict[str, Any], jspace_ids: set[int]) -> NormalizedKillmail | None:
    system_id = payload.get("solar_system_id")
    if system_id not in jspace_ids:
        return None
    occurred_at = datetime.fromisoformat(payload["killmail_time"])
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    participants: list[tuple[Any, ...]] = []
    victim = payload["victim"]
    participants.append((0, "victim", victim.get("character_id"), victim.get("corporation_id"), victim.get("alliance_id"), victim.get("ship_type_id"), victim.get("corporation_id"), victim.get("alliance_id")))
    for index, attacker in enumerate(payload.get("attackers", []), start=1):
        participants.append((index, "final_blow" if attacker.get("final_blow") else "attacker", attacker.get("character_id"), attacker.get("corporation_id"), attacker.get("alliance_id"), attacker.get("ship_type_id"), attacker.get("corporation_id"), attacker.get("alliance_id")))
    return NormalizedKillmail(payload["killmail_id"], occurred_at, system_id, payload["killmail_hash"], hashlib.sha256(canonical).hexdigest(), payload, participants)


def iter_archive(
    stream: BinaryIO,
    jspace_ids: set[int],
    stats: ArchiveStats | None = None,
    *, expected_day: date | None = None,
) -> Iterator[NormalizedKillmail]:
    seen = set()
    with bz2.BZ2File(stream) as decoded, tarfile.open(fileobj=decoded, mode="r|") as archive:
        for member in archive:
            if not member.isfile():
                continue
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            payload = json.load(extracted)
            if expected_day is not None:
                try:
                    occurred_at = datetime.fromisoformat(payload["killmail_time"])
                    kill_id = payload["killmail_id"]
                    system_id = payload["solar_system_id"]
                    if (occurred_at.tzinfo is None or occurred_at.astimezone(UTC).date() != expected_day
                            or type(kill_id) is not int or kill_id <= 0 or kill_id in seen
                            or type(system_id) is not int or system_id <= 0):
                        raise ValueError("EVE Ref killmail ID, system, or UTC date is invalid")
                    seen.add(kill_id)
                except (KeyError, TypeError) as error:
                    raise ValueError("Malformed EVE Ref archive killmail") from error
            try:
                event = normalize(payload, jspace_ids)
            except (AttributeError, KeyError, TypeError) as error:
                raise ValueError("Malformed EVE Ref archive killmail") from error
            if event:
                yield event
            elif stats is not None:
                stats.rejected += 1
        # tar ends before the bzip2 checksum. Finish decompression before
        # publishing any facts or coverage, including for an all-K-space day.
        while decoded.read(65536):
            pass


def _upsert_entities(connection: Connection, events: Iterable[NormalizedKillmail]) -> list[NormalizedKillmail]:
    batch = list(events)
    characters, corporations, alliances = set(), set(), set()
    for event in batch:
        for _, _, character_id, corporation_id, alliance_id, *_ in event.participants:
            if character_id: characters.add(character_id)
            if corporation_id: corporations.add(corporation_id)
            if alliance_id: alliances.add(alliance_id)
    with connection.cursor() as cursor:
        if characters:
            execute_values(cursor, "INSERT INTO characters(character_id) VALUES %s ON CONFLICT DO NOTHING", [(item,) for item in characters])
        if corporations:
            execute_values(cursor, "INSERT INTO corporations(corporation_id,is_npc) VALUES %s ON CONFLICT DO NOTHING", [(item, item < 2000000) for item in corporations])
        if alliances:
            execute_values(cursor, "INSERT INTO alliances(alliance_id) VALUES %s ON CONFLICT DO NOTHING", [(item,) for item in alliances])
    return batch


def _type_classifications(
    connection: Connection,
    events: Iterable[NormalizedKillmail],
) -> dict[int, tuple[int, bool]]:
    type_ids = {
        participant[5]
        for event in events
        for participant in event.participants
        if participant[5] is not None
    }
    if not type_ids:
        return {}
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT type_id,group_id,is_home_utility_signal
               FROM eve_type_classifications WHERE type_id = ANY(%s)""",
            (list(type_ids),),
        )
        return {row[0]: (row[1], row[2]) for row in cursor.fetchall()}


def ingest(
    connection: Connection,
    events: Iterable[NormalizedKillmail],
    source_key: str,
    *,
    source_name: str = "everef",
    commit: bool = True,
) -> int:
    # Consume/parse archive input before holding the database handoff lock.
    batch = list(events)
    if not batch: return 0
    with connection.cursor() as cursor:
        # Partition DDL and entity/participant writes must follow the same lock
        # order as daily aggregation and all other source-fact writers.
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
    batch = _upsert_entities(connection, batch)
    months = {event.occurred_at.date().replace(day=1) for event in batch}
    classifications = _type_classifications(connection, batch)
    killmails = [(e.killmail_id,e.occurred_at,e.solar_system_id,e.killmail_hash,source_name,source_key,e.payload_hash,"v1",json.dumps(e.raw_json)) for e in batch]
    participants = []
    for event in batch:
        for participant in event.participants:
            group_id, utility = classifications.get(participant[5], (None, False))
            participants.append(
                (
                    event.killmail_id,
                    event.occurred_at,
                    *participant[:6],
                    group_id,
                    utility,
                    *participant[6:],
                )
            )
    with connection.cursor() as cursor:
        # Archives and a resumed live cursor can cross a month boundary.  Create
        # only the partitions actually required before attempting the upsert.
        for month in months:
            cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (month,))
        inserted_rows = execute_values(
            cursor,
            """INSERT INTO killmails
               (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
                source_key,payload_hash,normalized_version,raw_json)
               VALUES %s ON CONFLICT(killmail_id,occurred_at) DO NOTHING
               RETURNING killmail_id,occurred_at""",
            killmails,
            template="(%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
            fetch=True,
        )
        inserted = len(inserted_rows)
        execute_values(cursor, "INSERT INTO killmail_participants(killmail_id,occurred_at,participant_index,role,character_id,corporation_id,alliance_id,ship_type_id,ship_group_id,is_home_utility_signal,event_corporation_id,event_alliance_id) VALUES %s ON CONFLICT DO NOTHING", participants)
    for day in {occurred_at.date() for _, occurred_at in inserted_rows}:
        record_source_change(connection, day, "combat")
    record_ingestion_result(
        connection,
        source_name=source_name,
        seen=len(batch),
        accepted=inserted,
        deduplicated=len(batch) - inserted,
        last_event_at=max(event.occurred_at for event in batch),
    )
    if commit:
        connection.commit()
    return len(batch)
