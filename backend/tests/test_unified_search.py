"""One public search surface for systems and corporations."""

from fastapi.testclient import TestClient
import pytest

from app.api.routes import search as search_routes
from app.main import app


@pytest.fixture(autouse=True)
def empty_characters(monkeypatch):
    monkeypatch.setattr(search_routes, "suggest_characters", lambda q: {"matches": [], "has_more": False})
    monkeypatch.setattr(search_routes, "search_characters", lambda q: {"matches": [], "lookup_status": "local"})


def test_suggestions_mix_typed_results_without_full_public_lookup(monkeypatch):
    monkeypatch.setattr(search_routes, "suggest_systems", lambda q: {
        "matches": [{"solar_system_id": 31000005, "j_name": "Thera",
                     "anoik_name": None, "system_url": "/?system=Thera"}],
        "has_more": False,
    })
    monkeypatch.setattr(search_routes, "suggest_corporations", lambda q: {
        "matches": [{"corporation_id": 29990001, "name": "The Wanderers",
                     "ticker": "THW", "source": "local"}],
        "has_more": False,
    })
    monkeypatch.setattr(search_routes, "search_corporations", lambda q: (_ for _ in ()).throw(
        AssertionError("suggestions must not run public exact-name lookup")))

    response = TestClient(app).get("/api/v1/search/suggest", params={"q": "th"})

    assert response.status_code == 200
    assert response.json() == {
        "matches": [
            {"kind": "system", "id": 31000005, "label": "Thera", "detail": "ID 31000005", "href": "/?system=Thera"},
            {"kind": "corporation", "id": 29990001, "label": "The Wanderers",
             "detail": "[THW] · ID 29990001", "href": "/?corporation=29990001"},
        ],
        "has_more": False,
    }


def test_submitted_search_keeps_corporation_fragment_results_and_systems(monkeypatch):
    monkeypatch.setattr(search_routes, "suggest_systems", lambda q: {
        "matches": [{"solar_system_id": 31000005, "j_name": "Thera",
                     "anoik_name": None, "system_url": "/?system=Thera"}], "has_more": False})
    monkeypatch.setattr(search_routes, "search_corporations", lambda q: {
        "matches": [{"corporation_id": 29990001, "name": "The Wanderers",
                     "ticker": None, "source": "local"}], "lookup_status": "local"})

    response = TestClient(app).get("/api/v1/search", params={"q": "thera"})

    assert response.status_code == 200
    assert [(row["kind"], row["id"]) for row in response.json()["matches"]] == [
        ("system", 31000005), ("corporation", 29990001),
    ]
    assert response.json()["lookup_status"] == "local"


def test_suggestions_cap_combined_results_and_report_more(monkeypatch):
    monkeypatch.setattr(search_routes, "suggest_systems", lambda q: {
        "matches": [{"solar_system_id": 31000000 + index, "j_name": f"J{index:06d}",
                     "anoik_name": None, "system_url": f"/?system=J{index:06d}"}
                    for index in range(20)], "has_more": True})
    monkeypatch.setattr(search_routes, "suggest_corporations", lambda q: {
        "matches": [{"corporation_id": 29990000 + index, "name": f"J Corp {index}",
                     "ticker": None, "source": "local"} for index in range(20)], "has_more": False})

    response = TestClient(app).get("/api/v1/search/suggest", params={"q": "j1"})

    assert response.status_code == 200
    assert len(response.json()["matches"]) == 20
    assert {row["kind"] for row in response.json()["matches"]} == {"system", "corporation"}
    assert response.json()["has_more"] is True
    assert TestClient(app).get("/api/v1/search/suggest", params={"q": "j"}).status_code == 422


def test_bare_six_digit_system_search_skips_corporation_id_lookup(monkeypatch):
    system = {"solar_system_id": 31002119, "j_name": "J211908",
              "anoik_name": None, "system_url": "/?system=J211908"}
    monkeypatch.setattr(search_routes, "suggest_systems", lambda q: {
        "matches": [system], "has_more": False})
    monkeypatch.setattr(search_routes, "suggest_corporations", lambda q: {
        "matches": [], "has_more": False})
    monkeypatch.setattr(search_routes, "search_corporations", lambda q: (_ for _ in ()).throw(
        AssertionError("six-digit J-code must not be treated as a corporation ID")))

    client = TestClient(app)
    suggestion = client.get("/api/v1/search/suggest", params={"q": "211908"})
    submitted = client.get("/api/v1/search", params={"q": "211908"})

    expected = {"kind": "system", "id": 31002119, "label": "J211908",
                "detail": "ID 31002119", "href": "/?system=J211908"}
    assert suggestion.status_code == submitted.status_code == 200
    assert suggestion.json()["matches"] == [expected]
    assert submitted.json()["matches"] == [expected]


def test_character_suggestions_and_exact_submission_join_shared_results(monkeypatch):
    character = {"character_id": 90001234, "name": "Quiet Pilot"}
    monkeypatch.setattr(search_routes, "suggest_systems", lambda q: {"matches": [], "has_more": False})
    monkeypatch.setattr(search_routes, "suggest_corporations", lambda q: {"matches": [], "has_more": False})
    monkeypatch.setattr(search_routes, "search_corporations", lambda q: {"matches": [], "lookup_status": "local"})
    monkeypatch.setattr(search_routes, "suggest_characters", lambda q: {"matches": [character], "has_more": False})
    monkeypatch.setattr(search_routes, "search_characters", lambda q: {"matches": [character], "lookup_status": "local"})
    client = TestClient(app)
    expected = {"kind": "character", "id": 90001234, "label": "Quiet Pilot",
                "detail": "ID 90001234", "href": "/?character=90001234"}
    assert client.get("/api/v1/search/suggest", params={"q": "qu"}).json()["matches"] == [expected]
    assert client.get("/api/v1/search", params={"q": "Quiet Pilot"}).json()["matches"] == [expected]
