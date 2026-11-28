"""Nonblocking, fail-closed refresh of the local Anoik and CCP references."""
from __future__ import annotations

import logging
import tempfile
from collections.abc import Callable
from pathlib import Path

from psycopg2.extensions import connection as Connection

from app.activity.aggregates import aggregate_day
from app.bootstrap.first_run import (
    BootstrapSettings,
    DownloadedArtifact,
    _download,
    fetch_anoik,
    fetch_ccp_sde,
    parse_ccp_build_number,
)
from app.history.source_revisions import record_source_change
from app.importers.sde_types import (
    TypeClassification,
    iter_type_classifications,
    upsert_type_classifications,
)
from app.importers.sde_wormholes import WormholeSystem, iter_wormhole_systems
from app.importers.wormhole_reference import (
    SourceProvenance,
    import_ccp_reference,
    load_anoik_payload,
)
from app.reference_data.importer import _database_systems, import_anoik_catalog

logger = logging.getLogger(__name__)


def _system_scoring_fields(system: WormholeSystem) -> tuple[bool, bool, bool, bool]:
    return (
        system.is_shattered, system.can_anchor_structures,
        system.has_npc_stations, system.residency_inference_allowed,
    )


def _type_scoring_fields(item: TypeClassification) -> tuple[bool, bool, bool, str | None]:
    return (
        item.is_home_utility_signal, item.is_pod, item.is_ratting_ship,
        item.structure_tier,
    )


_NO_SCORING_SIGNAL = (False, False, False, None)


def scoring_reference_changed(
    previous_systems: dict[int, WormholeSystem],
    previous_types: dict[int, TypeClassification],
    new_systems: list[WormholeSystem],
    new_types: list[TypeClassification],
    *,
    used_type_ids: set[int] | None = None,
) -> bool:
    """Ignore names, geometry and type changes absent from retained J-space facts."""
    previous_scoring = {key: _type_scoring_fields(item) for key, item in previous_types.items()}
    new_scoring = {item.type_id: _type_scoring_fields(item) for item in new_types}
    compared_ids = previous_scoring.keys() | new_scoring.keys() if used_type_ids is None else used_type_ids
    return (
        {item.solar_system_id: _system_scoring_fields(item) for item in new_systems}
        != {key: _system_scoring_fields(item) for key, item in previous_systems.items()}
        or any(previous_scoring.get(type_id, _NO_SCORING_SIGNAL)
               != new_scoring.get(type_id, _NO_SCORING_SIGNAL) for type_id in compared_ids)
    )


def _record_status(connection: Connection, source: str, status: str, error: str | None = None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO reference_refresh_state
               (source_name,last_attempt_at,last_success_at,last_status,last_error)
               VALUES (%s,now(),CASE WHEN %s='failed' THEN NULL ELSE now() END,%s,%s)
               ON CONFLICT(source_name) DO UPDATE SET
                 last_attempt_at=EXCLUDED.last_attempt_at,
                 last_success_at=COALESCE(EXCLUDED.last_success_at,reference_refresh_state.last_success_at),
                 last_status=EXCLUDED.last_status,last_error=EXCLUDED.last_error""",
            (source, status, status, error),
        )
    connection.commit()


def _provenance(name: str, artifact: DownloadedArtifact) -> SourceProvenance:
    return SourceProvenance(
        name, artifact.version, artifact.source_url, artifact.sha256,
        artifact.retrieved_at, artifact.etag, artifact.last_modified,
    )


def refresh_anoik(
    connection: Connection,
    settings: BootstrapSettings,
    *,
    fetcher: Callable[[BootstrapSettings, Path], DownloadedArtifact] = fetch_anoik,
) -> bool:
    """Check Anoik independently; leave the last complete snapshot on failure."""
    try:
        with tempfile.TemporaryDirectory(prefix="liminal-anoik-refresh-") as temp:
            artifact = fetcher(settings, Path(temp))
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT imports.payload_sha256 FROM wormhole_system_reference AS reference
                       JOIN reference_imports AS imports USING(reference_import_id)
                       LIMIT 1"""
                )
                row = cursor.fetchone()
            if row and row[0] == artifact.sha256:
                _record_status(connection, "anoik", "unchanged")
                return True
            payload = load_anoik_payload(artifact.path)
            import_anoik_catalog(connection, payload, _provenance("anoik", artifact))
        _record_status(connection, "anoik", "updated")
        return True
    except Exception as error:  # noqa: BLE001 - optional refresh must preserve the active snapshot
        connection.rollback()
        _record_status(connection, "anoik", "failed", str(error)[:1000])
        logger.warning("Anoik reference refresh failed; keeping previous snapshot: %s", error)
        return False


