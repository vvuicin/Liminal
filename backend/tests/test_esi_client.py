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
