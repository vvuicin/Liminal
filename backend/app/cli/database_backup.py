"""Create and verify a consistent local Compose database backup."""

import argparse
from datetime import UTC, datetime
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from time import monotonic, sleep


DUMP = "database.dump"
MANIFEST = "manifest.json"
SNAPSHOT_SQL = """
SELECT json_build_object(
    'schema_revision', (SELECT version_num FROM alembic_version),
    'active_ruleset', (SELECT ruleset_id FROM active_history_ruleset WHERE singleton),
    'previous_ruleset', (SELECT previous_ruleset_id FROM active_history_ruleset WHERE singleton),
    'systems', (SELECT count(*) FROM wormhole_systems),
    'completed_archives', (SELECT count(*) FROM archive_import_runs WHERE status='completed'),
    'invalid_constraints', (SELECT count(*) FROM pg_constraint WHERE NOT convalidated),
    'coverage_without_archive', (SELECT count(*) FROM data_coverage_daily c
        WHERE (c.everef_imported OR c.zkill_reconciled) AND NOT EXISTS (
            SELECT 1 FROM archive_import_runs a WHERE a.day=c.day AND a.status='completed')),
    'representative_system', (SELECT j_name FROM wormhole_systems WHERE j_name='J211908'),
    'representative_corporation', (SELECT min(corporation_id) FROM corporations
        WHERE lower(name)='n0madix')
);
"""
REPORT_PROBE = """
import json
import sys
from fastapi import Response
from app.api.routes.corporations import corporation_report
from app.api.routes.systems import system_report

system, corporation, expected_ruleset = sys.argv[1:]
result = {}
if system:
    report = system_report(system)
    result["system_covered_days"] = report["coverage"]["reconciled_system_days"]
    result["system_report"] = report["system"]["j_name"]
if corporation:
    report = corporation_report(int(corporation), Response())
    assert report["ruleset_id"] == expected_ruleset
    result["corporation_report"] = report["corporation_id"]
    result["corporation_recent_kills"] = report["recent_activity_total"]
print(json.dumps(result))
"""
COMPOSE_PSQL = [
    "sh", "-ec", 'export PGOPTIONS="-c default_transaction_read_only=on -c timezone=UTC -c statement_timeout=120000"; '
    'exec psql -X -qAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
]


def _now():
    return datetime.now(UTC).isoformat()


def _checksum(path):
    with path.open("rb") as stream:
        return {"bytes": path.stat().st_size, "sha256": file_digest(stream, "sha256").hexdigest()}


