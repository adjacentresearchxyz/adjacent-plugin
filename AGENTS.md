# AGENTS.md - adjacent-plugin

How any agent or human should behave when authoring, running, or
scaffolding anything via this Adjacent plugin repository.

## Pricing convention (the core rule)

Per-leg P&L uses the mid quote when a mid exists. The Adjacent indices
publish an ask and a bid for yes and for no. The `price` MCP tool returns
compact summaries or raw timeseries with `bid`, `ask`, and `mid`. Using
the ask or the bid instead of the mid overstates or understates slippage.
Tracking error is the index-level difference, not mid-quote math.

- Rebalance decisions fire on mid price moves, not on last-trade prints.
- News correlation: align timestamps at the minute, compare mid deltas
  only.
- The `conventions` hook refuses any P&L line whose unit is `pp` instead of
  `%`.

## MCP tiers

| Tier | Used when |
| --- | --- |
| 15-min delayed | public, no `ADJACENT_API_KEY`, fine for non-cost-sensitive workflows |
| Realtime | `ADJACENT_API_KEY` set, required for rebalance and live alerts |

Default to `adjacent-markets-dev` for broadcasting and experimentation.
Promote to `adjacent-markets` when the workflow publishes or is being demoed
to a paying user.

## Listing exchange and FCMs

Kalshi is the listing exchange. `scripts/rebalance-index.py` posts to
Kalshi only when `--fcm` is unset. Public, IBKR, and Robinhood are FCMs.
The names are `public`, `ibkr`, and `hood`. Pass one with `--fcm`. Do not
add those names to `EXCHANGES`.

Only Public's MCP places event contracts, and that tool only buys.
Kalshi's hosted MCP does not place or cancel orders. The server is
`https://api.elections.kalshi.com/mcp`. Load `kalshi-mcp`. It is not an
FCM. A Kalshi API key is not that connector's credential.
Public's server is `https://mcp.public.com/mcp`. A ready order is the
`buy_event_contract` arguments `contract_symbol`, `quantity`, and
`limit_price`. A placing `--fcm public` run prints those arguments and
exits 2 only when `catalog_check` passes and `status` is `ready`.
Unless `_schema._placeholders.value` is false, that run raises
`SystemExit` and prints no orders. `--dry-run` and `--json` print the
route JSON and return 0 without `catalog_check`. The agent calls the
tool after the user accepts. This process does not send them. A sell,
a missing side, a non-`kalshi:` id, or a quantity that rounds to 0 is
`rejected`. A `mid` of 0 or below, or above 100, is `rejected`. A `mid`
above 1 and at most 100 is a 0-100 quote. The limit is then clamped to
0.01-0.99.
IBKR and Robinhood are closed. The reason is
`event contracts are not on this MCP`. `index_book` returns `incomplete`
when the constituent page is truncated. That page is not the book.

A plan leg keeps the listing id, for example `kalshi:KXU3-26DEC-T3.9`.
`scripts/index_book.py` reads the book. Constituent rows that carry a
`market_id` are the book. Otherwise the book is `implied_sleeves`. MSRY
is read from `implied_sleeves`. `constituents.data` being empty is not an
empty book.

Kalshi specifics:

- Use the V2 order endpoint (`/v2/portfolio/orders`); V1 is deprecated.
- RSA-PSS signing via `KALSHI_RSA_KEY_PATH`. `KALSHI_API_KEY` is the key
  id, `KALSHI_PASSPHRASE` is the human passphrase; neither is ever logged.
- Account balance quirks: settlements debit / credit on `close`, not on
  `fill`. The rebalance script reconciles `settled` vs `pending`.

## Skill discovery

Skill YAML `description` fields are triggering conditions only. They
start with `Use when` and do not summarize the workflow, so agents
load the body instead of improvising from the blurb.

`using-adjacent` is the session bootstrap: load the matching Adjacent
skill before discovery, pricing, charts, briefs, or orders. No mid,
move, tracking error, or P&L figure without a fresh `price` call or
producer script in this turn. Typed failures are answers. Never invent
an endpoint response.