def refresh_ccp(
    connection: Connection,
    settings: BootstrapSettings,
    *,
    fetcher: Callable[[BootstrapSettings, Path], DownloadedArtifact] = fetch_ccp_sde,
) -> bool:
    """Check the CCP build and add exact layout even for the bundled build."""
    try:
        with tempfile.TemporaryDirectory(prefix="liminal-ccp-refresh-") as temp:
            metadata = Path(temp) / "latest.jsonl"
            _download(settings.ccp_metadata_url, metadata, settings.timeout_seconds, settings.retry_limit)
            build = parse_ccp_build_number(metadata.read_text(encoding="utf-8"))
            with connection.cursor() as cursor:
                cursor.execute("SELECT source_version FROM wormhole_systems LIMIT 1")
                active = cursor.fetchone()
                cursor.execute("SELECT count(*) FROM wormhole_celestials")
                exact_celestials = cursor.fetchone()[0]
            if active and active[0] == build and exact_celestials >= 100_000:
                _record_status(connection, "ccp_sde", "unchanged")
                return True
            artifact = fetcher(settings, Path(temp))
            if artifact.version != build:
                raise ValueError("CCP build changed during refresh; retry the next check")
            systems = list(iter_wormhole_systems(artifact.path))
            previous_systems = {item.solar_system_id: item for item in _database_systems(connection)}
            with connection.cursor() as cursor:
                cursor.execute("SELECT solar_system_id FROM wormhole_system_reference")
                active_ids = {row[0] for row in cursor.fetchall()}
            if len(systems) != 2604 or {system.solar_system_id for system in systems} != active_ids:
                raise ValueError("CCP update J-space system IDs disagree with active Anoik reference")
            if any(
                previous_systems[item.solar_system_id].region_id != item.region_id
                or previous_systems[item.solar_system_id].constellation_id != item.constellation_id
                for item in systems
            ):
                raise ValueError("CCP update region or constellation IDs disagree with active Anoik reference")
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT type_id,group_id,category_id,type_name,group_name,
                              is_home_utility_signal,is_pod,is_ratting_ship,structure_tier
                       FROM eve_type_classifications"""
                )
                previous_types = {
                    row[0]: TypeClassification(*row) for row in cursor.fetchall()
                }
            new_types = list(iter_type_classifications(artifact.path))
            new_types_by_id = {item.type_id: item for item in new_types}
            if len(new_types) < 50_000 or len(new_types_by_id) != len(new_types):
                raise ValueError("CCP type classification catalog is incomplete")
            if previous_types.keys() - new_types_by_id.keys():
                raise ValueError("CCP update removes known types; manual review required")
            if any(old.structure_tier and not new_types_by_id[type_id].structure_tier
                   for type_id, old in previous_types.items()):
                raise ValueError("CCP update removes existing structure tiers; manual review required")
            changed_type_ids = [
                type_id for type_id in previous_types.keys() | new_types_by_id.keys()
                if (_type_scoring_fields(previous_types[type_id])
                    if type_id in previous_types else _NO_SCORING_SIGNAL)
                != (_type_scoring_fields(new_types_by_id[type_id])
                    if type_id in new_types_by_id else _NO_SCORING_SIGNAL)
            ]
            changed_days = []
            if changed_type_ids:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """SELECT DISTINCT occurred_at::date FROM killmail_participants
                           WHERE ship_type_id=ANY(%s) ORDER BY 1""",
                        (changed_type_ids,),
                    )
                    changed_days = [row[0] for row in cursor.fetchall()]
            replay_needed = scoring_reference_changed(
                previous_systems, previous_types, systems, new_types,
                used_type_ids=set(changed_type_ids) if changed_days else set(),
            )
            import_ccp_reference(connection, artifact.path, _provenance("ccp_sde", artifact), commit=False)
            upsert_type_classifications(
                connection, iter(new_types),
                source_version=artifact.version, commit=False,
            )
            for day in changed_days:
                aggregate_day(connection, day, commit=False)
            if replay_needed:
                changed_system_ids = [
                    item.solar_system_id for item in systems
                    if _system_scoring_fields(previous_systems[item.solar_system_id]) != _system_scoring_fields(item)
                ]
                if changed_system_ids:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """SELECT DISTINCT day FROM data_coverage_daily
                               WHERE solar_system_id=ANY(%s)""",
                            (changed_system_ids,),
                        )
                        changed_days = [row[0] for row in cursor.fetchall()]
                    for day in changed_days:
                        record_source_change(connection, day, "reference_eligibility")
                with connection.cursor() as cursor:
                    cursor.execute(
                        """INSERT INTO reference_refresh_state
                           (source_name,last_status,history_generation)
                           VALUES ('ccp_sde','updated',1)
                           ON CONFLICT(source_name) DO UPDATE SET
                             history_generation=reference_refresh_state.history_generation+1"""
                    )
            connection.commit()
        _record_status(connection, "ccp_sde", "updated")
        return True
    except Exception as error:  # noqa: BLE001 - optional refresh must preserve the active snapshot
        connection.rollback()
        _record_status(connection, "ccp_sde", "failed", str(error)[:1000])
        logger.warning("CCP reference refresh failed; keeping previous snapshot: %s", error)
        return False
