import pytest
from app.esi.client import (
    EsiCircuitOpen,
    EsiClient,
    EsiErrorBudget,
    TransportResponse,
)


def test_error_budget_opens_below_twenty_until_reset() -> None:
    now = [100.0]
    calls = []

    def transport(url: str, body: object, timeout: float) -> TransportResponse:
        calls.append((url, body, timeout))
        return TransportResponse(
            200,
            {"X-ESI-Error-Limit-Remain": "19", "X-ESI-Error-Limit-Reset": "30"},
            [{"category": "character", "id": 1, "name": "Pilot"}],
        )

    client = EsiClient(
        transport=transport,
        error_budget=EsiErrorBudget(clock=lambda: now[0]),
    )
    assert client.resolve_names([1])[0]["name"] == "Pilot"
    with pytest.raises(EsiCircuitOpen) as caught:
        client.resolve_names([1])
    assert caught.value.retry_after == pytest.approx(30.0)
    assert len(calls) == 1

    now[0] += 30
    client.resolve_names([1])
    assert len(calls) == 2


def test_client_rejects_oversized_or_nonpositive_name_batches_without_http() -> None:
    client = EsiClient(transport=lambda *_: pytest.fail("transport must not be called"))
    with pytest.raises(ValueError):
        client.resolve_names(list(range(1, 1002)))
    with pytest.raises(ValueError):
        client.resolve_names([0])


def test_public_corporation_get_uses_compatibility_date_and_etag() -> None:
    requests = []

    def get_transport(url: str, headers: dict[str, str], timeout: float) -> TransportResponse:
        requests.append((url, headers, timeout))
        return TransportResponse(304, {"cache-control": "public, max-age=3600"}, None)

    client = EsiClient(get_transport=get_transport)
    result = client.get_public_corporation(98648714, etag='W/"old"')

    assert result.status == 304
    assert requests == [(
        "https://esi.evetech.net/corporations/98648714/",
        {"X-Compatibility-Date": "2026-07-21", "If-None-Match": 'W/"old"'},
        30.0,
    )]


def test_public_corporation_get_rejects_npc_ids_without_http() -> None:
    client = EsiClient(get_transport=lambda *_: pytest.fail("HTTP must not be called"))
    with pytest.raises(ValueError):
        client.get_public_corporation(1000001)


def test_public_corporation_get_respects_configured_esi_host() -> None:
    requests = []

    def get_transport(url, headers, timeout):
        requests.append(url)
        return TransportResponse(200, {}, {"name": "Example"})

    client = EsiClient(base_url="https://test.example/esi/latest", get_transport=get_transport)
    client.get_public_corporation(98648714)
    assert requests == ["https://test.example/esi/corporations/98648714/"]


def test_tranquility_status_uses_public_esi_status_route() -> None:
    requests = []

    def get_transport(url, headers, timeout):
        requests.append((url, headers, timeout))
        return TransportResponse(200, {}, {
            "players": 12345,
            "server_version": "1234567",
            "start_time": "2026-11-18T11:00:00Z",
        })

    client = EsiClient(get_transport=get_transport, timeout=5)
    assert client.get_tranquility_status()["players"] == 12345
    assert requests == [(
        "https://esi.evetech.net/status/",
        {"X-Compatibility-Date": "2026-07-21"},
        5,
    )]