## Writing rules (enforced by `hooks/pre-tool-use/conventions.py`)

- ASCII `-` bullets; never the unicode bullet glyph (codepoint U+2022).
- `%` (percent); never `pp` (percentage points).
- No em-dash anywhere; use `-` or `:` or rephrase.
- No emojis in body, tables, chart titles, log lines.
- ASCII `-` inside numeric ranges (`4-7%`) is fine.
- Currency: `$100` not `100 USD`. Decimal: `0.012` not `.012`.
  Date: `YYYY-MM-DD`.

## Position file schema

Each `data/positions/<slug>.json` (read by `scripts/portfolio-snapshot.py`)
holds:

```json
{
  "format_version": 1,
  "_schema_ref": "fields_per_position and producers are documented in AGENTS.md section 'Position file schema'.",
  "index": "<slug>",
  "exchange": "kalshi",
  "positions": [],
  "last_fill_ts": null,
  "as_of": null
}
```

Each entry in `positions` carries:

| Field | Meaning |
| --- | --- |
| `market_id` | `platform:raw` form; matches Adjacent MCP id |
| `size` | signed contract count, a JSON integer when whole, otherwise a decimal such as `0.4` |
| `side` | `yes` or `no` |
| `notional` | abs cash notional at a mid greater than 0 and at most 1, omitted until that mid exists |
| `mid` | current mid-quote price, `0.0`-`1.0` |
| `mid_open` | mid quote at fill time (for `move_1d`) |
| `cost_basis` | average fill price for P&L |
| `current_weight` | `notional / total_portfolio_NAV` |
| `index` | slug of the index this position belongs to |
| `exchange` | which adapter owns this position - `kalshi` today |
| `fcm` | holder of the contracts, `public` when `scripts/sync-public-positions.py` wrote the file, not an exchange name |
| `sleeve`, `role`, `rate_id`, `weight` | copied from the one book leg with this `market_id`, omitted when several legs share that id |
| `fees` | realized fees for this position, dollars |
| `fill_queue_pct` | absolute mid-vs-fill deviation, in `%` |
| `as_of` | ISO timestamp of the latest fill |

`scripts/portfolio-snapshot.py` reads `data/positions/<slug>.json`. It
neither calls an exchange nor writes the file.
`scripts/sync-public-positions.py` writes that file from a local Public
`get_portfolio` payload and `index_book`. It sets `fcm` to `public` and
`exchange` to `kalshi`. It omits `notional` until a mid greater
than 0 and at most 1 exists, so the snapshot reader prints exposure
`$0.00` until then. That figure is not a NAV. When several book legs
share one `market_id`, the written position omits `sleeve`, `role`,
`rate_id`, and `weight`.
`scripts/tracking-index.py` reads that file and writes `pnl_pct_mid` in
`data/tracking/<slug>.json` as the per-leg return versus cost basis.
That field is not tracking error. `scripts/chart-index.py` rebases
`data/positions/<slug>.index.level.series.json` to 100 at its first
point when that file exists. It rebases
`data/positions/<slug>.portfolio.level.series.json` to 100 at that
file's first point when the file exists. The portfolio column stays
blank when the portfolio level file is absent. Without the published
level file, the script rebases `data/positions/<slug>.index.series.json`
and `data/positions/<slug>.portfolio.series.json` to 100 at the
timestamp in `data/positions/<slug>.last_fill_ts`. The CSV columns are
`ts`, `index`, and `portfolio`. The script does not subtract the series
and does not write the replication file. Tracking error is the
replication level minus the published level, in `%`.
`scripts/tracking-error.py` copies a raw index price series to
`data/positions/<slug>.index.level.series.json`. It subtracts the
replication series in
`data/positions/<slug>.portfolio.level.series.json` only when that file
exists.

## Direct index rebalance cron

Runs weekdays 16:00 ET for any index whose catalog record is present. The
plugin slash-command equivalent is `/trading/rebalance-index`:

