"""Sync Public event contracts into a position file. No network, no orders."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from tests._hookutil import ROOT
from tests.test_index_book import _msry


_SCRIPT = ROOT / "scripts" / "sync-public-positions.py"
_SENTINEL = b'{"keep":"untouched","positions":[{"market_id":"kalshi:OLD","size":9}]}\n'


def _event(symbol: str, quantity: object, **extra: object) -> dict:
    row = {
        "instrument": {"symbol": symbol, "type": "EVENTCONTRACT"},
        "quantity": quantity,
    }
    row.update(extra)
    return row


def _constituent(*market_ids: str) -> dict:
    return {
        "index_id": "msry",
        "constituents": {
            "data": [{"market_id": market_id, "side": "yes", "weight": 1} for market_id in market_ids]
        },
    }


def _run(
    tmp_path: Path,
    slug: str,
    portfolio: Path,
    detail: dict,
    rates: dict | None = None,
    mids: dict | None = None,
) -> subprocess.CompletedProcess[str]:
    detail_path = tmp_path / "detail.json"
    detail_path.write_text(json.dumps(detail), encoding="utf-8")
    cmd = [
        sys.executable,
        str(_SCRIPT),
        "--index",
        slug,
        "--portfolio",
        str(portfolio),
        "--detail",
        str(detail_path),
    ]
    if rates is not None:
        rates_path = tmp_path / "rates.json"
        rates_path.write_text(json.dumps(rates), encoding="utf-8")
        cmd.extend(["--rates", str(rates_path)])
    if mids is not None:
        mids_path = tmp_path / "mids.json"
        mids_path.write_text(json.dumps(mids), encoding="utf-8")
        cmd.extend(["--mids", str(mids_path)])
    env = os.environ.copy()
    env["ADJACENT_DATA_DIR"] = str(tmp_path)
    return subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)


def _allowed(tmp_path: Path, slug: str) -> Path:
    path = tmp_path / "positions" / f"{slug}.public-portfolio.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _write_portfolio(path: Path, positions: list[dict], **extra: object) -> None:
    body = {"positions": positions, **extra}
    path.write_text(json.dumps(body), encoding="utf-8")


def _plant(tmp_path: Path, slug: str, body: bytes = _SENTINEL) -> Path:
    path = tmp_path / "positions" / f"{slug}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def _position(tmp_path: Path, slug: str) -> dict:
    return json.loads((tmp_path / "positions" / f"{slug}.json").read_text(encoding="utf-8"))


def _summary(proc: subprocess.CompletedProcess[str]) -> dict:
    return json.loads(proc.stdout)


def test_dotted_ticker_maps_yes_onto_the_book(tmp_path: Path) -> None:
    detail, rates = _msry()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            _event(
                "KALSHI.KXU3-26DEC-T3.9.Y",
                "3.00",
                costBasis={"unitCost": "0.82", "gainPercentage": "4"},
                lastPrice={"lastPrice": "0.55", "timestamp": "2026-12-12T15:00:00Z"},
                openedAt="2026-11-01T00:00:00Z",
            ),
            _event("KALSHI.NOT-A-BOOK.Y", "1"),
        ],
        accountId="acct-do-not-print",
        buyingPower="999999.01",
    )
    proc = _run(tmp_path, "msry", portfolio, detail, rates)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert not portfolio.exists()
    summary = _summary(proc)
    assert summary["orders_sent"] == 0
    assert summary["book"] == "sleeves"
    assert summary["kept"] == 1
    assert summary["ignored_off_book"] == 1
    assert summary["wrote"] is True
    assert "acct-do-not-print" not in proc.stdout
    assert "999999.01" not in proc.stdout
    assert "KXU3" not in proc.stdout
    doc = _position(tmp_path, "msry")
    text = json.dumps(doc)
    assert "acct-do-not-print" not in text
    assert "999999.01" not in text
    assert "gainPercentage" not in text
    assert doc["exchange"] == "kalshi"
    assert doc["fcm"] == "public"
    assert doc["book"] == "sleeves"
    assert doc["index"] == "msry"
    assert len(doc["positions"]) == 1
    row = doc["positions"][0]
    assert row["market_id"] == "kalshi:KXU3-26DEC-T3.9"
    assert row["contract_symbol"] == "KALSHI.KXU3-26DEC-T3.9.Y"
    assert row["side"] == "yes"
    assert row["side_match"] is True
    assert row["size"] == 3
    assert isinstance(row["size"], int)
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:-04:00|-05:00)",
        doc["as_of"],
    )
    assert row["sleeve"] == "u3"
    assert row["role"] == "lower"
    assert row["rate_id"] == "u3-2026-12-4"
    assert row["cost_basis"] == 0.82
    assert row["last_price"] == 0.55
    assert row["quote_ts"] == "2026-12-12T15:00:00Z"
    assert "notional" not in row
    assert "mid" not in row
    assert "NOT-A-BOOK" not in text


def test_equity_row_is_ignored(tmp_path: Path) -> None:
    detail, rates = _msry()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            {
                "instrument": {"symbol": "KALSHI.KXU3-26DEC-T3.9.Y", "type": "EQUITY"},
                "quantity": "5",
            },
            {
                "instrument": {"symbol": "KALSHI.KXU3-26DEC-T4.0.Y", "type": "OPTION"},
                "quantity": "7",
            },
            {
                "instrument": {"symbol": "KALSHI.KXCPIYOY-26DEC-T3.3.Y", "type": "CRYPTO"},
                "quantity": "9",
            },
            _event("KALSHI.KXCPIYOY-26DEC-T3.4.Y", "1"),
        ],
    )
    proc = _run(tmp_path, "msry", portfolio, detail, rates)
    assert proc.returncode == 0
    assert _summary(proc)["ignored_non_event"] == 3
    assert _summary(proc)["kept"] == 1
    doc = _position(tmp_path, "msry")
    assert [row["market_id"] for row in doc["positions"]] == ["kalshi:KXCPIYOY-26DEC-T3.4"]
    assert doc["positions"][0]["size"] == 1


def test_no_suffix_is_written_with_side_match_false(tmp_path: Path) -> None:
    detail, rates = _msry()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.KXU3-26DEC-T3.9.N", "1")])
    proc = _run(tmp_path, "msry", portfolio, detail, rates)
    assert proc.returncode == 0
    row = _position(tmp_path, "msry")["positions"][0]
    assert row["market_id"] == "kalshi:KXU3-26DEC-T3.9"
    assert row["side"] == "no"
    assert row["side_match"] is False
    assert row["size"] == 1


def test_truncated_constituent_page_leaves_the_previous_file(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "houser_kalshi")
    before = previous.read_bytes()
    stamp = previous.stat().st_mtime_ns
    portfolio = _allowed(tmp_path, "houser_kalshi")
    _write_portfolio(portfolio, [_event("KALSHI.KXHOUSERACE-LA06-26-R.Y", "1")])
    detail = {
        "index_id": "houser_kalshi",
        "constituents_count": 861,
        "constituents": {
            "truncated": True,
            "meta": {"total": 285},
            "data": [{"market_id": "kalshi:KXHOUSERACE-LA06-26-R", "weight": 0.01}],
        },
    }
    proc = _run(tmp_path, "houser_kalshi", portfolio, detail, {})
    assert proc.returncode == 2
    assert proc.stderr == "book incomplete; sync stopped\n"
    assert proc.stdout == ""
    assert previous.read_bytes() == before
    assert previous.stat().st_mtime_ns == stamp
    assert not portfolio.exists()


def test_three_of_four_rates_leaves_the_previous_file(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "msry")
    before = previous.read_bytes()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.KXU3-26DEC-T3.9.Y", "1")])
    detail, rates = _msry()
    del rates["hcpi-2026-12-3.5"]
    proc = _run(tmp_path, "msry", portfolio, detail, rates)
    assert proc.returncode == 2
    assert proc.stderr == "sleeve book is partial; sync stopped\n"
    assert previous.read_bytes() == before
    assert not portfolio.exists()


def test_missing_sleeve_rates_stop_as_an_empty_book(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "msry")
    before = previous.read_bytes()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.KXU3-26DEC-T3.9.Y", "1")])
    detail, _rates = _msry()
    proc = _run(tmp_path, "msry", portfolio, detail)
    assert proc.returncode == 2
    assert proc.stderr == "book empty; sync stopped\n"
    assert previous.read_bytes() == before
    assert not portfolio.exists()


def test_constituent_rows_win_over_sleeves(tmp_path: Path) -> None:
    detail, rates = _msry()
    detail["constituents"] = {"data": [{"market_id": "kalshi:ONE", "weight": 0.5, "side": "yes"}]}
    del rates["hcpi-2026-12-3.5"]
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            _event("KALSHI.ONE.Y", "3"),
            _event("KALSHI.KXU3-26DEC-T3.9.Y", "4"),
        ],
    )
    proc = _run(tmp_path, "msry", portfolio, detail, rates)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert _summary(proc)["book"] == "constituents"
    assert _summary(proc)["ignored_off_book"] == 1
    doc = _position(tmp_path, "msry")
    assert [row["market_id"] for row in doc["positions"]] == ["kalshi:ONE"]
    assert doc["positions"][0]["size"] == 3
    assert doc["positions"][0]["role"] == "constituent"


def test_catalog_bytes_stay(tmp_path: Path) -> None:
    catalog = tmp_path / "adjacent_direct_indices.json"
    body = b'{"_schema":{"_placeholders":{"value":true}},"indices":{"example-index":{}}}\n'
    catalog.write_bytes(body)
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.ONE.Y", "1")])
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 0
    assert catalog.read_bytes() == body


def test_slug_traversal_is_refused(tmp_path: Path) -> None:
    planted = tmp_path / "secret.json"
    planted.write_text("do-not-delete", encoding="utf-8")
    detail = _constituent("kalshi:ONE")
    proc = _run(tmp_path, "../secret", planted, detail)
    assert proc.returncode == 1
    assert proc.stderr == "bad index slug\n"
    assert planted.read_text(encoding="utf-8") == "do-not-delete"
    assert not (tmp_path / "positions" / "secret.json").exists()


def test_symlink_payload_is_refused_and_the_outside_file_stays(tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    body = '{"accountId":"ACCT-LEAK","positions":[]}'
    outside.write_text(body, encoding="utf-8")
    link = _allowed(tmp_path, "msry")
    link.symlink_to(outside)
    detail = _constituent("kalshi:ONE")
    for portfolio in (outside, link):
        proc = _run(tmp_path, "msry", portfolio, detail)
        assert proc.returncode == 1
        assert proc.stderr == "portfolio payload path is not the positions payload file\n"
        assert outside.read_text(encoding="utf-8") == body
        assert link.is_symlink()
        assert not (tmp_path / "positions" / "msry.json").exists()


def test_position_symlink_is_replaced_and_the_target_stays(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    positions.mkdir()
    target = positions / "example-index.json"
    original = '{"index":"example-index","positions":[]}'
    target.write_text(original, encoding="utf-8")
    link = positions / "msry.json"
    link.symlink_to(target)
    outside = tmp_path / "keep.json"
    outside.write_text("keep", encoding="utf-8")
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.ONE.Y", "1")])
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 0
    assert not link.is_symlink()
    assert target.read_text(encoding="utf-8") == original
    assert _position(tmp_path, "msry")["positions"][0]["market_id"] == "kalshi:ONE"
    assert str(target) not in proc.stdout

    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.ONE.Y", "2")])
    escaped = positions / "msry.json"
    escaped.unlink()
    escaped.symlink_to(outside)
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 0
    assert outside.read_text(encoding="utf-8") == "keep"
    assert not escaped.is_symlink()
    assert _position(tmp_path, "msry")["positions"][0]["size"] == 2


def test_snapshot_skips_the_public_portfolio_payload(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    positions.mkdir()
    (positions / "msry.json").write_text(
        json.dumps({"index": "msry", "positions": [{"market_id": "kalshi:ONE", "size": 1}]}),
        encoding="utf-8",
    )
    (positions / "msry.public-portfolio.json").write_text(
        json.dumps({"accountId": "ACCT-LEAK", "buyingPower": "50", "positions": []}),
        encoding="utf-8",
    )
    (positions / "msry.index.level.series.json").write_text(
        json.dumps({"unit": "index_level"}),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["ADJACENT_DATA_DIR"] = str(tmp_path)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "portfolio-snapshot.py"), "--json"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0
    assert "ACCT-LEAK" not in proc.stdout
    assert "msry.public-portfolio" not in proc.stdout
    assert "kalshi:ONE" in proc.stdout


def test_portfolio_path_outside_positions_is_refused_and_kept(tmp_path: Path) -> None:
    outside = tmp_path / "public-portfolio.json"
    outside.write_text('{"positions":[]}', encoding="utf-8")
    before = outside.read_bytes()
    proc = _run(tmp_path, "msry", outside, _constituent("kalshi:ONE"))
    assert proc.returncode == 1
    assert proc.stderr == "portfolio payload path is not the positions payload file\n"
    assert outside.read_bytes() == before
    assert not (tmp_path / "positions" / "msry.json").exists()


def test_invalid_json_on_the_allowed_path_is_removed(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "msry")
    before = previous.read_bytes()
    portfolio = _allowed(tmp_path, "msry")
    portfolio.write_bytes(b"{")
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 1
    assert proc.stderr == "portfolio payload is not valid JSON\n"
    assert not portfolio.exists()
    assert previous.read_bytes() == before


def test_fractional_quantity_point_four_zero(tmp_path: Path) -> None:
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            _event("KALSHI.KXU3-26DEC-T3.9.Y", "0.40"),
            _event("KALSHI.KXU3-26DEC-T3.9.N", "nope"),
        ],
    )
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:KXU3-26DEC-T3.9"))
    assert proc.returncode == 0
    assert _summary(proc)["ignored_unparsed"] == 1
    assert _summary(proc)["kept"] == 1
    row = _position(tmp_path, "msry")["positions"][0]
    assert row["size"] == 0.4
    assert isinstance(row["size"], float)


def test_unit_cost_is_quantity_weighted_and_not_clamped(tmp_path: Path) -> None:
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            _event("KALSHI.ONE.Y", "1", costBasis={"unitCost": "0.20"}),
            _event("KALSHI.ONE.Y", "3", costBasis={"unitCost": "0.40"}),
            _event("KALSHI.ONE.Y", "1", costBasis={"unitCost": "70"}),
        ],
    )
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 0
    row = _position(tmp_path, "msry")["positions"][0]
    assert row["size"] == 5
    assert row["cost_basis"] == 0.35


def test_sum_then_quantize_rounds_half_up(tmp_path: Path) -> None:
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            _event("KALSHI.KXU3-26DEC-T3.9.Y", "0.004"),
            _event("KALSHI.KXU3-26DEC-T3.9.Y", "0.004"),
        ],
    )
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:KXU3-26DEC-T3.9"))
    assert proc.returncode == 0
    rows = _position(tmp_path, "msry")["positions"]
    assert len(rows) == 1
    assert rows[0]["size"] == 0.01


def test_source_does_not_import_fcm_rebalance_or_http() -> None:
    source = _SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    banned = {"fcm", "urllib", "http", "httpx", "requests", "socket", "aiohttp", "httplib"}
    found: list[str] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        for name in names:
            if name.split(".")[0] in banned or "rebalance" in name:
                found.append(name)
    assert found == []
    assert "PUBLIC_COM_SECRET" not in source
    assert "PUBLIC_COM_ACCOUNT_ID" not in source


def test_placeholder_market_id_stops_without_a_write(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "demo")
    before = previous.read_bytes()
    portfolio = _allowed(tmp_path, "demo")
    _write_portfolio(portfolio, [_event("KALSHI.INDEX-A.Y", "1")])
    detail = {
        "index_id": "demo",
        "constituents": {"data": [{"market_id": "example:INDEX-A", "side": "yes"}]},
    }
    proc = _run(tmp_path, "demo", portfolio, detail, {})
    assert proc.returncode == 2
    assert proc.stderr == "book is placeholder; sync stopped\n"
    assert proc.stdout == ""
    assert previous.read_bytes() == before
    assert not portfolio.exists()


def test_last_fill_ts_sidecar_is_untouched(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    positions.mkdir()
    sidecar = positions / "msry.last_fill_ts"
    sidecar_body = b"2026-01-01T00:00:00Z\n"
    sidecar.write_bytes(sidecar_body)
    previous = {
        "last_fill_ts": "2026-02-02T00:00:00Z",
        "positions": [{"market_id": "kalshi:OLD", "size": 9}],
    }
    (positions / "msry.json").write_text(json.dumps(previous), encoding="utf-8")
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [_event("KALSHI.ONE.Y", "1", openedAt="2026-03-03T00:00:00Z")],
    )
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 0
    assert sidecar.read_bytes() == sidecar_body
    doc = _position(tmp_path, "msry")
    assert doc["last_fill_ts"] == "2026-02-02T00:00:00Z"
    assert doc["positions"][0]["opened_at"] == "2026-03-03T00:00:00Z"
    assert doc["positions"][0]["market_id"] == "kalshi:ONE"
    assert "kalshi:OLD" not in json.dumps(doc["positions"])


def test_shared_market_id_omits_leg_fields(tmp_path: Path) -> None:
    detail = {
        "index_id": "msry",
        "constituents": {
            "data": [
                {"market_id": "kalshi:SAME", "weight": 0.25, "sleeve": "a", "rate_id": "r1", "side": "yes"},
                {"market_id": "kalshi:SAME", "weight": 0.75, "sleeve": "b", "rate_id": "r2", "side": "no"},
            ]
        },
        "implied_sleeves": [
            {"sleeve": "u3", "lower_rate_id": "missing-lower", "upper_rate_id": "missing-upper"}
        ],
    }
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.SAME.Y", "1")])
    proc = _run(tmp_path, "msry", portfolio, detail, {})
    assert proc.returncode == 0
    row = _position(tmp_path, "msry")["positions"][0]
    assert row["side_match"] is True
    assert row["side"] == "yes"
    for key in ("sleeve", "role", "rate_id", "weight"):
        assert key not in row


def test_string_encoded_portfolio_is_accepted(tmp_path: Path) -> None:
    portfolio = _allowed(tmp_path, "msry")
    body = {"positions": [_event("KALSHI.ONE.Y", "4")]}
    portfolio.write_text(json.dumps(json.dumps(body)), encoding="utf-8")
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 0
    assert _position(tmp_path, "msry")["positions"][0]["size"] == 4
    assert not portfolio.exists()


def test_more_than_10000_position_rows_exits_1(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "msry")
    before = previous.read_bytes()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [_event("KALSHI.ONE.Y", "1") for _ in range(10001)])
    proc = _run(tmp_path, "msry", portfolio, _constituent("kalshi:ONE"))
    assert proc.returncode == 1
    assert proc.stderr == "portfolio has more than 10000 positions\n"
    assert previous.read_bytes() == before
    assert not portfolio.exists()


def test_more_than_5000_legs_stops_without_a_write(tmp_path: Path) -> None:
    previous = _plant(tmp_path, "msry")
    before = previous.read_bytes()
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(portfolio, [])
    detail = _constituent(*(f"kalshi:M{i}" for i in range(5001)))
    proc = _run(tmp_path, "msry", portfolio, detail)
    assert proc.returncode == 2
    assert proc.stderr == "book has more than 5000 legs; sync stopped\n"
    assert previous.read_bytes() == before
    assert not portfolio.exists()


def test_mid_above_one_is_omitted(tmp_path: Path) -> None:
    portfolio = _allowed(tmp_path, "msry")
    _write_portfolio(
        portfolio,
        [
            _event(
                "KALSHI.AAA.Y",
                "1",
                lastPrice={"lastPrice": "0.20", "timestamp": "2026-12-12T15:00:00Z"},
            ),
            _event("KALSHI.BBB.Y", "1", lastPrice={"lastPrice": "70", "timestamp": "t"}),
        ],
    )
    proc = _run(
        tmp_path,
        "msry",
        portfolio,
        _constituent("kalshi:AAA", "kalshi:BBB"),
        mids={"kalshi:AAA": 0.42, "kalshi:BBB": 70},
    )
    assert proc.returncode == 0
    assert _summary(proc)["mids_rejected"] == 1
    rows = {row["market_id"]: row for row in _position(tmp_path, "msry")["positions"]}
    assert rows["kalshi:AAA"]["mid"] == 0.42
    assert "mid" not in rows["kalshi:BBB"]
    assert rows["kalshi:BBB"]["last_price"] == 70
