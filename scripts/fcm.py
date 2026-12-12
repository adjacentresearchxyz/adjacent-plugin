"""FCM registry. Routes a plan for a contract listed on an exchange.

Kalshi stays in EXCHANGES. public, ibkr, and hood route that listing.
route returns intents and missing env names. It does not open a socket.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any


PUBLIC_MCP = "https://mcp.public.com/mcp"
_CLOSED = "event contracts are not on this MCP"

FCMS: dict[str, dict[str, Any]] = {
    "public": {"status": "ready", "server": PUBLIC_MCP, "reason": None},
    "ibkr": {"status": "closed", "server": None, "reason": _CLOSED},
    "hood": {"status": "closed", "server": None, "reason": _CLOSED},
}


def route(fcm: str, plan: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    if fcm not in FCMS:
        raise SystemExit(
            f"error: unknown --fcm {fcm!r}; known: {','.join(sorted(FCMS))}"
        )
    spec = FCMS[fcm]
    orders: list[dict[str, Any]] = []
    if spec["status"] == "ready":
        orders = [_intent(action, leg) for action, leg in _plan_legs(plan)]
    results = {
        "fcm": fcm,
        "transport": "mcp",
        "status": spec["status"],
        "reason": spec["reason"],
        "orders": orders,
    }
    return results, []


def _plan_legs(plan: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    legs: list[tuple[str, dict[str, Any]]] = []
    for default_action, key in (("sell", "sells"), ("buy", "buys")):
        rows = plan.get(key) or []
        if not isinstance(rows, list):
            continue
        for leg in rows:
            if not isinstance(leg, dict):
                continue
            action = leg.get("action") or default_action
            legs.append((action, leg))
    return legs


def _intent(action: str, leg: dict[str, Any]) -> dict[str, Any]:
    side = leg.get("side") or "yes"
    return {
        "type": "EVENTCONTRACT",
        "symbol": _symbol(str(leg["market_id"]), side),
        "action": action,
        "quantity": int(leg["size"]),
        "limit_price": _limit_price(leg["mid"]),
    }


def _symbol(market_id: str, side: str) -> str:
    prefix = "kalshi:"
    raw = market_id[len(prefix):] if market_id.startswith(prefix) else market_id
    suffix = ".Y" if side == "yes" else ".N"
    return f"KALSHI.{raw}{suffix}"


def _limit_price(mid: Any) -> str:
    value = Decimal(str(mid))
    clamped = min(Decimal("0.99"), max(Decimal("0.01"), value))
    quantized = clamped.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(quantized, "f")
