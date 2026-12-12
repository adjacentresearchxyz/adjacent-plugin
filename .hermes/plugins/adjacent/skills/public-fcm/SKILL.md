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

Route with `scripts/rebalance-index.py --fcm public`. A real run prints the orders and exits 2. It does not send them.

A ready order is arguments for `buy_event_contract`: `contract_symbol`, `quantity`, and `limit_price`. `quantity` is a string. `contract_symbol` is `KALSHI.<ticker>.Y` or `.N`.

Show `orders`. Wait for the user to accept. Then call `buy_event_contract` with those three arguments. Do not send `rejected` rows.

A sell is rejected. The Public MCP buys event contracts and does not sell them. A missing side is rejected.

A `market_id` that does not start with `kalshi:` is rejected. An index slug such as `presr_kalshi` is not a contract.

A `mid` above 1 and at most 100 is a 0-100 quote. 73 becomes a limit of 0.73.

If `index_book` returns `book` `incomplete`, stop. A truncated constituent page is not the book.

Do not call Kalshi's order API for an FCM route.

IBKR and Robinhood stay closed. The reason is `event contracts are not on this MCP`.
