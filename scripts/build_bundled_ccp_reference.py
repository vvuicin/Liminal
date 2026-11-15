"""Build the compact offline CCP fallback from one pinned official JSONL SDE ZIP.

Run from the backend image or an environment with backend requirements installed:
PYTHONPATH=backend python scripts/build_bundled_ccp_reference.py SDE.zip OUTPUT.json.gz --build BUILD
The printed source and output hashes must be reviewed before updating the manifest.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from app.importers.sde_types import iter_type_classifications
from app.importers.sde_wormholes import iter_wormhole_systems


def build(archive: Path, output: Path, build_number: str) -> None:
    payload = {
        "build": build_number,
        "systems": [asdict(item) for item in iter_wormhole_systems(archive)],
        "classifications": [asdict(item) for item in iter_type_classifications(archive)],
    }
    if len(payload["systems"]) != 2604 or len(payload["classifications"]) < 50_000:
        raise ValueError("CCP SDE does not contain a complete J-space reference baseline")
    with output.open("wb") as file:
        with gzip.GzipFile(fileobj=file, mode="wb", filename="", mtime=0) as compressed:
            compressed.write(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    print(f"SDE SHA-256: {hashlib.sha256(archive.read_bytes()).hexdigest()}")
    print(f"Baseline SHA-256: {hashlib.sha256(output.read_bytes()).hexdigest()}")
    print(f"Systems: {len(payload['systems'])}; classifications: {len(payload['classifications'])}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--build", required=True, help="CCP SDE build number")
    arguments = parser.parse_args()
    build(arguments.archive, arguments.output, arguments.build)
