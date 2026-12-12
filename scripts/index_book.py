"""Read an index book from constituent rows or implied sleeves.

A constituent row that carries a market_id is a leg. Those rows win
even when implied_sleeves is also present. An empty constituents.data
array is not an empty book when the sleeves resolve to market ids.
A truncated constituent page is book "incomplete" and has no legs.
"""

from __future__ import annotations

from typing import Any


def index_book(detail: dict[str, Any], rates_by_id: dict[str, Any]) -> dict[str, Any]:
    slug = _slug(detail)
    rows = _constituent_rows(detail)
    if rows == "incomplete":
        return {"index": slug, "book": "incomplete", "legs": []}
    if rows:
        return {
            "index": slug,
            "book": "constituents",
            "legs": [_constituent_leg(row) for row in rows],
        }
    legs = _sleeve_legs(detail.get("implied_sleeves"), rates_by_id or {})
    if legs:
        return {"index": slug, "book": "sleeves", "legs": legs}
    return {"index": slug, "book": "empty", "legs": []}


def _slug(detail: dict[str, Any]) -> str:
    for key in ("index_id", "index", "slug", "id"):
        value = detail.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _constituent_rows(detail: dict[str, Any]) -> list[dict[str, Any]] | str:
    raw = detail.get("constituents")
    if isinstance(raw, dict):
        rows = raw.get("data")
        if rows is None:
            rows = []
        meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
        total = meta.get("total")
        short = isinstance(total, int) and isinstance(rows, list) and total > len(rows)
        if raw.get("truncated") is True or short:
            return "incomplete"
    elif isinstance(raw, list):
        rows = raw
    else:
        rows = []
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("market_id")]


def _constituent_leg(row: dict[str, Any]) -> dict[str, Any]:
    weight = row.get("weight", row.get("target_weight"))
    side = row.get("side") or "yes"
    market_id = str(row["market_id"])
    exchange = market_id.split(":", 1)[0] if ":" in market_id else None
    return {
        "market_id": market_id,
        "exchange": exchange,
        "side": side,
        "sleeve": row.get("sleeve"),
        "role": "constituent",
        "rate_id": row.get("rate_id"),
        "weight": weight,
    }


def _sleeve_legs(sleeves: Any, rates_by_id: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(sleeves, list):
        return []
    legs: list[dict[str, Any]] = []
    for sleeve in sleeves:
        if not isinstance(sleeve, dict):
            continue
        name = sleeve.get("sleeve")
        weight = sleeve.get("weight")
        for role, key in (("lower", "lower_rate_id"), ("upper", "upper_rate_id")):
            rate_id = sleeve.get(key)
            rate = rates_by_id.get(rate_id) if isinstance(rate_id, str) else None
            sources = rate.get("sources") if isinstance(rate, dict) else None
            if not isinstance(sources, list):
                continue
            for source in sources:
                if not isinstance(source, dict):
                    continue
                market_id = source.get("market_id")
                if not market_id:
                    continue
                exchange = (
                    market_id.split(":", 1)[0]
                    if isinstance(market_id, str) and ":" in market_id
                    else None
                )
                legs.append(
                    {
                        "market_id": market_id,
                        "exchange": exchange,
                        "side": "yes",
                        "sleeve": name,
                        "role": role,
                        "rate_id": rate_id,
                        "weight": weight,
                    }
                )
    return legs