1. Pull constituents + weights from the `adjacent-direct-index` skill
   guidance and the trading catalog under
   `data/adjacent_direct_indices.json`. The plugin does not ship
   public Adjacent slugs baked in - any per-slug metadata for briefs
   / charts / Q&A is discovered at runtime via
   `mcp__adjacent_markets_dev__list(type=index)` and is never the
   input to a plan.
2. Pull live prices via `price` MCP with `raw: false` for each market.
3. Compute drift = `(current_weight - target_weight) / target_weight`.
4. Sell constituents with drift >= +1% (mid-based) and any name flagged
   for removal in the catalog.
5. Buy new constituents with positive target weight, sized to fill the
   notional target.
6. Track-fill reconcile; emit tracking table.

Weekday 1% drift is not tracking error, and it is not the trigger for an
implied-level index.

The shipped catalog ships with `_schema._placeholders.value: true`, so any
attempt to place orders before the user has replaced the example tickers
is refused by the fail-closed guard.

## Index-mover thresholds

| Horizon | Threshold | Action |
| --- | --- | --- |
| 1D | `|move| >= 1.5%` | alert + append to movers log |
| 7D | `|move| >= 4%` | alert + append to movers log |
| 30D | `|move| >= 8%` | morning-briefing highlight |

The `adjacent-index-movers` skill has the canonical formulas.

## Output safety

Two hooks defend against secrets leaking into the trajectory log:

- The **pre-tool-use** `secret-redactor` hook BLOCKS commands that would
  print secrets (`echo`, `cat`, `printenv`, `env`, `curl -H "Authorization:
  Bearer $..."`, etc.) and Write/Edit/ApplyPatch content containing raw
  secret tokens. It denies the call before it runs.
- The **post-tool-use** `secret-scrubber` hook scans tool output
  (`stdout`, `stderr`, and other response string fields) for raw secret
  patterns (`sk_live_*`, `dwk_*`, `Bearer` tokens, PEM private keys) and
  reports what was redacted via `additionalContext`. It is defense-in-depth:
  any secret that slips past the pre-tool-use block is flagged after the
  call returns.

Neither hook modifies command behavior. The pre-tool-use hook denies the
call; the post-tool-use hook reports what was redacted. The blocked env var
names cover `ADJACENT_API_KEY`, `KALSHI_API_KEY`, `KALSHI_PASSPHRASE`,
`KALSHI_RSA_KEY_PATH`, `DATAWRAPPER_API_KEY`, and `MCP_DUNE_API_KEY`. The
post-tool-use scrubber only catches raw secret values, not env-var-expanded
output; the pre-tool-use blocker is the primary defense against env-var
expansion.

## Chart branding (every chart is an Adjacent chart)

All charts this plugin produces - Datawrapper embeds, the Seaborn
fallback, Plotly exports, any matplotlib output - must look like
Adjacent, not like a stock library default. The canonical spec is the
`adjacent-chart-style` skill, derived from the Adjacent Design System
tokens (`design-system/src/tokens.css`) and the Storybook chart
components (`Chart`, `ChartRenderer`, `TradingViewChart`,
`FullscreenChart`).

The reusable Python helper is
`scripts/adjacent_chart_style.py`. It carries the palette, the
matplotlib/seaborn theme, the Plotly template, and the source-line
stamper. Prefer it over re-deriving values by hand.

Source of truth and precedence (charting):

1. The executable behavior and public exports in
   `scripts/adjacent_chart_style.py` - the canonical helper.
2. This `AGENTS.md` section (writing rules + safety).
3. The host chart-style skill copies and
   `docs/charting-plugin-update.md`, which describe the helper.
4. Individual producer scripts.

