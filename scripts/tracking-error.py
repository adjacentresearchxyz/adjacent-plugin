#!/usr/bin/env python3
"""tracking-error.py - report replication level minus published level.

Ingest copies a raw index price document. It does not need a portfolio
file. Diff is a separate run. It reads a replication series the caller
already wrote. It does not read position notionals and it does not send
an order.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from _paths import data_dir


MAX_POINTS = 5000
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
FOURTH = Decimal("0.0001")
CASH_SOURCES = frozenset(
    {
        "current_value",
        "notional",
        "nav",
        "total_account_value",
        "pnl_pct_mid",
        "cash",
        "cost_basis",
        "broker_mark",
        "last_price",
    }
)
_RAW = "published payload is not a raw index series"
_KIND = "replication series is not the same kind of number as the published index level"


@dataclass(frozen=True)
class Failure:
    code: int
    message: str


@dataclass(frozen=True)
class LevelPoint:
    ts: str
    value: Decimal


def tracking_error_pct(replication: Decimal, published: Decimal) -> str:
    quantized = (replication - published).quantize(FOURTH, rounding=ROUND_HALF_UP)
    return format(quantized, "f")


def _four(value: Decimal) -> str:
    return format(value.quantize(FOURTH, rounding=ROUND_HALF_UP), "f")


def kind_mismatch(replication: Decimal, published: Decimal) -> bool:
    # Absolute ratio only. 8 against a published 7.47 stays under 5.
    if published == 0:
        return abs(replication) > 1
    return abs(replication / published) > 5


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, float):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return None
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
    else:
        return None
    if not number.is_finite():
        return None
    return number


def _json_number(value: Decimal) -> int | float:
    if value == value.to_integral_value():
        return int(value)
    return json.loads(format(value, "f"))


def parse_price_document(payload: Any, slug: str) -> tuple[LevelPoint, ...] | Failure:
    if not isinstance(payload, dict):
        return Failure(1, _RAW)
    if "points" not in payload or "latest" in payload or "sample" in payload:
        return Failure(1, _RAW)
    if payload.get("id") != slug:
        return Failure(1, "published payload id is not the index slug")
    if "type" in payload and payload["type"] not in ("index", "indices"):
        return Failure(1, "published payload type is not index or indices")
    rows = payload["points"]
    if not isinstance(rows, list):
        return Failure(1, _RAW)
    if len(rows) > MAX_POINTS:
        return Failure(1, "published series has more than 5000 points")
    points: list[LevelPoint] = []
    for row in rows:
        if not isinstance(row, dict):
            return Failure(1, _RAW)
        ts = row.get("timestamp")
        value = _decimal(row.get("price"))
        if not isinstance(ts, str) or ts == "" or value is None:
            return Failure(1, _RAW)
        points.append(LevelPoint(ts, value))
    return tuple(points)


def parse_level_series(payload: Any, *, replication: bool) -> tuple[LevelPoint, ...] | Failure:
    if not isinstance(payload, dict):
        return Failure(1, "series file is not a level document")
    if payload.get("unit") != "index_level":
        return Failure(2, "series unit is not index_level")
    if replication:
        source = payload.get("source")
        if not isinstance(source, str) or not source.strip():
            return Failure(2, "replication series has no source")
        if source.strip().lower() in CASH_SOURCES:
            return Failure(2, "replication source is a cash mark")
    rows = payload.get("series")
    if not isinstance(rows, list):
        return Failure(1, "series file is not a level document")
    if len(rows) > MAX_POINTS:
        return Failure(1, "series has more than 5000 points")
    points: list[LevelPoint] = []
    for row in rows:
        if not isinstance(row, dict):
            return Failure(1, "series file is not a level document")
        ts = row.get("ts")
        value = _decimal(row.get("value"))
        if not isinstance(ts, str) or value is None:
            return Failure(1, "series file is not a level document")
        points.append(LevelPoint(ts, value))
    return tuple(points)


def aligned_pairs(
    published: tuple[LevelPoint, ...],
    replication: tuple[LevelPoint, ...],
) -> list[tuple[LevelPoint, LevelPoint]]:
    by_ts = {point.ts: point for point in replication}
    return [(point, by_ts[point.ts]) for point in published if point.ts in by_ts]


def _published_document(slug: str, points: tuple[LevelPoint, ...]) -> dict[str, Any]:
    return {
        "format_version": 1,
        "index": slug,
        "unit": "index_level",
        "source": "adjacent_price",
        "series": [{"ts": point.ts, "value": _json_number(point.value)} for point in points],
    }


def _error_document(slug: str, pairs: list[tuple[LevelPoint, LevelPoint]]) -> dict[str, Any]:
    return {
        "index": slug,
        "unit": "index_level",
        "points": [
            {
                "ts": published.ts,
                "published": _four(published.value),
                "replication": _four(replication.value),
                "tracking_error_pct": tracking_error_pct(replication.value, published.value),
            }
            for published, replication in pairs
        ],
    }


def _percent_line(text: str) -> str:
    if text.startswith("-"):
        return f"tracking error {text}%"
    return f"tracking error +{text}%"


def _positions() -> Path:
    return data_dir() / "positions"


def published_path(slug: str) -> Path:
    return _positions() / f"{slug}.index.level.series.json"


def replication_path(slug: str) -> Path:
    return _positions() / f"{slug}.portfolio.level.series.json"


def error_path(slug: str) -> Path:
    return data_dir() / "tracking" / f"{slug}.error.json"


def _under(parent: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _read_json(path: Path, label: str) -> Any | Failure:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return Failure(1, f"failed to read {label}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return Failure(1, f"{label} is not valid JSON")


def _emit(result: Failure) -> int:
    print(result.message, file=sys.stderr)
    return result.code


def ingest(slug: str, payload_path: str) -> int:
    out = published_path(slug)
    if not _under(_positions(), out):
        return _emit(Failure(1, "bad index slug"))
    loaded = _read_json(Path(payload_path).expanduser(), "published payload")
    if isinstance(loaded, Failure):
        return _emit(loaded)
    parsed = parse_price_document(loaded, slug)
    if isinstance(parsed, Failure):
        return _emit(parsed)
    _atomic_write(out, json.dumps(_published_document(slug, parsed), indent=2) + "\n")
    return 0


def diff(slug: str) -> int:
    portfolio = replication_path(slug)
    published = published_path(slug)
    out = error_path(slug)
    if not _under(_positions(), portfolio) or not _under(data_dir() / "tracking", out):
        return _emit(Failure(1, "bad index slug"))
    if not portfolio.is_file():
        return _emit(
            Failure(2, "portfolio index-level series missing; not computing tracking error")
        )
    if not published.is_file():
        return _emit(
            Failure(2, "published index-level series missing; not computing tracking error")
        )
    published_doc = _read_json(published, "published series")
    if isinstance(published_doc, Failure):
        return _emit(published_doc)
    portfolio_doc = _read_json(portfolio, "replication series")
    if isinstance(portfolio_doc, Failure):
        return _emit(portfolio_doc)
    published_points = parse_level_series(published_doc, replication=False)
    if isinstance(published_points, Failure):
        return _emit(published_points)
    replication_points = parse_level_series(portfolio_doc, replication=True)
    if isinstance(replication_points, Failure):
        return _emit(replication_points)
    pairs = aligned_pairs(published_points, replication_points)
    if not pairs:
        return _emit(Failure(2, "no aligned index-level points"))
    for left, right in pairs:
        if kind_mismatch(right.value, left.value):
            return _emit(Failure(2, _KIND))
    _atomic_write(out, json.dumps(_error_document(slug, pairs), indent=2) + "\n")
    latest = max(pairs, key=lambda pair: pair[0].ts)
    print(_percent_line(tracking_error_pct(latest[1].value, latest[0].value)))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument(
        "--ingest-published",
        help="raw index price document to copy. Do not combine with --diff.",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="subtract the level series. This is the default when ingest is omitted.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if SLUG_RE.fullmatch(args.index) is None:
        print("bad index slug", file=sys.stderr)
        return 1
    if args.ingest_published is not None and args.diff:
        print("ingest and diff are separate invocations", file=sys.stderr)
        return 1
    if args.ingest_published is not None:
        return ingest(args.index, args.ingest_published)
    return diff(args.index)


if __name__ == "__main__":
    sys.exit(main())
