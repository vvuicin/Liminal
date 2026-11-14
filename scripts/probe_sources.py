"""Safely inspect the live public contracts Liminal depends on.

This is a one-off contract probe, not an ingestion component. It uses no EVE
SSO credentials, limits the EVE Ref archive sample to a small daily bundle, and
writes schema-oriented fixtures with identifiers and hashes redacted.
"""

from __future__ import annotations

import argparse
import io
import json
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

R2Z2_SEQUENCE_URL = "https://r2z2.zkillboard.com/ephemeral/sequence.json"
SDE_BUILD_URL = "https://developers.eveonline.com/static-data/tranquility/latest.jsonl"
ESI_URL = "https://esi.evetech.net/latest"
DEFAULT_EVE_REF_ARCHIVE = (
    "https://data.everef.net/killmails/2026/killmails-2026-11-10.tar.bz2"
)
HEADER_NAMES = {
    "content-type",
    "content-length",
    "etag",
    "last-modified",
    "cache-control",
    "x-esi-error-limit-remain",
    "x-esi-error-limit-reset",
    "x-compatibility-date",
    "x-pages",
}


def request(url: str, *, body: Any | None = None, method: str = "GET") -> tuple[bytes, dict[str, str]]:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"User-Agent": "Liminal-source-contract-probe/0.1"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    raw_request = Request(url, data=payload, headers=headers, method=method)
    with urlopen(raw_request, timeout=20) as response:
        selected_headers = {
            name.lower(): value
            for name, value in response.headers.items()
            if name.lower() in HEADER_NAMES
        }
        return response.read(), selected_headers


def sanitize(value: Any, key: str | None = None) -> Any:
    """Retain response shape while removing public-but-unneeded identifiers."""
    if key and (key.endswith("_id") or key in {"id", "sequence"}):
        return 1
    if key in {"hash", "killmail_hash"}:
        return "<redacted-hash>"
    if isinstance(value, dict):
        return {name: sanitize(child, name) for name, child in value.items()}
    if isinstance(value, list):
        return [sanitize(child) for child in value[:1]]
    return value


def load_first_archive_killmail(archive_bytes: bytes) -> dict[str, Any]:
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:bz2") as archive:
        member = next(item for item in archive if item.isfile())
        extracted = archive.extractfile(member)
        if extracted is None:
            raise RuntimeError("first archive member could not be read")
        return json.load(extracted)


def write_fixture(directory: Path, name: str, payload: dict[str, Any]) -> None:
    path = directory / name
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("tests/fixtures/source_contracts"))
    parser.add_argument("--everef-archive-url", default=DEFAULT_EVE_REF_ARCHIVE)
    parser.add_argument("--max-archive-bytes", type=int, default=5_000_000)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    observed_at = datetime.now(timezone.utc).isoformat()

    try:
        sde_raw, sde_headers = request(SDE_BUILD_URL)
        sde_build = json.loads(sde_raw)
        build_number = sde_build["buildNumber"]
        _, sde_archive_headers = request(
            "https://developers.eveonline.com/static-data/tranquility/"
            f"eve-online-static-data-{build_number}-jsonl.zip",
            method="HEAD",
        )
        write_fixture(args.output_dir, "sde_build.json", {
            "observed_at": observed_at,
            "metadata_headers": sde_headers,
            "metadata_record": sanitize(sde_build),
            "archive_headers": sde_archive_headers,
        })

        sequence_raw, sequence_headers = request(R2Z2_SEQUENCE_URL)
        sequence = json.loads(sequence_raw)["sequence"]
        event_raw, event_headers = request(
            f"https://r2z2.zkillboard.com/ephemeral/{sequence}.json"
        )
        write_fixture(args.output_dir, "r2z2.json", {
            "observed_at": observed_at,
            "sequence_headers": sequence_headers,
            "sequence_response": {"sequence": 1},
            "event_headers": event_headers,
            "event_response": sanitize(json.loads(event_raw)),
        })

        names_raw, names_headers = request(
            f"{ESI_URL}/universe/names/", body=[10000002], method="POST"
        )
        ids_raw, ids_headers = request(
            f"{ESI_URL}/universe/ids/", body=["The Forge"], method="POST"
        )
        write_fixture(args.output_dir, "esi_bulk_resolution.json", {
            "observed_at": observed_at,
            "names_request": [1],
            "names_headers": names_headers,
            "names_response": sanitize(json.loads(names_raw)),
            "ids_request": ["<public-region-name>"],
            "ids_headers": ids_headers,
            "ids_response": sanitize(json.loads(ids_raw)),
        })

        archive_raw, archive_headers = request(args.everef_archive_url)
        if len(archive_raw) > args.max_archive_bytes:
            raise RuntimeError(
                f"archive is {len(archive_raw)} bytes; limit is {args.max_archive_bytes} bytes"
            )
        write_fixture(args.output_dir, "everef_killmail.json", {
            "observed_at": observed_at,
            "archive_url": args.everef_archive_url,
            "archive_headers": archive_headers,
            "killmail": sanitize(load_first_archive_killmail(archive_raw)),
        })
    except (HTTPError, URLError, KeyError, RuntimeError, tarfile.TarError, json.JSONDecodeError) as error:
        print(f"Probe failed: {error}")
        return 1

    print(f"Wrote sanitized source-contract fixtures to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
