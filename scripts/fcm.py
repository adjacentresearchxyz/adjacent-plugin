"""FCM registry. Routes a plan for a contract listed on an exchange.

Kalshi stays in EXCHANGES. public, ibkr, and hood route that listing.
route returns MCP tool arguments and missing env names. It does not open
a socket. A Public order is arguments for buy_event_contract. That tool
buys. It does not sell.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any


PUBLIC_MCP = "https://mcp.public.com/mcp"
_CLOSED = "event contracts are not on this MCP"
_NO_SELL = "the Public MCP buys event contracts and does not sell them"
_NOT_LISTED = "market_id is not a kalshi: ticker"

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
    rejected: list[dict[str, Any]] = []
    if spec["status"] == "ready":
        for action, leg in _plan_legs(plan):
            intent, reason = _intent(action, leg)
            if intent is None:
                rejected.append({"market_id": leg.get("market_id"), "reason": reason})
            else:
                orders.append(intent)
    status = spec["status"]
    reason = spec["reason"]
    if spec["status"] == "ready" and not orders:
        status = "closed"
        reason = rejected[0]["reason"] if rejected else "no buy to route"
    results = {
        "fcm": fcm,
        "transport": "mcp",
        "status": status,
        "reason": reason,
        "orders": orders,
        "rejected": rejected,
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
            legs.append((str(action), leg))
    return legs


def _intent(action: str, leg: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if action.strip().lower() != "buy":
        return None, _NO_SELL
    market_id = str(leg.get("market_id") or "")
    if not market_id.startswith("kalshi:") or not market_id[len("kalshi:"):]:
        return None, _NOT_LISTED
    suffix = _suffix(leg.get("side"))
    if suffix is None:
        return None, "side must be yes or no"
    quantity = _quantity(leg.get("size"))
    if quantity is None:
        return None, "quantity must be greater than 0"
    limit_price = _limit_price(leg.get("mid"))
    if limit_price is None:
        return None, "limit price is outside 0.01 to 0.99"
    return {
        "tool": "buy_event_contract",
        "contract_symbol": f"KALSHI.{market_id[len('kalshi:'):]}{suffix}",
        "quantity": quantity,
        "limit_price": limit_price,
    }, None


def _suffix(side: Any) -> str | None:
    if side is None:
        return None
    text = str(side).strip().lower()
    if text in ("yes", "y"):
        return ".Y"
    if text in ("no", "n"):
        return ".N"
    return None


def _quantity(size: Any) -> str | None:
    try:
        value = Decimal(str(size))
    except (ArithmeticError, ValueError, TypeError):
        return None
    if value <= 0:
        return None
    quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized <= 0:
        return None
    text = format(quantized, "f")
    if text.endswith(".00"):
        return text[:-3]
    return text


def _limit_price(mid: Any) -> str | None:
    try:
        value = Decimal(str(mid))
    except (ArithmeticError, ValueError, TypeError):
        return None
    if value <= 0 or value > 100:
        return None
    if value > 1:
        value = value / Decimal(100)
    clamped = min(Decimal("0.99"), max(Decimal("0.01"), value))
    quantized = clamped.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(quantized, "f")
