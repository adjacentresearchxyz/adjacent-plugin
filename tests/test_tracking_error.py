"""Tracking error is replication level minus published level. No orders."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

from tests._hookutil import ROOT


_SCRIPT = ROOT / "scripts" / "tracking-error.py"
_TS = "2026-12-12T14:23:00Z"
_KIND = "replication series is not the same kind of number as the published index level"


def _run(tmp_path: Path, slug: str, *extra: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["ADJACENT_DATA_DIR"] = str(tmp_path)
    cmd = [sys.executable, str(_SCRIPT), "--index", slug, *extra]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)


def _price(
    tmp_path: Path,
    slug: str,
    points: list[dict],
    *,
    type: str | None = "indices",
    **extra: object,
) -> Path:
    body: dict[str, object] = {"id": slug, "points": points}
    if type is not None:
        body["type"] = type
    body.update(extra)
    path = tmp_path / f"{slug}-price.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _series(
    tmp_path: Path,
    slug: str,
    kind: str,
    points: list[dict],
    *,
    unit: str | None = "index_level",
    source: str | None = "fixture",
) -> Path:
    body: dict[str, object] = {"format_version": 1, "index": slug, "series": points}
    if unit is not None:
        body["unit"] = unit
    if source is not None:
        body["source"] = source
    path = tmp_path / "positions" / f"{slug}.{kind}.level.series.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _published(tmp_path: Path, slug: str) -> Path:
    return tmp_path / "positions" / f"{slug}.index.level.series.json"


def _error(tmp_path: Path, slug: str) -> Path:
    return tmp_path / "tracking" / f"{slug}.error.json"


def _plant_error(tmp_path: Path, slug: str) -> bytes:
    path = _error(tmp_path, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = b'{"stale":true}\n'
    path.write_bytes(body)
    return body


def _point(ts: str, value: object) -> dict:
    return {"ts": ts, "value": value}


def test_ingest_copies_raw_points_without_a_portfolio_file(tmp_path: Path) -> None:
    payload = _price(
        tmp_path,
        "msry",
        [
            {"timestamp": _TS, "price": 7.47},
            {"timestamp": "2026-12-12T14:29:00Z", "price": 8.1, "mid": 100},
        ],
    )
    proc = _run(tmp_path, "msry", "--ingest-published", str(payload))
    assert proc.returncode == 0
    assert proc.stdout == ""
    assert proc.stderr == ""
    assert not (tmp_path / "positions" / "msry.portfolio.level.series.json").exists()
    assert not _error(tmp_path, "msry").exists()
    doc = json.loads(_published(tmp_path, "msry").read_text(encoding="utf-8"))
    assert doc["format_version"] == 1
    assert doc["index"] == "msry"
    assert doc["unit"] == "index_level"
    assert doc["source"] == "adjacent_price"
    assert doc["series"] == [
        {"ts": _TS, "value": 7.47},
        {"ts": "2026-12-12T14:29:00Z", "value": 8.1},
    ]


def test_ingest_accepts_index_indices_and_omitted_type(tmp_path: Path) -> None:
    for kind, slug in (("index", "idx"), ("indices", "msry"), (None, "omit")):
        payload = _price(tmp_path, slug, [{"timestamp": _TS, "price": 7.47}], type=kind)
        proc = _run(tmp_path, slug, "--ingest-published", str(payload))
        assert proc.returncode == 0, kind
        assert proc.stdout == ""
        doc = json.loads(_published(tmp_path, slug).read_text(encoding="utf-8"))
        assert doc["series"][0]["value"] == 7.47


def test_compact_price_document_is_not_ingested(tmp_path: Path) -> None:
    compact = {
        "id": "msry",
        "type": "index",
        "latest": {"timestamp": _TS, "price": 7.47},
        "earliest": {"timestamp": _TS, "price": 7.40},
        "sample": [{"timestamp": _TS, "price": 7.47}],
    }
    mixed = {
        "id": "msry",
        "type": "indices",
        "points": [{"timestamp": _TS, "price": 7.47}],
        "sample": [{"timestamp": _TS, "price": 7.47}],
    }
    for name, body in (("compact", compact), ("mixed", mixed)):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        proc = _run(tmp_path, "msry", "--ingest-published", str(path))
        assert proc.returncode == 1
        assert proc.stderr == "published payload is not a raw index series\n"
        assert proc.stdout == ""
        assert not _published(tmp_path, "msry").exists()


def test_ingest_rejects_id_type_and_point_cap(tmp_path: Path) -> None:
    bad_id = _price(tmp_path, "msry", [{"timestamp": _TS, "price": 7.47}], id="kalshi:KX")
    proc = _run(tmp_path, "msry", "--ingest-published", str(bad_id))
    assert proc.returncode == 1
    assert proc.stderr == "published payload id is not the index slug\n"
    assert not _published(tmp_path, "msry").exists()

    bad_type = _price(tmp_path, "msry", [{"timestamp": _TS, "price": 7.47}], type="rate")
    proc = _run(tmp_path, "msry", "--ingest-published", str(bad_type))
    assert proc.returncode == 1
    assert proc.stderr == "published payload type is not index or indices\n"
    assert not _published(tmp_path, "msry").exists()

    cap = _price(tmp_path, "msry", [{"timestamp": f"t{i}", "price": 1} for i in range(5001)])
    proc = _run(tmp_path, "msry", "--ingest-published", str(cap))
    assert proc.returncode == 1
    assert proc.stderr == "published series has more than 5000 points\n"
    assert not _published(tmp_path, "msry").exists()

    ok = _price(tmp_path, "msry", [{"timestamp": f"t{i}", "price": 1} for i in range(5000)])
    proc = _run(tmp_path, "msry", "--ingest-published", str(ok))
    assert proc.returncode == 0
    doc = json.loads(_published(tmp_path, "msry").read_text(encoding="utf-8"))
    assert len(doc["series"]) == 5000


def test_missing_portfolio_series_exits_2(tmp_path: Path) -> None:
    _series(tmp_path, "msry", "index", [_point(_TS, 7.47)], source="adjacent_price")
    chart = tmp_path / "positions" / "msry.portfolio.series.json"
    chart.write_text(
        json.dumps({"series": [{"ts": _TS, "value": 100}]}),
        encoding="utf-8",
    )
    positions = tmp_path / "positions" / "msry.json"
    positions.write_text(
        json.dumps({"positions": [{"notional": 500, "pnl_pct_mid": 4}]}),
        encoding="utf-8",
    )
    stale = _plant_error(tmp_path, "msry")
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == "portfolio index-level series missing; not computing tracking error\n"
    assert proc.stdout == ""
    assert _error(tmp_path, "msry").read_bytes() == stale


def test_diff_refuses_unit_source_and_unaligned_timestamps(tmp_path: Path) -> None:
    _series(tmp_path, "msry", "index", [_point(_TS, 7.47)], source="adjacent_price")
    _series(
        tmp_path,
        "msry",
        "portfolio",
        [_point(_TS, "8.00")],
        unit="return_index",
        source="fixture",
    )
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == "series unit is not index_level\n"

    _series(tmp_path, "msry", "portfolio", [_point(_TS, "8.00")], source=None)
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == "replication series has no source\n"

    _series(tmp_path, "msry", "portfolio", [_point(_TS, "8.00")], source="Current_Value")
    stale = _plant_error(tmp_path, "msry")
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == "replication source is a cash mark\n"
    assert proc.stdout == ""
    assert _error(tmp_path, "msry").read_bytes() == stale

    _series(tmp_path, "msry", "portfolio", [_point("2026-12-12T15:00:00Z", "7.51")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == "no aligned index-level points\n"
    assert proc.stdout == ""
    assert "0.0000" not in proc.stdout


def test_ratio_keeps_8_against_7_47(tmp_path: Path) -> None:
    """8.00 against 7.47 is about 1.07x, so the 5x check does not refuse it.

    The check is not a general dollar detector. This source is fixture,
    not a cash label. The same levels with a cash source are refused.
    """
    _series(tmp_path, "msry", "index", [_point(_TS, "7.47")], source="adjacent_price")
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "8.00")], source="fixture")
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert proc.stdout == "tracking error +0.5300%\n"
    doc = json.loads(_error(tmp_path, "msry").read_text(encoding="utf-8"))
    assert doc["points"][0]["tracking_error_pct"] == "0.5300"


def test_ratio_refuses_500_against_7_47(tmp_path: Path) -> None:
    """500 against 7.47 is about 67x and is refused. There is no override."""
    _series(tmp_path, "msry", "index", [_point(_TS, "7.47")], source="adjacent_price")
    _series(tmp_path, "msry", "portfolio", [_point(_TS, 500)], source="fixture")
    stale = _plant_error(tmp_path, "msry")
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == _KIND + "\n"
    assert proc.stdout == ""
    assert _error(tmp_path, "msry").read_bytes() == stale


def test_ratio_boundary_and_zero_published_level(tmp_path: Path) -> None:
    _series(tmp_path, "msry", "index", [_point(_TS, "1")])
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "5")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stdout == "tracking error +4.0000%\n"
    kept = _error(tmp_path, "msry").read_bytes()

    _series(tmp_path, "msry", "portfolio", [_point(_TS, "5.0001")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == _KIND + "\n"
    assert _error(tmp_path, "msry").read_bytes() == kept

    _series(tmp_path, "msry", "index", [_point(_TS, "0")])
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "1")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stdout == "tracking error +1.0000%\n"

    _series(tmp_path, "msry", "portfolio", [_point(_TS, "1.0001")])
    stale = _plant_error(tmp_path, "msry")
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 2
    assert proc.stderr == _KIND + "\n"
    assert _error(tmp_path, "msry").read_bytes() == stale


def test_success_prints_level_difference(tmp_path: Path) -> None:
    payload = _price(tmp_path, "msry", [{"timestamp": _TS, "price": 7.47}])
    ingested = _run(tmp_path, "msry", "--ingest-published", str(payload))
    assert ingested.returncode == 0
    assert ingested.stdout == ""
    positions = tmp_path / "positions"
    for name, value in (
        ("msry.index.series.json", 100),
        ("msry.portfolio.series.json", 100),
    ):
        (positions / name).write_text(
            json.dumps({"series": [{"ts": _TS, "value": value}]}),
            encoding="utf-8",
        )
    (positions / "msry.json").write_text(
        json.dumps({"positions": [{"notional": 500, "pnl_pct_mid": 1.5}]}),
        encoding="utf-8",
    )
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "7.51")], source="fixture")
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert proc.stdout == "tracking error +0.0400%\n"
    doc = json.loads(_error(tmp_path, "msry").read_text(encoding="utf-8"))
    assert doc["index"] == "msry"
    assert doc["unit"] == "index_level"
    point = doc["points"][0]
    assert point == {
        "ts": _TS,
        "published": "7.4700",
        "replication": "7.5100",
        "tracking_error_pct": "0.0400",
    }
    assert all(isinstance(point[key], str) for key in ("published", "replication", "tracking_error_pct"))


def test_latest_shared_timestamp_is_printed(tmp_path: Path) -> None:
    early = "2026-12-12T14:00:00Z"
    middle = "2026-12-12T15:00:00Z"
    late = "2026-12-12T16:00:00Z"
    _series(
        tmp_path,
        "msry",
        "index",
        [
            _point(early, "7.47"),
            _point(late, "7.50"),
            _point(middle, "7.47"),
            _point("2026-12-12T13:00:00Z", "7.47"),
        ],
        source="adjacent_price",
    )
    _series(
        tmp_path,
        "msry",
        "portfolio",
        [
            _point(early, "7.57"),
            _point(late, "7.50"),
            _point(middle, "7.51"),
            _point("2026-12-12T17:00:00Z", "9"),
        ],
    )
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stdout == "tracking error +0.0000%\n"
    doc = json.loads(_error(tmp_path, "msry").read_text(encoding="utf-8"))
    assert {point["ts"] for point in doc["points"]} == {early, middle, late}
    by_ts = {point["ts"]: point["tracking_error_pct"] for point in doc["points"]}
    assert by_ts[early] == "0.1000"
    assert by_ts[middle] == "0.0400"
    assert by_ts[late] == "0.0000"


def test_rounding_is_half_up_after_subtraction(tmp_path: Path) -> None:
    _series(tmp_path, "msry", "index", [_point(_TS, "1.00020")])
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "1.00025")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stdout == "tracking error +0.0001%\n"
    doc = json.loads(_error(tmp_path, "msry").read_text(encoding="utf-8"))
    assert doc["points"][0]["tracking_error_pct"] == "0.0001"

    _series(tmp_path, "msry", "index", [_point(_TS, "1.00004")])
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "1.00006")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stdout == "tracking error +0.0000%\n"


def test_negative_difference_keeps_its_sign(tmp_path: Path) -> None:
    _series(tmp_path, "msry", "index", [_point(_TS, "-7.47")])
    _series(tmp_path, "msry", "portfolio", [_point(_TS, "-7.51")])
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 0
    assert proc.stdout == "tracking error -0.0400%\n"
    doc = json.loads(_error(tmp_path, "msry").read_text(encoding="utf-8"))
    assert doc["points"][0]["tracking_error_pct"] == "-0.0400"
    assert doc["points"][0]["published"] == "-7.4700"


def test_diff_cap_and_separate_modes(tmp_path: Path) -> None:
    _series(tmp_path, "msry", "index", [_point(_TS, "7.47")])
    _series(
        tmp_path,
        "msry",
        "portfolio",
        [_point(f"t{i}", "7.47") for i in range(5001)],
    )
    proc = _run(tmp_path, "msry")
    assert proc.returncode == 1
    assert proc.stderr == "series has more than 5000 points\n"
    assert not _error(tmp_path, "msry").exists()

    payload = _price(tmp_path, "msry", [{"timestamp": _TS, "price": 7.47}])
    before = _published(tmp_path, "msry").read_bytes()
    proc = _run(tmp_path, "msry", "--ingest-published", str(payload), "--diff")
    assert proc.returncode == 1
    assert proc.stderr == "ingest and diff are separate invocations\n"
    assert _published(tmp_path, "msry").read_bytes() == before

    proc = _run(tmp_path, "../msry")
    assert proc.returncode == 1
    assert proc.stderr == "bad index slug\n"


def test_source_does_not_import_network_or_orders() -> None:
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
            root = name.split(".")[0]
            if root in banned or "rebalance" in name or "chart" in name:
                found.append(name)
    assert found == []
    assert "buy_event_contract" not in source
    assert "price_sleeve" not in source
