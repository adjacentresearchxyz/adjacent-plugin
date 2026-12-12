#!/usr/bin/env python3
"""Print an unsized index plan from a local detail file.

The plan lists book legs and leaves buys and sells empty. It does not
size contracts, read the trading catalog, or send an order.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from index_book import index_book


def build_plan(
    detail: dict[str, Any],
    rates: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any]:
    book = index_book(detail, rates or {})
    kind = book["book"]
    legs = book["legs"]
    if kind in ("sleeves", "constituents") and legs:
        status = "unsized"
        reason = "sizing rule unset"
        out_legs = legs
    elif kind == "incomplete":
        status = "refused"
        reason = "truncated book"
        out_legs = []
    elif kind == "empty":
        status = "refused"
        reason = "book empty"
        out_legs = []
    else:
        status = "refused"
        reason = (
            "book has no legs"
            if kind in ("sleeves", "constituents")
            else "book status is unknown"
        )
        out_legs = []
    return {
        "index": book["index"],
        "ts": _stamp(now),
        "status": status,
        "reason": reason,
        "book": kind,
        "legs": out_legs,
        "sells": [],
        "buys": [],
    }


def _stamp(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    utc = now.astimezone(timezone.utc).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _load(path: Path, label: str) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"missing {label}", file=sys.stderr)
        return None
    except OSError:
        print(f"cannot read {label}", file=sys.stderr)
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        print(f"bad {label} json", file=sys.stderr)
        return None
    if not isinstance(value, dict):
        print(f"bad {label} json", file=sys.stderr)
        return None
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument("--detail", required=True, type=Path)
    parser.add_argument("--rates", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    detail = _load(args.detail, "detail")
    if detail is None:
        return 1
    rates: dict[str, Any] | None = None
    if args.rates is not None:
        rates = _load(args.rates, "rates")
        if rates is None:
            return 1
    plan = build_plan(detail, rates, datetime.now(timezone.utc))
    if plan["index"] != args.index:
        print("detail slug does not match --index", file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2))
    if plan["status"] == "unsized":
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