def validate_backup(folder: Path) -> dict:
    try:
        manifest = json.loads((folder / MANIFEST).read_text())
        started, finished = [datetime.fromisoformat(manifest[key]) for key in ("started_at", "finished_at")]
        source = manifest["source"]
        snapshot = manifest["snapshot"]
        dump = manifest["dump"]
        valid = (
            manifest["format"] == 1
            and started.utcoffset() == finished.utcoffset() == UTC.utcoffset(None)
            and started <= finished
            and bool(source["database"])
            and source["system_identifier"].isdigit()
            and isinstance(source["server_major"], int)
            and bool(snapshot["schema_revision"])
            and bool(snapshot["active_ruleset"])
            and isinstance(dump["bytes"], int)
            and re.fullmatch(r"[a-f0-9]{64}", dump["sha256"])
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise ValueError("Invalid backup manifest") from error
    if not valid:
        raise ValueError("Invalid backup manifest")
    if _checksum(folder / DUMP) != dump:
        raise ValueError("Backup dump checksum or size mismatch")
    return manifest


def _output(command, **kwargs):
    return subprocess.check_output(command, text=True, **kwargs).strip()


def _snapshot_line(process, query):
    process.stdin.write(query + "\n")
    process.stdin.flush()
    value = process.stdout.readline().strip()
    if not value:
        raise RuntimeError("Unable to read the backup database snapshot")
    return value


def backup_database(project: Path, output: Path):
    started = _now()
    compose = ["docker", "compose", "--project-directory", str(project), "exec", "-T", "db"]
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = output / ("liminal-" + started.replace(":", "-"))
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        folder = Path(temporary)
        with subprocess.Popen(
            compose + COMPOSE_PSQL, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as db:
            try:
                snapshot_id = _snapshot_line(db, "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; "
                                             "SELECT pg_export_snapshot();")
                source = json.loads(_snapshot_line(db, """
                    SELECT json_build_object('database', current_database(),
                        'system_identifier', system_identifier::text,
                        'server_major', current_setting('server_version_num')::int / 10000)
                    FROM pg_control_system();
                """))
                snapshot = json.loads(_snapshot_line(db, SNAPSHOT_SQL))
                with (folder / DUMP).open("xb") as dump:
                    subprocess.run(compose + [
                        "sh", "-ec", 'export PGOPTIONS="-c default_transaction_read_only=on"; '
                        'exec pg_dump -Fc --lock-wait-timeout=10s -U "$POSTGRES_USER" '
                        '-d "$POSTGRES_DB" --snapshot="$1"', "pg_dump", snapshot_id,
                    ], stdout=dump, check=True, timeout=3600)
            finally:
                db.stdin.close()
                if db.wait(timeout=15):
                    raise RuntimeError("Backup source snapshot session failed")
        with (folder / DUMP).open("rb") as dump:
            subprocess.run(compose + ["pg_restore", "--list"], stdin=dump,
                           stdout=subprocess.DEVNULL, check=True, timeout=60)
        manifest = {
            "format": 1, "started_at": started, "finished_at": _now(),
            "source": source, "snapshot": snapshot, "dump": _checksum(folder / DUMP),
        }
        (folder / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
        validate_backup(folder)
        folder.rename(destination)
    return destination


def _wait_for_postgres(container):
    deadline = monotonic() + 45
    while monotonic() < deadline:
        result = subprocess.run(["docker", "exec", container, "pg_isready", "-q",
                                 "-h", "127.0.0.1", "-U", "postgres", "-d", "restore_smoke"],
                                stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            return
        sleep(1)
    raise RuntimeError("The isolated restore database did not become ready")


def restore_smoke(folder: Path, report_image: str) -> dict:
    started_at = _now()
    start = monotonic()
    manifest = validate_backup(folder)
    image = f'postgres:{manifest["source"]["server_major"]}-alpine'
    container = "liminal-restore-" + secrets.token_hex(8)
    password = secrets.token_hex(24)
    container_id = _output([
        "docker", "run", "--detach", "--rm", "--network", "none", "--name", container,
        "--env", "POSTGRES_PASSWORD", "--env", "POSTGRES_DB=restore_smoke", image,
    ], env={**os.environ, "POSTGRES_PASSWORD": password})
    try:
        _wait_for_postgres(container_id)
        target = ["docker", "exec", "-i", container_id]
        with (folder / DUMP).open("rb") as dump:
            subprocess.run(target + ["pg_restore", "--list"], stdin=dump,
                           stdout=subprocess.DEVNULL, check=True, timeout=60)
            dump.seek(0)
            subprocess.run(target + [
                "pg_restore", "--exit-on-error", "--single-transaction", "--no-owner",
                "--no-privileges", "-U", "postgres", "-d", "restore_smoke",
            ], stdin=dump, check=True, timeout=3600)
        restored = json.loads(_output(target + [
            "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "restore_smoke",
        ], input="BEGIN READ ONLY;\n" + SNAPSHOT_SQL + "\nROLLBACK;\n"))
        if restored != manifest["snapshot"]:
            raise ValueError("Restored metadata does not match the backup snapshot")
        for key in ("invalid_constraints", "coverage_without_archive"):
            if restored[key]:
                raise ValueError(f"Restored database failed invariant {key}: {restored[key]}")
        representative = (restored["representative_system"], restored["representative_corporation"])
        report = json.loads(_output([
            "docker", "run", "--rm", "--network", f"container:{container_id}",
            "--env", "DATABASE_URL", "--env", "PGOPTIONS=-c default_transaction_read_only=on",
            report_image, "python", "-c", REPORT_PROBE,
            *[str(value) if value is not None else "" for value in representative], restored["active_ruleset"],
        ], env={**os.environ, "DATABASE_URL": f"postgresql://postgres:{password}@127.0.0.1:5432/restore_smoke"},
           timeout=120))
        if (report.get("system_report"), report.get("corporation_report")) != representative:
            raise ValueError("Representative API reports do not match backup identities")
        return {"started_at": started_at, "finished_at": _now(), "elapsed_seconds": round(monotonic() - start, 2),
                "snapshot": restored, "api": report}
    finally:
        subprocess.run(["docker", "rm", "--force", "--volumes", container_id],
                       stdout=subprocess.DEVNULL, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("backup")
    create.add_argument("--project-directory", required=True, type=Path)
    create.add_argument("--output", required=True, type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("backup", type=Path)
    restore.add_argument("--report-image", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "backup":
        print(backup_database(args.project_directory.resolve(), args.output.resolve()))
    else:
        print(json.dumps(restore_smoke(args.backup, args.report_image), indent=2))


if __name__ == "__main__":
    main()
