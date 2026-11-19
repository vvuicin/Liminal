"""Bounded, optional zKillboard combat summaries for corporation headers."""

from __future__ import annotations

import gzip
import json
import time
from collections import OrderedDict
from math import isfinite
from threading import Lock
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_CACHE_LIMIT = 256
_cache: OrderedDict[tuple[str, int], tuple[float, dict[str, Any] | None]] = OrderedDict()
_cache_lock = Lock()


def _number(value: Any, *, maximum: float | None = None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not isfinite(number) or number < 0 or (maximum is not None and number > maximum):
        return None
    return number


def _parse_stats(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    danger = _number(payload.get("dangerRatio"), maximum=100)
    if danger is None:
        return None
    gang = _number(payload.get("gangRatio"), maximum=100)
    average = _number(payload.get("avgGangSize"))
    solo = _number(payload.get("soloKills"))
    destroyed = _number(payload.get("shipsDestroyed"))
    lost = _number(payload.get("shipsLost"))
    return {
        "danger_ratio": danger,
        "avg_gang_size": average,
        "gang_ratio": gang,
        "solo_kills": int(solo) if solo is not None else None,
        "ships_destroyed": int(destroyed) if destroyed is not None else None,
        "ships_lost": int(lost) if lost is not None else None,
    }


def _fetch_stats(corporation_id: int, *, entity_type: str = "corporationID") -> dict[str, Any] | None:
    request = Request(
        f"https://zkillboard.com/api/stats/{entity_type}/{corporation_id}/kills/",
        headers={
            "User-Agent": "Liminal/1.0 (https://github.com/vvuicin/Liminal)",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        },
    )
    with urlopen(request, timeout=5) as response:
        body = response.read(4_000_001)
        if len(body) > 4_000_000:
            return None
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            body = gzip.decompress(body)
        if len(body) > 4_000_000:
            return None
        return _parse_stats(json.loads(body))


def load_zkill_combat_profile(corporation_id: int, *, entity_type: str = "corporationID") -> dict[str, Any] | None:
    """Cache successful API summaries for ten minutes; retry failures after one minute."""
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get((entity_type, corporation_id))
        if cached and cached[0] > now:
            _cache.move_to_end((entity_type, corporation_id))
            return cached[1]
    retry_seconds = 60
    try:
        profile = (_fetch_stats(corporation_id) if entity_type == "corporationID"
                   else _fetch_stats(corporation_id, entity_type=entity_type))
    except HTTPError as error:
        if error.code == 429:
            try:
                retry_seconds = max(60, min(3600, int(error.headers.get("Retry-After", "60"))))
            except ValueError:
                pass
        profile = None
    except (URLError, TimeoutError, ValueError, OSError):
        profile = None
    with _cache_lock:
        _cache[(entity_type, corporation_id)] = (now + (600 if profile else retry_seconds), profile)
        _cache.move_to_end((entity_type, corporation_id))
        if len(_cache) > _CACHE_LIMIT:
            _cache.popitem(last=False)
    return profile


def load_zkill_character_profile(character_id: int) -> dict[str, Any] | None:
    return load_zkill_combat_profile(character_id, entity_type="characterID")
