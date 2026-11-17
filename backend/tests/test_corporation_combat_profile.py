"""zKillboard's public corporation combat summary is optional report context."""

from fastapi.testclient import TestClient

from app.api.routes import corporations
from app.main import app


def test_combat_profile_exposes_zkill_ratios_and_supporting_counts(monkeypatch):
    monkeypatch.setattr(corporations, "load_zkill_combat_profile", lambda corporation_id: {
        "danger_ratio": 43, "avg_gang_size": 17.8, "gang_ratio": 91,
        "solo_kills": 971, "ships_destroyed": 10096, "ships_lost": 6438,
    })

    response = TestClient(app).get("/api/v1/corporations/98648714/combat-profile")

    assert response.status_code == 200
    assert response.json() == {
        "status": "available", "source": "zKillboard", "corporation_id": 98648714,
        "danger_ratio": 43, "snuggly_ratio": 57, "avg_gang_size": 17.8,
        "gang_ratio": 91, "solo_kills": 971,
        "ships_destroyed": 10096, "ships_lost": 6438,
    }
    assert response.headers["cache-control"] == "public, max-age=600"


def test_combat_profile_unavailable_does_not_block_corporation_report(monkeypatch):
    monkeypatch.setattr(corporations, "load_zkill_combat_profile", lambda corporation_id: None)
    response = TestClient(app).get("/api/v1/corporations/98648714/combat-profile")
    assert response.status_code == 200
    assert response.json() == {"status": "unavailable", "source": "zKillboard", "corporation_id": 98648714}
    assert response.headers["cache-control"] == "public, max-age=60"
    assert TestClient(app).get("/api/v1/corporations/1/combat-profile").status_code == 422
