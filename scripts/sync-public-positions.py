#!/usr/bin/env python3
"""sync-public-positions.py - write one position file from a Public snapshot.

The agent passes a get_portfolio payload, an index detail, and optional
rates. Event contracts on the index book are kept. Equities, options,
and crypto are counted and dropped. The script does not open a socket,
send an order, or read a broker secret.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from _paths import data_dir
from index_book import index_book


ET = ZoneInfo("America/New_York")
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 10000
MAX_LEGS = 5000
CENT = Decimal("0.01")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SCHEMA_REF = (
    "fields_per_position and producers are documented in AGENTS.md "
    "section 'Position file schema'."
)
_INCOMPLETE = "book incomplete; sync stopped"
_EMPTY = "book empty; sync stopped"
_PARTIAL = "sleeve book is partial; sync stopped"
_PLACEHOLDER = "book is placeholder; sync stopped"
_LEG_CAP = "book has more than 5000 legs; sync stopped"
_LEG_FIELDS = ("sleeve", "role", "rate_id", "weight")


@dataclass(frozen=True)
class EventRow:
    market_id: str
    side: str
    contract_symbol: str
    quantity: Decimal
    unit_cost: Decimal | None
    last_price: int | float | None
    quote_ts: str | None
    opened_at: str | None


def public_symbol(symbol: str) -> tuple[str, str] | None:
    text = symbol.strip().upper()
    if not text.startswith("KALSHI."):
        return None
    if text.endswith(".Y"):
        side = "yes"
    elif text.endswith(".N"):
        side = "no"
    else:
        return None
    ticker = text[len("KALSHI."):-2]
    if not ticker:
        return None
    return f"kalshi:{ticker}", side


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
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


def _unit_cost(raw: Any) -> Decimal | None:
    if not isinstance(raw, dict):
        return None
    number = _decimal(raw.get("unitCost"))
    if number is None or number <= 0 or number > 1:
        return None
    return number


def _last_price(raw: Any) -> tuple[int | float | None, str | None]:
    if not isinstance(raw, dict):
        return None, None
    number = _decimal(raw.get("lastPrice"))
    stored = None if number is None else _json_number(number)
    timestamp = raw.get("timestamp")
    quote_ts = timestamp if isinstance(timestamp, str) and timestamp else None
    return stored, quote_ts


def parse_event_rows(positions: list[Any]) -> tuple[list[EventRow], int, int]:
    rows: list[EventRow] = []
    non_event = 0
    unparsed = 0
    for raw in positions:
        if not isinstance(raw, dict):
            non_event += 1
            continue
        instrument = raw.get("instrument")
        if not isinstance(instrument, dict):
            non_event += 1
            continue
        kind = instrument.get("type")
        if not isinstance(kind, str) or kind.strip().upper() != "EVENTCONTRACT":
            non_event += 1
            continue
        symbol = instrument.get("symbol")
        if not isinstance(symbol, str):
            unparsed += 1
            continue
        parsed = public_symbol(symbol)
        if parsed is None:
            unparsed += 1
            continue
        quantity = _decimal(raw.get("quantity"))
        if quantity is None:
            unparsed += 1
            continue
        market_id, side = parsed
        price, quote_ts = _last_price(raw.get("lastPrice"))
        opened = raw.get("openedAt")
        rows.append(
            EventRow(
                market_id=market_id,
                side=side,
                contract_symbol=symbol.strip().upper(),
                quantity=quantity,
                unit_cost=_unit_cost(raw.get("costBasis")),
                last_price=price,
                quote_ts=quote_ts,
                opened_at=opened if isinstance(opened, str) and opened else None,
            )
        )
    return rows, non_event, unparsed


def _rate_has_market(rate: Any) -> bool:
    if not isinstance(rate, dict):
        return False
    sources = rate.get("sources")
    if not isinstance(sources, list):
        return False
    return any(isinstance(source, dict) and source.get("market_id") for source in sources)


def _sleeves_complete(detail: dict[str, Any], rates: dict[str, Any]) -> bool:
    sleeves = detail.get("implied_sleeves")
    if not isinstance(sleeves, list):
        return False
    saw = False
    for sleeve in sleeves:
        if not isinstance(sleeve, dict):
            continue
        saw = True
        for key in ("lower_rate_id", "upper_rate_id"):
            rate_id = sleeve.get(key)
            if not isinstance(rate_id, str) or rate_id == "":
                return False
            if rate_id not in rates or not _rate_has_market(rates.get(rate_id)):
                return False
    return saw


def _placeholder(market_id: str) -> bool:
    text = market_id.casefold()
    return "example" in text or "placeholder" in text


def gate_book(
    detail: dict[str, Any], rates: dict[str, Any], book: dict[str, Any]
) -> tuple[int, str] | None:
    kind = book.get("book")
    if kind == "incomplete":
        return 2, _INCOMPLETE
    if kind == "empty":
        return 2, _EMPTY
    if kind not in ("constituents", "sleeves"):
        return 1, "book status is unknown"
    if kind == "sleeves" and not _sleeves_complete(detail, rates):
        return 2, _PARTIAL
    legs = book.get("legs")
    if not isinstance(legs, list):
        return 1, "book status is unknown"
    if len(legs) > MAX_LEGS:
        return 2, _LEG_CAP
    for leg in legs:
        market_id = leg.get("market_id") if isinstance(leg, dict) else None
        if isinstance(market_id, str) and _placeholder(market_id):
            return 2, _PLACEHOLDER
    return None


def _cost_basis(group: list[EventRow]) -> int | float | None:
    weight = Decimal(0)
    total = Decimal(0)
    for row in group:
        if row.unit_cost is None:
            continue
        weight += row.quantity
        total += row.quantity * row.unit_cost
    if weight == 0:
        return None
    average = total / weight
    if average <= 0 or average > 1:
        return None
    return _json_number(average)


def _mid_for(market_id: str, mids: dict[str, Any]) -> tuple[int | float | None, bool]:
    if market_id not in mids:
        return None, False
    number = _decimal(mids[market_id])
    if number is None or number <= 0 or number > 1:
        return None, True
    return _json_number(number), False


def map_positions(
    rows: list[EventRow],
    legs: list[Any],
    mids: dict[str, Any],
    slug: str,
) -> tuple[list[dict[str, Any]], int, int]:
    by_market: dict[str, list[dict[str, Any]]] = {}
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        market_id = leg.get("market_id")
        if isinstance(market_id, str) and market_id:
            by_market.setdefault(market_id, []).append(leg)

    groups: dict[str, list[EventRow]] = {}
    order: list[str] = []
    for row in rows:
        if row.contract_symbol not in groups:
            order.append(row.contract_symbol)
            groups[row.contract_symbol] = []
        groups[row.contract_symbol].append(row)

    positions: list[dict[str, Any]] = []
    off_book = 0
    mids_rejected = 0
    for symbol in order:
        group = groups[symbol]
        matched = by_market.get(group[0].market_id)
        if not matched:
            off_book += len(group)
            continue
        # Quantize after the sum so 0.004 + 0.004 becomes 0.01.
        size = sum((row.quantity for row in group), Decimal(0)).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        if size == 0:
            continue
        item: dict[str, Any] = {
            "market_id": group[0].market_id,
            "contract_symbol": symbol,
            "size": _json_number(size),
            "side": group[0].side,
            "side_match": any(leg.get("side") == group[0].side for leg in matched),
        }
        cost = _cost_basis(group)
        if cost is not None:
            item["cost_basis"] = cost
        for row in group:
            if "last_price" not in item and row.last_price is not None:
                item["last_price"] = row.last_price
            if "quote_ts" not in item and row.quote_ts is not None:
                item["quote_ts"] = row.quote_ts
            if "opened_at" not in item and row.opened_at is not None:
                item["opened_at"] = row.opened_at
        mid, rejected = _mid_for(group[0].market_id, mids)
        if rejected:
            mids_rejected += 1
        elif mid is not None:
            item["mid"] = mid
        item["index"] = slug
        item["exchange"] = "kalshi"
        item["fcm"] = "public"
        if len(matched) == 1:
            for key in _LEG_FIELDS:
                item[key] = matched[0].get(key)
        positions.append(item)
    return positions, off_book, mids_rejected


def _read_json(path: str, label: str) -> Any:
    try:
        raw = Path(path).expanduser().read_bytes()
    except OSError:
        raise ValueError(f"failed to read {label}") from None
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{label} is larger than 8 MiB")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError(f"{label} is not valid JSON") from None


def _load_portfolio(raw: bytes) -> Any:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("portfolio payload is not valid JSON") from None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            raise ValueError("portfolio payload is not valid JSON") from None
    return value


def _preserved_fill(path: Path) -> str | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(doc, dict) and isinstance(doc.get("last_fill_ts"), str):
        return doc["last_fill_ts"]
    return None


def _document(
    slug: str,
    book: str,
    positions: list[dict[str, Any]],
    last_fill_ts: str | None,
    as_of: str,
) -> dict[str, Any]:
    return {
        "format_version": 1,
        "_schema_ref": SCHEMA_REF,
        "index": slug,
        "exchange": "kalshi",
        "fcm": "public",
        "book": book,
        "positions": positions,
        "last_fill_ts": last_fill_ts,
        "as_of": as_of,
    }


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(
        dir=path.parent, prefix="." + path.name + ".", suffix=".tmp"
    )
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _unlink_payload(path: Path) -> bool:
    try:
        path.unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _summary(
    slug: str,
    book: str,
    path: Path,
    kept: int,
    non_event: int,
    off_book: int,
    unparsed: int,
    mids_rejected: int,
) -> dict[str, Any]:
    return {
        "index": slug,
        "book": book,
        "wrote": True,
        "path": str(path),
        "kept": kept,
        "ignored_non_event": non_event,
        "ignored_off_book": off_book,
        "ignored_unparsed": unparsed,
        "mids_rejected": mids_rejected,
        "orders_sent": 0,
    }


def _after_open(args: argparse.Namespace, raw: bytes, out: Path) -> tuple[int, str, str]:
    if len(raw) > MAX_BYTES:
        return 1, "portfolio payload is larger than 8 MiB", ""
    try:
        payload = _load_portfolio(raw)
    except ValueError as exc:
        return 1, str(exc), ""
    if not isinstance(payload, dict) or not isinstance(payload.get("positions"), list):
        return 1, "portfolio payload has no positions list", ""
    positions_in = payload["positions"]
    if len(positions_in) > MAX_ROWS:
        return 1, "portfolio has more than 10000 positions", ""
    try:
        detail = _read_json(args.detail, "index detail")
    except ValueError as exc:
        return 1, str(exc), ""
    if not isinstance(detail, dict):
        return 1, "index detail is not an object", ""
    if args.rates is None:
        rates: Any = {}
    else:
        try:
            rates = _read_json(args.rates, "rates")
        except ValueError as exc:
            return 1, str(exc), ""
        if not isinstance(rates, dict):
            return 1, "rates is not an object", ""
    if args.mids is None:
        mids: Any = {}
    else:
        try:
            mids = _read_json(args.mids, "mids")
        except ValueError as exc:
            return 1, str(exc), ""
        if not isinstance(mids, dict):
            return 1, "mids is not an object", ""

    rows, non_event, unparsed = parse_event_rows(positions_in)
    book = index_book(detail, rates)
    stop = gate_book(detail, rates, book)
    if stop is not None:
        return stop[0], stop[1], ""
    mapped, off_book, mids_rejected = map_positions(rows, book.get("legs") or [], mids, args.index)
    as_of = datetime.now(ET).isoformat(timespec="seconds")
    document = _document(args.index, book["book"], mapped, _preserved_fill(out), as_of)
    text = json.dumps(document, indent=2) + "\n"
    _atomic_write(out, text)
    summary = _summary(
        args.index,
        book["book"],
        out,
        len(mapped),
        non_event,
        off_book,
        unparsed,
        mids_rejected,
    )
    stdout = json.dumps(summary, indent=2) + "\n"
    if args.json:
        stdout += text
    return 0, "", stdout


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument("--portfolio", required=True)
    parser.add_argument("--detail", required=True)
    parser.add_argument("--rates")
    parser.add_argument("--mids")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if SLUG_RE.fullmatch(args.index) is None:
        print("bad index slug", file=sys.stderr)
        return 1
    positions = data_dir() / "positions"
    expected = positions / f"{args.index}.public-portfolio.json"
    given = Path(args.portfolio).expanduser()
    if not given.is_absolute():
        given = Path.cwd() / given
    # A symlink at the payload name resolves to another file. Refuse it
    # before open, and unlink only the positions path.
    if given.is_symlink() or expected.is_symlink() or given.resolve() != expected.resolve():
        print("portfolio payload path is not the positions payload file", file=sys.stderr)
        return 1
    # Do not resolve this path. os.replace replaces a symlink at this
    # name and leaves the target file alone.
    out = positions / f"{args.index}.json"
    try:
        out.parent.resolve().relative_to(positions.resolve())
    except ValueError:
        print("bad index slug", file=sys.stderr)
        return 1

    opened = False
    code = 1
    err = "sync failed"
    stdout = ""
    unlink_failed = False
    try:
        try:
            raw = expected.read_bytes()
        except OSError:
            code, err, stdout = 1, "failed to read portfolio payload", ""
        else:
            # A successful read is the open. Every return after it deletes this file.
            opened = True
            try:
                code, err, stdout = _after_open(args, raw, out)
            except Exception:
                code, err, stdout = 1, "sync failed", ""
    finally:
        if opened:
            unlink_failed = not _unlink_payload(expected)
    if unlink_failed:
        print("failed to delete portfolio payload", file=sys.stderr)
        return 1
    if err:
        print(err, file=sys.stderr)
    if stdout:
        sys.stdout.write(stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
