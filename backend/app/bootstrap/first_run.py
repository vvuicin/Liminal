"""Build the required CCP reference foundation for a fresh installation."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from urllib.request import Request, urlopen

import psycopg2

from app.history.bootstrap import (
    HistoricalFoundationConfig,
    rebuild_historical_foundation,
)
from app.importers.wormhole_reference import (
    SourceProvenance,
)
from app.reference_data.importer import import_bundled_reference

logger = logging.getLogger(__name__)
EXPECTED_SYSTEM_COUNT = 2604
BOOTSTRAP_LOCK_ID = 673_913_104
DEFAULT_CCP_METADATA_URL = "https://developers.eveonline.com/static-data/tranquility/latest.jsonl"
DEFAULT_CCP_ARCHIVE_TEMPLATE = "https://developers.eveonline.com/static-data/tranquility/eve-online-static-data-{build}-jsonl.zip"
DEFAULT_ANOIK_URL = "https://anoik.is/static/static.json"


class BootstrapError(RuntimeError):
    """A required first-run dependency failed."""


@dataclass(frozen=True)
class BootstrapSettings:
    database_url: str
    ccp_metadata_url: str = DEFAULT_CCP_METADATA_URL
    ccp_archive_template: str = DEFAULT_CCP_ARCHIVE_TEMPLATE
    anoik_url: str = DEFAULT_ANOIK_URL
    timeout_seconds: int = 30
    retry_limit: int = 3
    initial_history_lookback_days: int = 365

    @classmethod
    def from_environment(cls) -> BootstrapSettings:
        return cls(
            database_url=os.environ["DATABASE_URL"],
            ccp_metadata_url=os.getenv("CCP_SDE_METADATA_URL", DEFAULT_CCP_METADATA_URL),
            ccp_archive_template=os.getenv("CCP_SDE_ARCHIVE_TEMPLATE", DEFAULT_CCP_ARCHIVE_TEMPLATE),
            anoik_url=os.getenv("ANOIK_STATIC_URL", DEFAULT_ANOIK_URL),
            timeout_seconds=int(os.getenv("BOOTSTRAP_HTTP_TIMEOUT_SECONDS", "30")),
            retry_limit=int(os.getenv("BOOTSTRAP_HTTP_RETRY_LIMIT", "3")),
            initial_history_lookback_days=int(os.getenv("INITIAL_HISTORY_LOOKBACK_DAYS", "365")),
        )


@dataclass(frozen=True)
class DownloadedArtifact:
    path: Path
    version: str
    source_url: str
    etag: str | None
    last_modified: str | None
    retrieved_at: datetime
    sha256: str


@dataclass(frozen=True)
class BootstrapResult:
    ccp_ready: bool
    anoik_status: str


class HttpTransport(Protocol):
    def __call__(self, request: Request, timeout: int): ...


def parse_ccp_build_number(payload: str) -> str:
    for line in payload.splitlines():
        record = json.loads(line)
        if record.get("_key") == "sde":
            value = record.get("buildNumber", record.get("_value"))
            if isinstance(value, (str, int)):
                return str(value)
    raise BootstrapError("CCP latest.jsonl did not contain an SDE build number")


def _download(url: str, target: Path, timeout: int, retries: int, transport=urlopen) -> tuple[str, str | None, str | None, datetime, str]:
    error: Exception | None = None
    for attempt in range(retries):
        try:
            with transport(Request(url, headers={"User-Agent": "Liminal bootstrap"}), timeout=timeout) as response:
                digest = hashlib.sha256()
                with target.open("wb") as output:
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                        digest.update(chunk)
                headers = response.headers
                return response.geturl(), headers.get("ETag"), headers.get("Last-Modified"), datetime.now(UTC), digest.hexdigest()
        except OSError as exc:
            error = exc
            target.unlink(missing_ok=True)
            if attempt + 1 < retries:
                time.sleep(2**attempt)
    raise BootstrapError(f"download failed for {url}: {error}") from error


def fetch_ccp_sde(settings: BootstrapSettings, directory: Path, transport=urlopen) -> DownloadedArtifact:
    metadata_path = directory / "latest.jsonl"
    _download(settings.ccp_metadata_url, metadata_path, settings.timeout_seconds, settings.retry_limit, transport)
    build = parse_ccp_build_number(metadata_path.read_text(encoding="utf-8"))
    archive_path = directory / f"eve-online-static-data-{build}-jsonl.zip"
    source_url, etag, last_modified, retrieved_at, digest = _download(
        settings.ccp_archive_template.format(build=build), archive_path, settings.timeout_seconds, settings.retry_limit, transport
    )
    return DownloadedArtifact(archive_path, build, source_url, etag, last_modified, retrieved_at, digest)


def fetch_anoik(settings: BootstrapSettings, directory: Path, transport=urlopen) -> DownloadedArtifact:
    path = directory / "anoik-static.json"
    source_url, etag, last_modified, retrieved_at, digest = _download(settings.anoik_url, path, settings.timeout_seconds, settings.retry_limit, transport)
    try:
        version = str(json.loads(path.read_text(encoding="utf-8"))["version"])
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise BootstrapError("Anoik payload has no valid version") from exc
    return DownloadedArtifact(path, version, source_url, etag, last_modified, retrieved_at, digest)


def ccp_foundation_ready(connection) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM wormhole_systems")
        systems = cursor.fetchone()[0]
        cursor.execute("SELECT EXISTS (SELECT 1 FROM reference_imports WHERE source_name='ccp_sde')")
        provenance = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM eve_type_classifications")
        classifications = cursor.fetchone()[0]
    return systems == EXPECTED_SYSTEM_COUNT and bool(provenance) and classifications >= 50_000


def initial_intelligence_ready(connection, lookback_days: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM initial_intelligence_bootstrap WHERE bootstrap_key='initial_intelligence' AND lookback_days=%s)",
            (lookback_days,),
        )
        return cursor.fetchone()[0]


def mark_initial_intelligence_ready(connection, lookback_days: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO initial_intelligence_bootstrap(bootstrap_key,lookback_days)
               VALUES ('initial_intelligence',%s)
               ON CONFLICT(bootstrap_key) DO UPDATE SET lookback_days=EXCLUDED.lookback_days,completed_at=CURRENT_TIMESTAMP""",
            (lookback_days,),
        )
    connection.commit()


