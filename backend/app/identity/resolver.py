"""Fault-tolerant bulk name resolution for killmail entity placeholders."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from psycopg2.extensions import connection as Connection

from app.esi.client import EsiClient, EsiResponseError

CATEGORY_TABLES = {
    "character": ("characters", "character_id"),
    "corporation": ("corporations", "corporation_id"),
    "alliance": ("alliances", "alliance_id"),
}


@dataclass(frozen=True)
class EntityRef:
    category: str
    entity_id: int


@dataclass(frozen=True)
class ResolutionSummary:
    resolved: int = 0
    unresolvable: int = 0
    requests: int = 0

    def __add__(self, other: ResolutionSummary) -> ResolutionSummary:
        return ResolutionSummary(
            self.resolved + other.resolved,
            self.unresolvable + other.unresolvable,
            self.requests + other.requests,
        )


class ResolutionRepository(Protocol):
    def pending(self, limit: int) -> list[EntityRef]: ...
    def resolved(self, ref: EntityRef, name: str) -> None: ...
    def unresolvable(self, ref: EntityRef) -> None: ...
    def commit(self) -> None: ...


class PostgresResolutionRepository:
    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def pending(self, limit: int) -> list[EntityRef]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """SELECT category, entity_id FROM (
                     SELECT 'character' AS category, character_id AS entity_id FROM characters
                       WHERE resolution_status='pending' AND character_id > 0
                     UNION ALL
                     SELECT 'corporation', corporation_id FROM corporations
                       WHERE resolution_status='pending' AND corporation_id >= 2000000
                     UNION ALL
                     SELECT 'alliance', alliance_id FROM alliances
                       WHERE resolution_status='pending' AND alliance_id > 0
                   ) pending_entities ORDER BY category, entity_id LIMIT %s""",
                (limit,),
            )
            return [EntityRef(row[0], row[1]) for row in cursor.fetchall()]

    def _update(self, ref: EntityRef, *, status: str, name: str | None = None) -> None:
        table, id_column = CATEGORY_TABLES[ref.category]
        # Table and column come only from the fixed mapping above; values remain parameterized.
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE {table} SET name=%s, resolution_status=%s, resolved_at=now() WHERE {id_column}=%s AND resolution_status='pending'",
                (name, status, ref.entity_id),
            )

    def resolved(self, ref: EntityRef, name: str) -> None:
        self._update(ref, status="resolved", name=name)

    def unresolvable(self, ref: EntityRef) -> None:
        self._update(ref, status="unresolvable")

    def commit(self) -> None:
        self.connection.commit()


class BulkNameResolver:
    def __init__(self, client: EsiClient, repository: ResolutionRepository) -> None:
        self.client = client
        self.repository = repository

    def resolve_pending(self, *, batch_size: int = 1000) -> ResolutionSummary:
        if batch_size < 1 or batch_size > 1000:
            raise ValueError("batch_size must be between 1 and 1000")
        refs = self.repository.pending(batch_size)
        return self._resolve(refs)

    def _resolve(self, refs: Sequence[EntityRef]) -> ResolutionSummary:
        if not refs:
            return ResolutionSummary()
        # EVE IDs are globally unique, but deduplicate defensively before HTTP.
        by_id = {ref.entity_id: ref for ref in refs if ref.entity_id > 0}
        unique_refs = list(by_id.values())
        try:
            records = self.client.resolve_names([ref.entity_id for ref in unique_refs])
        except EsiResponseError as error:
            if error.status not in (400, 404):
                raise
            if len(unique_refs) == 1:
                self.repository.unresolvable(unique_refs[0])
                self.repository.commit()
                return ResolutionSummary(unresolvable=1, requests=1)
            middle = len(unique_refs) // 2
            left = self._resolve(unique_refs[:middle])
            right = self._resolve(unique_refs[middle:])
            return ResolutionSummary(
                left.resolved + right.resolved,
                left.unresolvable + right.unresolvable,
                left.requests + right.requests + 1,
            )

        returned: dict[int, dict[str, Any]] = {}
        for record in records:
            if isinstance(record, dict) and isinstance(record.get("id"), int):
                returned[record["id"]] = record
        resolved_count = 0
        unresolvable_count = 0
        for ref in unique_refs:
            record = returned.get(ref.entity_id)
            if (
                record is not None
                and record.get("category") == ref.category
                and isinstance(record.get("name"), str)
                and record["name"]
            ):
                self.repository.resolved(ref, record["name"])
                resolved_count += 1
            else:
                # A successful but incomplete/mismatched response must not loop forever.
                self.repository.unresolvable(ref)
                unresolvable_count += 1
        self.repository.commit()
        return ResolutionSummary(resolved_count, unresolvable_count, 1)
