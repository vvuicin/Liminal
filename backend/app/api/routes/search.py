"""Typed public search across the currently supported entity kinds."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.api.routes.corporations import search_corporations, suggest_corporations
from app.api.routes.characters import search_characters, suggest_characters
from app.api.routes.systems import suggest_systems

router = APIRouter()
SEARCH_LIMIT = 20


def _system_result(match: dict[str, Any]) -> dict[str, Any]:
    name = match["j_name"]
    alias = match.get("anoik_name")
    return {
        "kind": "system", "id": match["solar_system_id"], "label": name,
        "detail": alias if alias and alias.casefold() != name.casefold() else f"ID {match['solar_system_id']}",
        "href": match["system_url"],
    }


def _corporation_result(match: dict[str, Any]) -> dict[str, Any]:
    ticker = match.get("ticker")
    ticker_prefix = f"[{ticker}] · " if ticker else ""
    return {
        "kind": "corporation", "id": match["corporation_id"],
        "label": match.get("name") or "Corporation name pending",
        "detail": f"{ticker_prefix}ID {match['corporation_id']}",
        "href": f"/?corporation={match['corporation_id']}",
    }


def _character_result(match: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "character", "id": match["character_id"],
            "label": match.get("name") or "Character name pending",
            "detail": f"ID {match['character_id']}",
            "href": f"/?character={match['character_id']}"}


def _combine_results(
    systems: list[dict[str, Any]], corporations: list[dict[str, Any]],
    characters: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Interleave entity kinds so a long system list cannot hide corporations."""
    matches = []
    for index in range(max(len(systems), len(corporations), len(characters))):
        if index < len(systems):
            matches.append(_system_result(systems[index]))
        if index < len(corporations):
            matches.append(_corporation_result(corporations[index]))
        if index < len(characters):
            matches.append(_character_result(characters[index]))
    return matches[:SEARCH_LIMIT], len(matches) > SEARCH_LIMIT


@router.get("/search/suggest")
def suggest_search(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    """Combine local prefixes without public ESI requests while typing."""
    systems = suggest_systems(q)
    corporations = suggest_corporations(q)
    characters = suggest_characters(q)
    matches, trimmed = _combine_results(systems["matches"], corporations["matches"], characters["matches"])
    return {"matches": matches, "has_more": trimmed or systems["has_more"] or corporations["has_more"] or characters["has_more"]}


@router.get("/search")
def search(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    """Retain corporation fragment and exact public lookup on explicit submission."""
    systems = suggest_systems(q)
    query = q.strip()
    corporations = ({"matches": [], "lookup_status": "local"}
                    if query.isascii() and query.isdecimal() and len(query) <= 6
                    else search_corporations(q))
    characters = ({"matches": [], "lookup_status": "local"}
                  if query.isascii() and query.isdecimal() and len(query) <= 6
                  else search_characters(q))
    if query.isdecimal() and characters["matches"]:
        corporations["matches"] = [row for row in corporations["matches"]
                                    if row.get("source") != "id"]
    matches, trimmed = _combine_results(systems["matches"], corporations["matches"], characters["matches"])
    return {
        "matches": matches,
        "has_more": trimmed or systems["has_more"] or len(corporations["matches"]) >= SEARCH_LIMIT or len(characters["matches"]) >= SEARCH_LIMIT,
        "lookup_status": ("unavailable" if "unavailable" in (corporations["lookup_status"], characters["lookup_status"])
                          else "local"),
    }
