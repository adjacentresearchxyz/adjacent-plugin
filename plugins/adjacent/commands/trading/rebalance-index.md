---
name: rebalance-index
description: Direct-index rebalance for any Adjacent index. Reads the catalog, computes drift via MCP, posts Kalshi orders, routes with --fcm, or prints the plan with --dry-run.
allowed-tools:
  - adjacent-markets/list
  - adjacent-markets/get
  - adjacent-markets/find
  - adjacent-markets/price
  - adjacent-markets-dev/list
  - adjacent-markets-dev/get
  - adjacent-markets-dev/find
  - adjacent-markets-dev/price
  - Bash
argument-hint: "--index <slug> [--exchange kalshi] [--fcm public|ibkr|hood] [--dry-run | --json] [--allow-weekend]"
---

# Rebalance index

Run the direct-index rebalance for any Adjacent index. Load
`adjacent-direct-index` first. Load `kalshi-direct-indexing` and
`kalshi-api` when posting to Kalshi. Load `public-fcm` when `--fcm`
is set. Load `kalshi-mcp` for Kalshi's hosted connector. That connector
does not place orders. This command still posts to Kalshi through the
RSA adapter when `--fcm` is unset.

## Arguments

| Flag | Effect |
| --- | --- |
| `--index <slug>` | required; catalog key in `data/adjacent_direct_indices.json` |
| `--exchange <name>` | optional; defaults to catalog `exchange` field, then `kalshi` |
| `--fcm <name>` | route through `public`, `ibkr`, or `hood` instead of posting to Kalshi |
| `--dry-run` | compute plan, print, do not place orders; bypasses weekend gate |
| `--json` | compute plan, emit JSON to stdout, do not place; bypasses weekend gate |
| `--allow-weekend` | bypass the weekday-only default when actually placing orders |

## Workflow

1. Read `<data-dir>/adjacent_direct_indices.json`. Refuse to
   run if `_schema._placeholders.value` is not `false` (the
   `scripts/rebalance-index.py` fail-closed guard does this).
2. Refuse to run on weekends (Saturday or Sunday UTC at placement time)
   unless `--allow-weekend` is set. `--dry-run` and `--json` skip this
   gate so users can preview weekend plans.
3. Call `get` on the target index. Build the book with `index_book`
   in `scripts/index_book.py`. Constituent rows that carry a
   `market_id` are the legs. Otherwise use `implied_sleeves`.
   `constituents.data` being empty is not an empty book.
4. For each leg, call `price(market_id, "1d")` with
   `raw: false` for a compact summary.
5. Compute `drift = (current_weight - target_weight) / target_weight`.
6. Sell queue: drift >= +1% (over-allocated), or names flagged for
   removal in the catalog.
7. Buy queue: positive target_weight and currently under-allocated or
   new, sorted by target_weight descending.
8. For `--dry-run` / `--json` with no `--fcm`: stop here and print the plan.
9. With `--fcm`: pipe the plan into `scripts/rebalance-index.py --index <slug>
   --fcm <name>`. `--dry-run` and `--json` print the intents and exit 0.
   A real `public` run prints the intents and exits 2. It does not send
   them. `ibkr` and `hood` are closed. Load `public-fcm` before an order call.
10. Else: pipe the plan into `scripts/rebalance-index.py --index <slug>
    --exchange <name>`.
11. After fills: run `scripts/tracking-index.py --index <slug> --json`,
    then `/charts/datawrapper-publish <chart-id> --csv /dev/stdin` on
    the rebuilt tracking table.

Use `adjacent-markets-dev` when `ADJACENT_API_KEY` is unset; otherwise
prod (`adjacent-markets`). The `secret-redactor` hook strips any
`ADJACENT_API_KEY` or `KALSHI_*` value from Bash output before the
host persists the trajectory log.
