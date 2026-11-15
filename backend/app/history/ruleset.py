"""Fingerprint the public residency and eviction rule parameters."""

import hashlib
import json
from dataclasses import asdict

from app.evictions.assessment import DEFAULT_EVICTION_CONFIG, EvictionAssessmentConfig
from app.history.character_scoring import DEFAULT_CHARACTER_HISTORY_CONFIG, CharacterHistoryConfig
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG, ResidencyScoringConfig

ALGORITHM_VERSION = "history-projection-v1"


def current_ruleset_id(
    *, corporation_config: ResidencyScoringConfig = DEFAULT_RESIDENCY_CONFIG,
    character_config: CharacterHistoryConfig = DEFAULT_CHARACTER_HISTORY_CONFIG,
    eviction_config: EvictionAssessmentConfig = DEFAULT_EVICTION_CONFIG,
) -> str:
    payload = {
        "algorithm": ALGORITHM_VERSION,
        "corporation": asdict(corporation_config),
        "character": asdict(character_config),
        "eviction": asdict(eviction_config),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "history-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
