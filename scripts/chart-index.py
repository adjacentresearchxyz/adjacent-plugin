#!/usr/bin/env python3
"""chart-index.py - build a per-index 24h %-return chart CSV.

When data/positions/<slug>.index.level.series.json exists, rebase that
series to 100 at its first point. Rebase
data/positions/<slug>.portfolio.level.series.json to 100 at its own
first point when that file exists. Leave the portfolio column blank
when it does not. This path does not read last_fill_ts.

Otherwise rebase data/positions/<slug>.index.series.json and
data/positions/<slug>.portfolio.series.json to 100 at the timestamp in
data/positions/<slug>.last_fill_ts.

Output is CSV on stdout: ts,index,portfolio. Pipe into
scripts/datawrapper-publish.py <chart-id> to publish. The script does
not subtract the series and does not write the replication file.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from _paths import data_dir


def positions_dir():
    """Resolved per call so ADJACENT_DATA_DIR applies after import."""
    return data_dir() / "positions"


def load_series(name: str) -> list[tuple[str, float]]:
    cache = positions_dir() / f"{name}.series.json"
    if not cache.exists():
        return []
    doc = json.loads(cache.read_text(encoding="utf-8"))
    return [(row["ts"], row["value"]) for row in doc.get("series", [])]


def fmt_value(value: float | None) -> str:
    """Format a series value, leaving the cell blank when a series has no
    point at this timestamp. The two series are rebased independently and
    rarely share an identical timestamp set, so gaps are the norm."""
    return "" if value is None else f"{value:.4f}"


def rebase(series: list[tuple[str, float]], anchor: str) -> list[tuple[str, float]]:
    base = None
    out: list[tuple[str, float]] = []
    for ts, v in series:
        if ts == anchor:
            base = v
            out.append((ts, 100.0))
        elif base is not None:
            out.append((ts, 100.0 * v / base))
    return out


def load_level_series(path: Path) -> list[tuple[str, float]]:
    """Parse one level document. A bad file exits 1 with no last-fill fallback."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise SystemExit(f"error: {path} is not a JSON object")
    if not isinstance(doc, dict):
        raise SystemExit(f"error: {path} is not a JSON object")
    if doc.get("unit") != "index_level":
        raise SystemExit(f"error: {path} unit is not index_level")
    rows = doc.get("series")
    if not isinstance(rows, list) or not rows:
        raise SystemExit(f"error: {path} series is missing or empty")
    series: list[tuple[str, float]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise SystemExit(f"error: {path} series point is not an object")
        ts = row.get("ts")
        value = row.get("value")
        if (
            not isinstance(ts, str)
            or ts == ""
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise SystemExit(f"error: {path} series point needs a ts and a number")
        series.append((ts, float(value)))
    return series


def rebase_at_first(path: Path, series: list[tuple[str, float]]) -> list[tuple[str, float]]:
    base = series[0][1]
    if base == 0:
        raise SystemExit(f"error: {path} first value is 0")
    return [(ts, 100.0 * value / base) for ts, value in series]


def write_csv(
    index: list[tuple[str, float]],
    portfolio: list[tuple[str, float]],
    output: str | None,
) -> None:
    merged: dict[str, dict[str, float]] = {}
    for ts, value in index:
        merged[ts] = {"index": value}
    for ts, value in portfolio:
        merged.setdefault(ts, {})["portfolio"] = value
    target = open(output, "w", encoding="utf-8", newline="") if output else sys.stdout
    try:
        writer = csv.DictWriter(target, fieldnames=["ts", "index", "portfolio"])
        writer.writeheader()
        for ts in sorted(merged):
            row = merged[ts]
            writer.writerow(
                {
                    "ts": ts,
                    "index": fmt_value(row.get("index")),
                    "portfolio": fmt_value(row.get("portfolio")),
                }
            )
    finally:
        if output:
            target.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True)
    ap.add_argument("--output", help="write CSV to this path instead of stdout")
    args = ap.parse_args()
    level_path = positions_dir() / f"{args.index}.index.level.series.json"
    if level_path.exists():
        index = rebase_at_first(level_path, load_level_series(level_path))
        portfolio_path = positions_dir() / f"{args.index}.portfolio.level.series.json"
        if portfolio_path.exists():
            portfolio = rebase_at_first(portfolio_path, load_level_series(portfolio_path))
        else:
            portfolio = []
    else:
        fill_ts_path = positions_dir() / f"{args.index}.last_fill_ts"
        if not fill_ts_path.exists():
            raise SystemExit(
                f"error: missing {fill_ts_path}; run scripts/rebalance-index.py "
                "first so the anchor timestamp is populated"
            )
        anchor = fill_ts_path.read_text(encoding="utf-8").strip()
        index = rebase(load_series(f"{args.index}.index"), anchor)
        portfolio = rebase(load_series(f"{args.index}.portfolio"), anchor)
    write_csv(index, portfolio, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
