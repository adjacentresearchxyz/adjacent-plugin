---
name: public-fcm
description: Use when routing a Kalshi-listed contract through Public, IBKR, or Robinhood, or when syncing Public event contracts into a position file.
version: 1.0.0
category: software-development
allowed-tools:
  - Bash
---

# Public FCM

Kalshi is the listing exchange. Public, IBKR, and Robinhood are FCMs.
Kalshi's hosted MCP is a different connector. Load `kalshi-mcp` for it.

If the Public MCP at `https://mcp.public.com/mcp` is not connected, stop and ask the user to add it.

Build the book with `index_book` in `scripts/index_book.py`. Pass the index detail and the rates keyed by id.

Constituent rows that carry a `market_id` are the book. Otherwise read `implied_sleeves`. MSRY is read from `implied_sleeves`. `constituents.data` being empty is not an empty book.

## Plan

`scripts/plan-index.py` reads a local index detail and an optional rates file, prints the legs, and leaves buys and sells empty. `status` `unsized` means the sizing rule is unset. Do not pass that document to `scripts/rebalance-index.py`. Do not invent contract counts.

Route with `scripts/rebalance-index.py --fcm public`. A real run prints the orders and exits 2. It does not send them.

A ready order is arguments for `buy_event_contract`: `contract_symbol`, `quantity`, and `limit_price`. `quantity` is a string. `contract_symbol` is `KALSHI.<ticker>.Y` or `.N`.

Show `orders`. Wait for the user to accept. Then call `buy_event_contract` with those three arguments. Do not send `rejected` rows.

A sell is rejected. The Public MCP buys event contracts and does not sell them. A missing side is rejected.

A `market_id` that does not start with `kalshi:` is rejected. An index slug such as `presr_kalshi` is not a contract.

A `mid` above 1 and at most 100 is a 0-100 quote. 73 becomes a limit of 0.73.

If `index_book` returns `book` `incomplete`, stop. A truncated constituent page is not the book.

Do not call Kalshi's order API for an FCM route.

IBKR and Robinhood stay closed. The reason is `event contracts are not on this MCP`.

## Sync positions

Run this only after the user asks to sync one slug. `get_portfolio` runs in that user's Public session. Do not schedule it.

1. If `https://mcp.public.com/mcp` is not connected, stop and ask the user to add it. Do not put a secret in the plugin.
2. Call `get_portfolio` once. Omit `account_id` unless the user names an account. If the user names an account, pass that `account_id` and no other. Tell the user the `accountType` before writing the file, for example `BROKERAGE`. Do not print `accountId`.
3. Write the tool JSON only to `data/positions/<slug>.public-portfolio.json` under `data_dir()`. Honor `ADJACENT_DATA_DIR`. Do not write `data/public-portfolio.json` or any path outside `data/positions/`. The script refuses any other portfolio path and does not delete it. After the script opens the allowed file, it deletes that file on every return, including exit 1. It deletes no other file. If the process dies before that return, delete that same path and no other file.
4. Call Adjacent `get` for the index. If the detail has `implied_sleeves` and no constituent `market_id`, call `get` for every `lower_rate_id` and every `upper_rate_id`, and build the rates object from `sources`. Do not run the script with three of four ids. Do not read the trading catalog as the book.
5. Run `scripts/sync-public-positions.py` with `--index`, `--portfolio`, `--detail`, and `--rates` when the book uses sleeves. If the exit is 2, show the stderr line and stop. Do not fill a partial sleeve book by hand. A partial book does not write, so do not treat `ignored_off_book` as a result.
6. Do not call `buy_event_contract`. Do not call `scripts/rebalance-index.py`. Do not flip `_placeholders`. There is no sell on this path.

`side_match` false records that the holding side is not the book leg's side. It is not a sell.

## Tracking error

1. Call Adjacent `price` with `type=index`, `id` equal to the slug, and `raw: true`.
2. Do not call `price` on a contract or a rate for this ingest. Do not pass `raw: false`.
3. Run `scripts/tracking-error.py --index <slug> --ingest-published <path>`.
4. Ingest exits 0 when no portfolio level file exists. That is success.
5. Ingest writes `data/positions/<slug>.index.level.series.json` and prints no tracking-error line.
6. Run diff with `scripts/tracking-error.py --index <slug>` and no `--ingest-published`.
7. Diff exits 2 until `data/positions/<slug>.portfolio.level.series.json` exists.
8. Do not write that replication file. Do not build it from positions, notionals, or `pnl_pct_mid`.
