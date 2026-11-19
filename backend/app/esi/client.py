"""Central ESI HTTP client and error-limit circuit breaker."""
from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class EsiCircuitOpen(RuntimeError):
    """Raised before a request while ESI's shared error budget is unsafe."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"ESI error-budget circuit is open for {retry_after:.1f}s")
        self.retry_after = retry_after


class EsiResponseError(RuntimeError):
    def __init__(self, status: int, payload: Any = None) -> None:
        super().__init__(f"ESI returned HTTP {status}")
        self.status = status
        self.payload = payload


@dataclass(frozen=True)
class TransportResponse:
    status: int
    headers: Mapping[str, str]
    payload: Any


class Transport(Protocol):
    def __call__(self, url: str, body: Any, timeout: float) -> TransportResponse: ...


class GetTransport(Protocol):
    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> TransportResponse: ...


def urllib_transport(url: str, body: Any, timeout: float) -> TransportResponse:
    request = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "Liminal/0.1"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return TransportResponse(
                response.status,
                {name.lower(): value for name, value in response.headers.items()},
                json.load(response),
            )
    except HTTPError as error:
        try:
            payload = json.load(error)
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = None
        return TransportResponse(
            error.code,
            {name.lower(): value for name, value in error.headers.items()},
            payload,
        )


def urllib_get_transport(
    url: str, headers: Mapping[str, str], timeout: float,
) -> TransportResponse:
    request = Request(
        url,
        headers={"User-Agent": "Liminal/0.1", **headers},
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return TransportResponse(
                response.status,
                {name.lower(): value for name, value in response.headers.items()},
                json.load(response),
            )
    except HTTPError as error:
        try:
            payload = json.load(error)
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = None
        return TransportResponse(
            error.code,
            {name.lower(): value for name, value in error.headers.items()},
            payload,
        )


class EsiErrorBudget:
    def __init__(self, threshold: int = 20, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.threshold = threshold
        self._clock = clock
        self._blocked_until = 0.0
        self.last_remaining: int | None = None
        self.last_reset_seconds: int | None = None

    def check(self) -> None:
        remaining = self._blocked_until - self._clock()
        if remaining > 0:
            raise EsiCircuitOpen(remaining)

    def observe(self, headers: Mapping[str, str]) -> None:
        normalized = {name.lower(): value for name, value in headers.items()}
        try:
            remaining = int(normalized["x-esi-error-limit-remain"])
        except (KeyError, TypeError, ValueError):
            return
        try:
            reset_seconds = max(1, int(normalized.get("x-esi-error-limit-reset", "60")))
        except (TypeError, ValueError):
            reset_seconds = 60
        self.last_remaining = remaining
        self.last_reset_seconds = reset_seconds
        if remaining >= self.threshold:
            return
        self._blocked_until = max(self._blocked_until, self._clock() + reset_seconds)

    def snapshot(self) -> dict[str, int | float | bool | None]:
        blocked_for = max(0.0, self._blocked_until - self._clock())
        return {
            "remaining": self.last_remaining,
            "reset_seconds": self.last_reset_seconds,
            "threshold": self.threshold,
            "circuit_open": blocked_for > 0,
            "retry_after_seconds": blocked_for,
        }


class EsiClient:
    """The only production path for ESI HTTP calls."""

    def __init__(
        self,
        *,
        base_url: str = "https://esi.evetech.net/latest",
        timeout: float = 30.0,
        transport: Transport = urllib_transport,
        get_transport: GetTransport = urllib_get_transport,
        error_budget: EsiErrorBudget | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport
        self.get_transport = get_transport
        self.error_budget = error_budget or EsiErrorBudget()

    def post(self, path: str, body: Any) -> Any:
        self.error_budget.check()
        response = self.transport(f"{self.base_url}/{path.lstrip('/')}", body, self.timeout)
        self.error_budget.observe(response.headers)
        if response.status < 200 or response.status >= 300:
            raise EsiResponseError(response.status, response.payload)
        return response.payload

    def resolve_names(self, ids: list[int]) -> list[dict[str, Any]]:
        if not ids or len(ids) > 1000 or any(item <= 0 for item in ids):
            raise ValueError("ESI name batches require 1-1000 positive IDs")
        payload = self.post("universe/names/", ids)
        if not isinstance(payload, list):
            raise TypeError("ESI universe/names response was not a list")
        return payload

    def resolve_ids(self, names: list[str]) -> dict[str, Any]:
        if not names or len(names) > 1000:
            raise ValueError("ESI ID batches require 1-1000 names")
        payload = self.post("universe/ids/", names)
        if not isinstance(payload, dict):
            raise TypeError("ESI universe/ids response was not an object")
        return payload

    def get_public_corporation(
        self, corporation_id: int, *, etag: str | None = None,
    ) -> TransportResponse:
        if corporation_id < 2_000_000:
            raise ValueError("Public corporation profile requires a player corporation ID")
        self.error_budget.check()
        headers = {"X-Compatibility-Date": "2026-07-21"}
        if etag:
            headers["If-None-Match"] = etag
        response = self.get_transport(
            f"{self.base_url.removesuffix('/latest')}/corporations/{corporation_id}/",
            headers,
            self.timeout,
        )
        self.error_budget.observe(response.headers)
        if response.status != 304 and not 200 <= response.status < 300:
            raise EsiResponseError(response.status, response.payload)
        return response

    def get_public_character(self, character_id: int, *, history: bool = False) -> TransportResponse:
        if character_id <= 0:
            raise ValueError("Character ID must be positive")
        self.error_budget.check()
        suffix = "corporationhistory/" if history else ""
        response = self.get_transport(
            f"{self.base_url.removesuffix('/latest')}/characters/{character_id}/{suffix}",
            {"X-Compatibility-Date": "2026-07-21"}, self.timeout,
        )
        self.error_budget.observe(response.headers)
        if not 200 <= response.status < 300:
            raise EsiResponseError(response.status, response.payload)
        return response

    def get_tranquility_status(self) -> Any:
        self.error_budget.check()
        response = self.get_transport(
            f"{self.base_url.removesuffix('/latest')}/status/",
            {"X-Compatibility-Date": "2026-07-21"},
            self.timeout,
        )
        self.error_budget.observe(response.headers)
        if not 200 <= response.status < 300:
            raise EsiResponseError(response.status, response.payload)
        return response.payload
