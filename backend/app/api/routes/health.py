import json
import time
from threading import Lock
from urllib.request import urlopen

from fastapi import APIRouter, Response, status

from app.core.database import database_is_available
from app.esi.client import EsiCircuitOpen, EsiClient, EsiResponseError

router = APIRouter()
tranquility_client = EsiClient(timeout=5)
_clock = time.monotonic
_tranquility_lock = Lock()
_tranquility_cache: tuple[float, dict[str, str | int | None]] | None = None
_STATUS_PAGE_COMPONENTS_URL = "https://status.eveonline.com/api/v2/components.json"


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe: the API process can accept HTTP requests."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(response: Response) -> dict[str, str]:
    """Readiness probe: PostgreSQL is accepting a minimal query."""
    if database_is_available():
        return {"status": "ready"}
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "not_ready"}


def _official_game_server_status() -> str | None:
    try:
        with urlopen(_STATUS_PAGE_COMPONENTS_URL, timeout=5) as response:
            payload = json.load(response)
        components = payload.get("components") if isinstance(payload, dict) else None
        if not isinstance(components, list):
            return None
        tranquility_groups = {
            component.get("id") for component in components
            if isinstance(component, dict) and component.get("name") == "Tranquility" and component.get("group") is True
        }
        for component in components:
            if (isinstance(component, dict) and component.get("name") == "Game Server"
                    and component.get("group_id") in tranquility_groups):
                return component.get("status") if isinstance(component.get("status"), str) else None
    except (OSError, TimeoutError, TypeError, ValueError):
        pass
    return None


def _status_without_player_count() -> dict[str, str | int | None]:
    game_status = _official_game_server_status()
    if game_status in {"under_maintenance", "major_outage"}:
        return {"status": "offline", "players": None}
    if game_status == "operational":
        return {"status": "online", "players": None}
    return {"status": "unavailable", "players": None}


def _read_tranquility_status() -> dict[str, str | int | None]:
    try:
        payload = tranquility_client.get_tranquility_status()
        if not isinstance(payload, dict):
            raise ValueError("ESI status payload is not an object")
        players = payload.get("players")
        if type(players) is not int or players < 0:
            raise ValueError("ESI status player count is invalid")
        if players == 0:
            return _status_without_player_count()
        return {"status": "vip" if payload.get("vip") is True else "online", "players": players}
    except (EsiCircuitOpen, EsiResponseError, OSError, TimeoutError, TypeError, ValueError):
        return _status_without_player_count()


@router.get("/tranquility-status")
def tranquility_status() -> dict[str, str | int | None]:
    """A short-lived, best-effort view of CCP's public Tranquility status."""
    global _tranquility_cache
    now = _clock()
    if _tranquility_cache is not None and now < _tranquility_cache[0]:
        return _tranquility_cache[1]
    with _tranquility_lock:
        now = _clock()
        if _tranquility_cache is None or now >= _tranquility_cache[0]:
            _tranquility_cache = (now + 60, _read_tranquility_status())
        return _tranquility_cache[1]
