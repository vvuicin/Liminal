import importlib.util
import json
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load_probe_module() -> ModuleType:
    module_path = ROOT / "scripts" / "probe_sources.py"
    specification = importlib.util.spec_from_file_location("probe_sources", module_path)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def test_sanitize_redacts_identifiers_and_hashes() -> None:
    probe = load_probe_module()

    result = probe.sanitize({"killmail_id": 42, "hash": "abc", "value": "kept"})

    assert result == {"killmail_id": 1, "hash": "<redacted-hash>", "value": "kept"}


def test_live_fixtures_are_schema_oriented() -> None:
    fixture_dir = ROOT / "tests" / "fixtures" / "source_contracts"
    r2z2 = json.loads((fixture_dir / "r2z2.json").read_text(encoding="utf-8"))
    everef = json.loads((fixture_dir / "everef_killmail.json").read_text(encoding="utf-8"))

    assert r2z2["sequence_response"] == {"sequence": 1}
    assert r2z2["event_response"]["killmail_id"] == 1
    assert r2z2["event_response"]["hash"] == "<redacted-hash>"
    assert everef["killmail"]["killmail_id"] == 1
    assert everef["killmail"]["killmail_hash"] == "<redacted-hash>"