Do not inline the helper source, palette values, or API into Markdown,
and do not fork the helper API in a host skill. Reference the helper by
its repository-relative path (`scripts/adjacent_chart_style.py`); an
installed runtime path may be mentioned as an example but must not be
the only path. When the helper changes, update this section, the three
host skill copies, and `tests/test_chart_style_contract.py` together.
Resolved rules: keep the six-color `SERIES` cycle (deep green, salmon,
sky, mustard, sage, pink), use a UTC timestamp in rendered
`Source: Adjacent` credits, do not require an x-axis title when the deck or
context already communicates the unit, and label bars outside by
default with explicit exceptions for large stacked segments.

Canonical chart artifact: the matplotlib PNG produced via
`scripts/adjacent_chart_style.py` is the canonical chart artifact for
this plugin. It carries the full editorial layout - headline, deck,
last-value pill, Heikin-Ashi candles, source credit - and is what
tracking reports, briefs, and movers scans embed. Datawrapper is for
interactive embeds only; it shares the brand tokens (palette, series
cycle, font stacks) but does not replicate the editorial layout. Fonts
are now bundled under `assets/fonts/` (OFL-licensed Inter and IBM Plex
Mono static TTFs) and registered by the helper's
`apply_adjacent_theme()` before rcParams are set, so chart output is
deterministic across machines and does not fall through to a host's
system fonts. The helper resolves the font directory relative to its
own path (or `ADJACENT_PLUGIN_ROOT` when set) and skips silently when
the assets are absent, so environments without the bundle still render
through the font stacks.

On-brand summary (see the skill for the full table):

- Canvas `#ece9e2` (figure and plot area - one surface); paper
  `#ffffff` is a token for non-plot panels only.
- Ink `#0a0f0d`; deep `#0e2a1f`.
- Lone series: deep forest green `#0e2a1f`. Directional up `#0e2a1f`; down
  `#9b3a2e`. The six-series cycle is deep green, salmon, sky, mustard,
  sage, and pink.
- Series cycle: deep `#0e2a1f`, salmon `#e66b55`, sky `#6fb7e0`,
  mustard `#d89a3f`, sage `#a8c49a`, pink `#f0a8c8`.
- Hairline `#d6d2c8`; grid `#ecebea` (dotted, behind data).
- Fonts mirror the design-system tokens: `--font-main` is Inter and
  `--font-mono` uses IBM Plex Mono for ticks and data values. Never name
  a font directly; use the stacks.
- Square corners (`--radius: 0`); only the x baseline spine.
- Horizontal gridlines only. Color is for distinguishing two or more
  series, never a lone line by direction.
- Source credit bottom-left: `Source: Adjacent YYYY-MM-DD HH:MM UTC`. No wordmark, no
  divider rule, no basis clause.
- Headline states the finding; the deck is one factual line (venue, contract, unit).
- Axis ticks carry the unit on the top tick only; stated values use
  `0.00%`. Never `pp`. No em-dash, no emoji.
- Candles: Heikin-Ashi only (never raw candlesticks).

A new chart uses one of three layouts in `scripts/adjacent_chart_style.py`. Path is `figure`. `path_and_rank` puts the path beside a ranking. `stack_figure` puts a level over a flow. The annotation budget is one event, at most four words, with no arrow. Delta tags are numbers (`+17.7%` or `-30pt`). Do not put a cause essay inside the plot.

Enforcement:

- The `chart-style` pre-tool-use hook blocks Write/Edit of chart code
  that hardcodes a hex outside the Adjacent palette or uses a generic
  library colormap (`viridis`, `tab10`, `muted`, ...) without importing
  `adjacent_chart_style`. It nudges (additionalContext) on chart code
  that has no Adjacent signal yet.
- The `conventions` hook still enforces no-em-dash / no-`pp` / no-emoji
  on chart titles and metadata payloads.

## Agent packages

Keep shared behavior, scripts, and data platform-neutral. Place host
metadata and integration details only in that host's package directory.

All hosts use the same defaults: dev MCP unless `ADJACENT_API_KEY` is
set, mid-quote math, Adjacent-branded charts, live slug discovery, and
fail-closed trading.

## What this plugin intentionally does NOT include

- Manifold market-making tooling - a separate adj.news/labs experiment.
- Hyperliquid outcome deployer - a separate lab.
