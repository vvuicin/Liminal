"""Load hash-verified packaged reference data without network access."""
from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from app.importers.sde_types import TypeClassification
from app.importers.sde_wormholes import WormholeSystem
from app.importers.wormhole_reference import SourceProvenance, load_anoik_payload

ASSET_DIR = Path(__file__).parent
MANIFEST = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))


def _verified_bytes(path: Path, expected_hash: str) -> bytes:
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected_hash:
        raise ValueError(f"Bundled reference SHA-256 mismatch: {path.name}")
    return content


def _provenance(entry: dict[str, str]) -> SourceProvenance:
    return SourceProvenance(
        entry["source_name"], entry["source_version"], entry["source_url"],
        entry["sha256"], datetime.fromisoformat(entry["retrieved_at"]),
    )


def load_bundled_anoik(path: Path | None = None) -> tuple[dict[str, Any], SourceProvenance]:
    entry = MANIFEST["anoik"]
    source = path or ASSET_DIR / entry["file"]
    _verified_bytes(source, entry["sha256"])
    payload = load_anoik_payload(source)
    if str(payload["version"]) != entry["source_version"] or len(payload["systems"]) != 2604:
        raise ValueError("Bundled Anoik version or system count mismatch")
    return payload, _provenance(entry)


def load_bundled_ccp(path: Path | None = None) -> tuple[list[WormholeSystem], list[TypeClassification], SourceProvenance]:
    entry = MANIFEST["ccp"]
    source = path or ASSET_DIR / entry["file"]
    payload = json.loads(gzip.decompress(_verified_bytes(source, entry["sha256"])))
    if payload.get("build") != entry["source_version"]:
        raise ValueError("Bundled CCP build mismatch")
    systems = [WormholeSystem(**record) for record in payload["systems"]]
    systems = [replace(system, residency_inference_allowed=True) for system in systems]
    classifications = [TypeClassification(**record) for record in payload["classifications"]]
    if len(systems) != 2604 or len({system.solar_system_id for system in systems}) != 2604:
        raise ValueError("Bundled CCP J-space system count mismatch")
    if len(classifications) < 50_000 or len({item.type_id for item in classifications}) != len(classifications):
        raise ValueError("Bundled CCP type classification count mismatch")
    return systems, classifications, _provenance(entry)
