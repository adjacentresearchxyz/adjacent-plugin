---
name: kalshi-mcp
description: Use when connecting Kalshi's hosted MCP, reading a Kalshi portfolio through that connector, or handing the user a market link to submit on Kalshi.
version: 1.0.0
category: software-development
allowed-tools:
  - Bash
---

# Kalshi MCP

Connect `https://api.elections.kalshi.com/mcp` over Streamable HTTP.

This connector is not an FCM. Do not pass `--fcm kalshi`. `scripts/rebalance-index.py --exchange kalshi` still posts through the RSA adapter. Load `kalshi-api` for that HTTP path.

Public market tools need no account. `get_balance`, `get_positions`, `get_orders`, `get_fills`, and `get_settlements` need OAuth scope `read::mcp_portfolio`. A Kalshi API key is not an OAuth client secret. Do not put `KALSHI_API_KEY`, `KALSHI_PASSPHRASE`, or the RSA key into this connector.

The connector does not place or cancel orders, transfer funds, or save trade drafts.

## Read

- `search_markets`
- `get_event_odds`
- `get_market`
- `get_market_orderbook`
- `get_market_links`

`get_market_links` returns a link with YES or NO selected. The user reviews and submits the order on Kalshi. Call it for the ticker and the side. Do not invent argument names.

Do not call `buy_event_contract`. That tool belongs to Public. Load `public-fcm` for a Public route.

Perps tools are not an index book. Confirm with the user before creating or deleting a price alert.
