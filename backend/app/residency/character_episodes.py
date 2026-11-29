"""Personal participation with independently tunable shared episode rules."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.residency.episodes import Combat, EpisodeConfig


@dataclass(frozen=True)
class CharacterEpisodeConfig(EpisodeConfig):
    version: str = "character-residency-v3"


DEFAULT_CHARACTER_EPISODE_CONFIG = CharacterEpisodeConfig(**json.loads(
    Path(__file__).with_name("character_episode_config.json").read_text()))

CORPORATION_NAMESPACE = 10**13


def corporation_anchor(corporation_id: int | None) -> int | None:
    return CORPORATION_NAMESPACE + corporation_id if corporation_id and corporation_id >= 2_000_000 else None


def personal_combats(killmail_id: int, day: date, victim_character_id: int | None,
                     victim_corporation_id: int | None, attacker_character_ids,
                     attacker_corporation_ids, victim_is_structure: bool = False) -> list[Combat]:
    """Two perspectives keep pilot participation separate from opponent corps.

    Each pilot sees at most one perspective per killmail in the normal case;
    the engine also deduplicates by killmail ID. Current ESI is never consulted.
    """
    result = []
    if attacker_character_ids:
        result.append(Combat(killmail_id, day, corporation_anchor(victim_corporation_id),
                             tuple(attacker_character_ids), victim_is_structure=victim_is_structure))
    if victim_character_id:
        result.append(Combat(killmail_id, day, victim_character_id,
                             tuple(corporation_anchor(i) for i in attacker_corporation_ids
                                   if corporation_anchor(i) is not None),
                             victim_is_structure=victim_is_structure))
    return result
