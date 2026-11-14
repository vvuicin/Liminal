import argparse
import os
from datetime import UTC, datetime
from pathlib import Path

import psycopg2

from app.importers.wormhole_reference import (
    SourceProvenance,
    import_complete_reference,
    sha256_file,
)


def _timestamp(value: str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("retrieved-at must include a timezone")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Atomically import CCP J-space layout and Anoik static definitions."
    )
    parser.add_argument("--sde-zip", required=True, type=Path)
    parser.add_argument("--source-version", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--sde-retrieved-at")
    parser.add_argument("--sde-etag")
    parser.add_argument("--sde-last-modified")
    parser.add_argument("--anoik-json", required=True, type=Path)
    parser.add_argument("--anoik-version", required=True)
    parser.add_argument("--anoik-url", required=True)
    parser.add_argument("--anoik-retrieved-at")
    parser.add_argument("--anoik-etag")
    parser.add_argument("--anoik-last-modified")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    sde_provenance = SourceProvenance(
        source_name="ccp_sde",
        source_version=args.source_version,
        source_url=args.source_url,
        payload_sha256=sha256_file(args.sde_zip),
        retrieved_at=_timestamp(args.sde_retrieved_at),
        http_etag=args.sde_etag,
        http_last_modified=args.sde_last_modified,
    )
    anoik_provenance = SourceProvenance(
        source_name="anoik",
        source_version=args.anoik_version,
        source_url=args.anoik_url,
        payload_sha256=sha256_file(args.anoik_json),
        retrieved_at=_timestamp(args.anoik_retrieved_at),
        http_etag=args.anoik_etag,
        http_last_modified=args.anoik_last_modified,
    )
    with psycopg2.connect(os.environ["DATABASE_URL"]) as database:
        result = import_complete_reference(
            database,
            sde_path=args.sde_zip,
            anoik_path=args.anoik_json,
            sde_provenance=sde_provenance,
            anoik_provenance=anoik_provenance,
        )
    print(
        "Imported "
        f"{result.systems} systems, {result.celestials} celestials, "
        f"{result.wormhole_types} wormhole types, "
        f"{result.static_assignments} static assignments, and "
        f"{result.effects} effect definitions."
    )


if __name__ == "__main__":
    main()