def bootstrap_initial_intelligence(connection, lookback_days: int) -> None:
    """Import required public history and materialize the first usable snapshot."""
    if initial_intelligence_ready(connection, lookback_days):
        logger.info("Initial intelligence bootstrap already complete; skipping history import")
        return
    logger.info("Initial intelligence bootstrap: rebuilding %s complete EVE Ref days", lookback_days)
    rebuild_historical_foundation(
        connection,
        config=HistoricalFoundationConfig(lookback_days=lookback_days),
    )
    mark_initial_intelligence_ready(connection, lookback_days)
    logger.info("Initial intelligence bootstrap complete")


def _ccp_provenance(artifact: DownloadedArtifact) -> SourceProvenance:
    return SourceProvenance("ccp_sde", artifact.version, artifact.source_url, artifact.sha256, artifact.retrieved_at, artifact.etag, artifact.last_modified)


def bootstrap_database(settings: BootstrapSettings, *, reference_only: bool = False) -> BootstrapResult:
    with psycopg2.connect(settings.database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", (BOOTSTRAP_LOCK_ID,))
        try:
            if not ccp_foundation_ready(connection) or not _anoik_ready(connection):
                try:
                    import_bundled_reference(connection)
                except Exception as error:
                    connection.rollback()
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """INSERT INTO reference_refresh_state
                               (source_name,last_attempt_at,last_status,last_error)
                               VALUES ('bundled',now(),'failed',%s)
                               ON CONFLICT(source_name) DO UPDATE SET
                                 last_attempt_at=now(),last_status='failed',last_error=EXCLUDED.last_error""",
                            (str(error)[:1000],),
                        )
                    connection.commit()
                    raise
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM reference_refresh_state WHERE source_name='bundled'")
            connection.commit()
            anoik_status = "available" if _anoik_ready(connection) else "unavailable"
            if not reference_only:
                bootstrap_initial_intelligence(connection, settings.initial_history_lookback_days)
            return BootstrapResult(True, anoik_status)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (BOOTSTRAP_LOCK_ID,))


def _anoik_ready(connection) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM wormhole_system_reference")
        return cursor.fetchone()[0] == EXPECTED_SYSTEM_COUNT


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference-only", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = bootstrap_database(BootstrapSettings.from_environment(), reference_only=args.reference_only)
    logger.info("Reference bootstrap complete: ccp_ready=%s anoik_status=%s", result.ccp_ready, result.anoik_status)


if __name__ == "__main__":
    main()
