---
name: public-fcm
description: Use when routing a Kalshi-listed contract through Public, IBKR, or Robinhood.
version: 1.0.0
category: software-development
allowed-tools:
  - Bash
---

# Public FCM

Kalshi is the listing exchange. Public, IBKR, and Robinhood are FCMs.

If the Public MCP at `https://mcp.public.com/mcp` is not connected, stop and ask the user to add it.

Build the book with `index_book` in `scripts/index_book.py`. Pass the index detail and the rates keyed by id.

Constituent rows that carry a `market_id` are the book. Otherwise read `implied_sleeves`. MSRY is read from `implied_sleeves`. `constituents.data` being empty is not an empty book.

Route with `scripts/rebalance-index.py --fcm public`. A real run prints the intents and exits 2. It does not send them.

Show the intents. Wait for the user to accept.

Only after the user accepts, call the Public MCP preflight and order tools with the symbol, quantity, and limit.

Do not call Kalshi's order API for an FCM route.

IBKR and Robinhood stay closed. The reason is `event contracts are not on this MCP`.
