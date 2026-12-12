"""plan-index prints legs and does not size, write, or send."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

from tests._hookutil import ROOT, load_script
from tests.test_index_book import _msry


_SCRIPT = ROOT / "scripts" / "plan-index.py"
_CATALOG = ROOT / "data" / "adjacent_direct_indices.json"
_POSITIONS = ROOT / "data" / "positions"
_TRACKING = ROOT / "data" / "tracking"
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_KEYS = ["index", "ts", "status", "reason", "book", "legs", "sells", "buys"]
_MARKETS = [
    "kalshi:KXU3-26DEC-T3.9",
    "kalshi:KXU3-26DEC-T4.0",
    "kalshi:KXCPIYOY-26DEC-T3.3",
    "kalshi:KXCPIYOY-26DEC-T3.4",
]


def _snapshot(path: Path) -> list[tuple[str, bytes]]:
    if not path.exists():
        return []
    rows: list[tuple[str, bytes]] = []
    for item in sorted(path.rglob("*")):
        if item.is_file():
            rows.append((str(item.relative_to(path)), item.read_bytes()))
    return rows


def _write(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def _run(
    slug: str,
    detail_path: Path,
    rates_path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    catalog = _CATALOG.read_bytes()
    positions = _snapshot(_POSITIONS)
    tracking = _snapshot(_TRACKING)
    cmd = [
        sys.executable,
        str(_SCRIPT),
        "--index",
        slug,
        "--detail",
        str(detail_path),
    ]
    if rates_path is not None:
        cmd.extend(["--rates", str(rates_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=ROOT)
    assert _CATALOG.read_bytes() == catalog
    assert _snapshot(_POSITIONS) == positions
    assert _snapshot(_TRACKING) == tracking
    return proc


def _assert_no_contract_count(stdout: str, doc: dict) -> None:
    assert doc["buys"] == []
    assert doc["sells"] == []
    for token in ('"size"', '"mid"', '"quantity"', '"count"', '"contracts"'):
        assert token not in stdout
    for leg in doc["legs"]:
        assert "size" not in leg
        assert "mid" not in leg


def _document(proc: subprocess.CompletedProcess[str]) -> dict:
    doc = json.loads(proc.stdout)
    assert list(doc) == _KEYS
    assert _TS.fullmatch(doc["ts"])
    return doc


def test_sleeve_book_prints_unsized_legs(tmp_path: Path) -> None:
    detail, rates = _msry()
    detail_path = _write(tmp_path / "detail.json", json.dumps(detail))
    rates_path = _write(tmp_path / "rates.json", json.dumps(rates))
    proc = _run("msry", detail_path, rates_path)
    assert proc.returncode == 0
    assert proc.stderr == ""
    doc = _document(proc)
    book = load_script("index_book.py").index_book(detail, rates)
    assert doc["index"] == "msry"
    assert doc["status"] == "unsized"
    assert doc["reason"] == "sizing rule unset"
    assert doc["book"] == "sleeves"
    assert doc["legs"] == book["legs"]
    assert [leg["market_id"] for leg in doc["legs"]] == _MARKETS
    _assert_no_contract_count(proc.stdout, doc)


def test_constituent_weight_stays_unsized(tmp_path: Path) -> None:
    detail, _rates = _msry()
    detail["constituents"] = {
        "data": [{"market_id": "kalshi:KXU3-26DEC-T3.9", "weight": 0.5}]
    }
    detail_path = _write(tmp_path / "detail.json", json.dumps(detail))
    proc = _run("msry", detail_path)
    assert proc.returncode == 0
    assert proc.stderr == ""
    doc = _document(proc)
    assert doc["status"] == "unsized"
    assert doc["reason"] == "sizing rule unset"
    assert doc["book"] == "constituents"
    assert doc["legs"][0]["weight"] == 0.5
    assert doc["legs"][0]["market_id"] == "kalshi:KXU3-26DEC-T3.9"
    _assert_no_contract_count(proc.stdout, doc)


def test_truncated_book_is_refused(tmp_path: Path) -> None:
    detail = {
        "index_id": "houser_kalshi",
        "constituents_count": 861,
        "constituents": {
            "truncated": True,
            "meta": {"total": 285},
            "data": [{"market_id": "kalshi:KXHOUSERACE-LA06-26-R", "weight": 0.01}],
        },
    }
    detail_path = _write(tmp_path / "detail.json", json.dumps(detail))
    proc = _run("houser_kalshi", detail_path)
    assert proc.returncode == 2
    assert proc.stderr == ""
    doc = _document(proc)
    assert doc["status"] == "refused"
    assert doc["reason"] == "truncated book"
    assert doc["book"] == "incomplete"
    assert doc["index"] == "houser_kalshi"
    assert doc["legs"] == []
    _assert_no_contract_count(proc.stdout, doc)


def test_empty_book_is_refused(tmp_path: Path) -> None:
    detail = {
        "index_id": "bare",
        "constituents": {"data": []},
        "implied_sleeves": [],
    }
    detail_path = _write(tmp_path / "detail.json", json.dumps(detail))
    proc = _run("bare", detail_path)
    assert proc.returncode == 2
    assert proc.stderr == ""
    doc = _document(proc)
    assert doc["status"] == "refused"
    assert doc["reason"] == "book empty"
    assert doc["book"] == "empty"
    assert doc["index"] == "bare"
    assert doc["legs"] == []
    _assert_no_contract_count(proc.stdout, doc)


def test_slug_mismatch_prints_no_document(tmp_path: Path) -> None:
    detail, rates = _msry()
    detail_path = _write(tmp_path / "detail.json", json.dumps(detail))
    rates_path = _write(tmp_path / "rates.json", json.dumps(rates))
    proc = _run("other", detail_path, rates_path)
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr == "detail slug does not match --index\n"


def test_bad_detail_json_prints_no_document(tmp_path: Path) -> None:
    detail_path = _write(tmp_path / "detail.json", "{")
    proc = _run("msry", detail_path)
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr == "bad detail json\n"


def test_missing_detail_prints_no_document(tmp_path: Path) -> None:
    proc = _run("msry", tmp_path / "missing.json")
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr == "missing detail\n"


def test_missing_rates_file_prints_no_document(tmp_path: Path) -> None:
    detail, _rates = _msry()
    detail_path = _write(tmp_path / "detail.json", json.dumps(detail))
    proc = _run("msry", detail_path, tmp_path / "missing-rates.json")
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr == "missing rates\n"


def test_source_does_not_import_network_fcm_or_rebalance() -> None:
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
    assert "adjacent_direct_indices" not in source
    assert "_placeholders" not in source
    assert "--fcm" not in source
    assert "buy_event_contract" not in source
