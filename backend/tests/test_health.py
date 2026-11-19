import json
from io import BytesIO

from fastapi.testclient import TestClient

from app.api.routes import health
from app.esi.client import EsiClient, TransportResponse
from app.main import app

client = TestClient(app)


def test_healthz_is_live() -> None:
    response = client.get("/api/v1/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_legacy_health_is_preserved() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_tranquility_status_reports_players_and_reuses_recent_result(monkeypatch) -> None:
    now = [100.0]
    calls = []

    def transport(url, headers, timeout):
        calls.append(url)
        return TransportResponse(200, {}, {
            "players": 12345,
            "server_version": "1234567",
            "start_time": "2026-11-18T11:00:00Z",
        })

    monkeypatch.setattr(health, "tranquility_client", EsiClient(get_transport=transport), raising=False)
    monkeypatch.setattr(health, "_tranquility_cache", None, raising=False)
    monkeypatch.setattr(health, "_clock", lambda: now[0], raising=False)

    first = client.get("/api/v1/tranquility-status")
    second = client.get("/api/v1/tranquility-status")
    assert first.status_code == 200
    assert first.json() == {"status": "online", "players": 12345}
    assert second.json() == first.json()
    assert len(calls) == 1

    now[0] = 161.0
    assert client.get("/api/v1/tranquility-status").json() == first.json()
    assert len(calls) == 2


def test_tranquility_status_distinguishes_vip_mode(monkeypatch) -> None:
    monkeypatch.setattr(health, "tranquility_client", EsiClient(get_transport=lambda *_: TransportResponse(
        200, {}, {"players": 4, "server_version": "1234567", "start_time": "2026-11-18T11:00:00Z", "vip": True},
    )), raising=False)
    monkeypatch.setattr(health, "_tranquility_cache", None, raising=False)
    assert client.get("/api/v1/tranquility-status").json() == {"status": "vip", "players": 4}


def test_tranquility_status_uses_official_online_state_when_esi_reports_zero_players(monkeypatch) -> None:
    monkeypatch.setattr(health, "tranquility_client", EsiClient(get_transport=lambda *_: TransportResponse(
        200, {}, {"players": 0, "server_version": "1234567", "start_time": "2026-11-18T11:00:00Z"},
    )), raising=False)
    monkeypatch.setattr(health, "urlopen", lambda *_args, **_kwargs: BytesIO(json.dumps({"components": [
        {"id": "w9kgtqtzs94x", "name": "Tranquility", "group": True},
        {"name": "Game Server", "group_id": "w9kgtqtzs94x", "status": "operational"},
    ]}).encode()), raising=False)
    monkeypatch.setattr(health, "_tranquility_cache", None, raising=False)
    assert client.get("/api/v1/tranquility-status").json() == {"status": "online", "players": None}


def test_tranquility_status_reports_official_game_server_maintenance(monkeypatch) -> None:
    monkeypatch.setattr(health, "tranquility_client", EsiClient(get_transport=lambda *_: TransportResponse(503, {}, None)), raising=False)
    monkeypatch.setattr(health, "urlopen", lambda *_args, **_kwargs: BytesIO(json.dumps({"components": [
        {"id": "w9kgtqtzs94x", "name": "Tranquility", "group": True},
        {"name": "Game Server", "group_id": "w9kgtqtzs94x", "status": "under_maintenance"},
        {"name": "EVE Swagger Interface (ESI)", "status": "operational"},
    ]}).encode()), raising=False)
    monkeypatch.setattr(health, "_tranquility_cache", None, raising=False)
    assert client.get("/api/v1/tranquility-status").json() == {"status": "offline", "players": None}


def test_tranquility_status_uses_official_online_state_when_esi_fails(monkeypatch) -> None:
    monkeypatch.setattr(health, "tranquility_client", EsiClient(get_transport=lambda *_: TransportResponse(503, {}, None)), raising=False)
    monkeypatch.setattr(health, "urlopen", lambda *_args, **_kwargs: BytesIO(json.dumps({"components": [
        {"id": "w9kgtqtzs94x", "name": "Tranquility", "group": True},
        {"name": "Game Server", "group_id": "w9kgtqtzs94x", "status": "operational"},
    ]}).encode()), raising=False)
    monkeypatch.setattr(health, "_tranquility_cache", None, raising=False)
    response = client.get("/api/v1/tranquility-status")
    assert response.status_code == 200
    assert response.json() == {"status": "online", "players": None}


def test_tranquility_status_is_unavailable_when_both_sources_fail(monkeypatch) -> None:
    monkeypatch.setattr(health, "tranquility_client", EsiClient(get_transport=lambda *_: TransportResponse(503, {}, None)), raising=False)
    monkeypatch.setattr(health, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("status page unreachable")), raising=False)
    monkeypatch.setattr(health, "_tranquility_cache", None, raising=False)
    assert client.get("/api/v1/tranquility-status").json() == {"status": "unavailable", "players": None}
