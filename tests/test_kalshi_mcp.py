"""Kalshi's hosted MCP is a read connector. It does not place orders."""

from __future__ import annotations

from tests._hookutil import ROOT


def _skill() -> str:
    path = ROOT / "plugins" / "adjacent" / "skills" / "kalshi-mcp" / "SKILL.md"
    return path.read_text(encoding="utf-8")


def test_hosted_connector_hands_off_a_link():
    text = _skill()
    assert "https://api.elections.kalshi.com/mcp" in text
    assert "get_market_links" in text
    assert "does not place or cancel orders" in text
    assert "Do not call `buy_event_contract`" in text
    assert "Do not pass `--fcm kalshi`" in text
    assert "KALSHI_API_KEY" in text
    assert "post /v2/portfolio/orders" not in text.lower()
