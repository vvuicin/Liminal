"""Stream type/group classification metadata from the official CCP SDE."""
from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg2.extensions import connection as Connection
from psycopg2.extras import execute_values

from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID, record_source_change

UTILITY_GROUPS = {
    "Blockade Runner",
    "Capsule",
    "Covert Ops",
    "Deep Space Transport",
    "Dreadnought",
    "Exhumer",
    "Expedition Frigate",
    "Hauler",
    "Heavy Interdiction Cruiser",
    "Industrial",
    "Industrial Command Ship",
    "Marauder",
    "Mining Barge",
    "Transport Ship",
}
RATTING_GROUPS = {"Dreadnought", "Marauder"}
RATTING_TYPES = {"Praxis"}
UPWELL_STRUCTURE_GROUPS = {"Citadel", "Engineering Complex", "Refinery"}


@dataclass(frozen=True)
class TypeClassification:
    type_id: int
    group_id: int
    category_id: int
    type_name: str
    group_name: str
    is_home_utility_signal: bool
    is_pod: bool
    is_ratting_ship: bool
    structure_tier: str | None


def english_name(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("en"), str):
        return value["en"]
    return ""


def classify_type(
    type_record: dict[str, Any],
    groups: dict[int, tuple[int, str]],
) -> TypeClassification | None:
    group_id = type_record.get("groupID")
    if not isinstance(group_id, int) or group_id not in groups:
        return None
    type_id = type_record.get("_key")
    if not isinstance(type_id, int):
        return None
    category_id, group_name = groups[group_id]
    type_name = english_name(type_record.get("name"))
    if not type_name:
        return None
    is_pod = group_name == "Capsule"
    is_ratting = group_name in RATTING_GROUPS or type_name in RATTING_TYPES
    is_utility = group_name in UTILITY_GROUPS or type_name in RATTING_TYPES
    structure_tier = None
    if category_id == 65 and group_name in UPWELL_STRUCTURE_GROUPS:
        structure_tier = "high_residency"
    elif category_id == 23 and group_name == "Control Tower":
        structure_tier = "medium_utility"
    elif "Customs Office" in type_name or (
        (category_id == 23 or group_name in {"Starbase", "Starbase Structure"})
        and "Control Tower" not in type_name
    ):
        structure_tier = "low_poco_pos"
    return TypeClassification(
        type_id,
        group_id,
        category_id,
        type_name,
        group_name,
        is_utility,
        is_pod,
        is_ratting,
        structure_tier,
    )


def iter_type_classifications(archive_path: Path) -> Iterator[TypeClassification]:
    with zipfile.ZipFile(archive_path) as archive:
        groups: dict[int, tuple[int, str]] = {}
        with archive.open("groups.jsonl") as lines:
            for line in lines:
                record = json.loads(line)
                group_id = record.get("_key")
                category_id = record.get("categoryID")
                group_name = english_name(record.get("name"))
                if isinstance(group_id, int) and isinstance(category_id, int) and group_name:
                    groups[group_id] = (category_id, group_name)
        with archive.open("types.jsonl") as lines:
            for line in lines:
                classification = classify_type(json.loads(line), groups)
                if classification:
                    yield classification


def upsert_type_classifications(
    connection: Connection,
    classifications: Iterator[TypeClassification],
    *,
    source_version: str,
    commit: bool = True,
) -> int:
    rows = [
        (
            item.type_id,
            item.group_id,
            item.category_id,
            item.type_name,
            item.group_name,
            item.is_home_utility_signal,
            item.is_pod,
            item.is_ratting_ship,
            item.structure_tier,
            source_version,
        )
        for item in classifications
    ]
    if not rows:
        return 0
    with connection.cursor() as cursor:
        # Classifications can update structure facts read by daily aggregation.
        # Follow its handoff-before-row-lock order for the entire transaction.
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute(
            """SELECT type_id,group_id,is_home_utility_signal,is_pod,
                      is_ratting_ship,structure_tier
               FROM eve_type_classifications WHERE type_id = ANY(%s)""",
            ([row[0] for row in rows],),
        )
        previous = {row[0]: row[1:] for row in cursor.fetchall()}
        changed_type_ids = [
            row[0] for row in rows
            if previous.get(row[0]) != (row[1], row[5], row[6], row[7], row[8])
        ]
        execute_values(
            cursor,
            """INSERT INTO eve_type_classifications
               (type_id,group_id,category_id,type_name,group_name,
                is_home_utility_signal,is_pod,is_ratting_ship,structure_tier,source_version)
               VALUES %s ON CONFLICT(type_id) DO UPDATE SET
                 group_id=EXCLUDED.group_id,category_id=EXCLUDED.category_id,
                 type_name=EXCLUDED.type_name,group_name=EXCLUDED.group_name,
                 is_home_utility_signal=EXCLUDED.is_home_utility_signal,
                 is_pod=EXCLUDED.is_pod,is_ratting_ship=EXCLUDED.is_ratting_ship,
                 structure_tier=EXCLUDED.structure_tier,
                 source_version=EXCLUDED.source_version,imported_at=now()""",
            rows,
            page_size=1000,
        )
        cursor.execute(
            """UPDATE killmail_participants participant SET
                 ship_group_id=classification.group_id,
                 is_home_utility_signal=classification.is_home_utility_signal
               FROM eve_type_classifications classification
               WHERE participant.ship_type_id=classification.type_id
                 AND (participant.ship_group_id IS DISTINCT FROM classification.group_id
                   OR participant.is_home_utility_signal IS DISTINCT FROM
                      classification.is_home_utility_signal)"""
        )
        if changed_type_ids:
            cursor.execute(
                """UPDATE structure_loss_events AS loss SET
                     structure_tier=classification.structure_tier
                   FROM eve_type_classifications AS classification
                   WHERE loss.structure_type_id=classification.type_id
                     AND loss.structure_type_id = ANY(%s)
                     AND classification.structure_tier IS NOT NULL
                     AND loss.structure_tier IS DISTINCT FROM classification.structure_tier
                   RETURNING loss.occurred_at::date""",
                (changed_type_ids,),
            )
            for (day,) in cursor.fetchall():
                record_source_change(connection, day, "classification")
            cursor.execute(
                """SELECT DISTINCT occurred_at::date FROM killmail_participants
                   WHERE ship_type_id = ANY(%s)""",
                (changed_type_ids,),
            )
            for (day,) in cursor.fetchall():
                record_source_change(connection, day, "classification")
    if commit:
        connection.commit()
    return len(rows)
