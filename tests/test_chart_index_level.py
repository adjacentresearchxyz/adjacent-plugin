"""Chart the published index level series without a last-fill sidecar."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tests._hookutil import ROOT, load_script


_T0 = "2026-01-01T00:00:00Z"
_T1 = "2026-01-01T00:01:00Z"
_T2 = "2026-01-01T00:02:00Z"


def _run(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "chart-index.py"), "--index", "demo"],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "ADJACENT_DATA_DIR": str(tmp_path)},
    )


def _dump(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _level(series: list[dict]) -> dict:
    """Match the document tracking-error.py writes for a published series."""
    return {
        "format_version": 1,
        "index": "demo",
        "unit": "index_level",
        "source": "adjacent_price",
        "series": series,
    }


def _plant_last_fill(positions: Path) -> None:
    _dump(
        positions / "demo.index.series.json",
        {
            "series": [
                {"ts": _T0, "value": 100.0},
                {"ts": _T1, "value": 101.0},
            ]
        },
    )
    _dump(
        positions / "demo.portfolio.series.json",
        {"series": [{"ts": _T0, "value": 50.0}]},
    )
    (positions / "demo.last_fill_ts").write_text(_T0, encoding="utf-8")


def test_level_series_rebases_each_series_at_its_first_point(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    index_path = positions / "demo.index.level.series.json"
    portfolio_path = positions / "demo.portfolio.level.series.json"
    _dump(
        index_path,
        _level(
            [
                {"ts": _T0, "value": 8.01},
                {"ts": _T1, "value": 7.47},
            ]
        ),
    )
    _dump(
        portfolio_path,
        _level(
            [
                {"ts": _T0, "value": 8.00},
                {"ts": _T2, "value": 7.44},
            ]
        ),
    )
    index_before = index_path.read_bytes()
    portfolio_before = portfolio_path.read_bytes()

    proc = _run(tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    assert proc.stdout.splitlines() == [
        "ts,index,portfolio",
        f"{_T0},100.0000,100.0000",
        f"{_T1},93.2584,",
        f"{_T2},,93.0000",
    ]
    assert index_path.read_bytes() == index_before
    assert portfolio_path.read_bytes() == portfolio_before
    assert not (positions / "demo.last_fill_ts").exists()

    _plant_last_fill(positions)
    proc = _run(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "93.2584" in proc.stdout
    assert "93.0000" in proc.stdout
    assert "101.0000" not in proc.stdout


def test_missing_portfolio_level_file_leaves_the_column_blank(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    _dump(
        positions / "demo.index.level.series.json",
        _level(
            [
                {"ts": _T0, "value": 8.01},
                {"ts": _T1, "value": 7.47},
            ]
        ),
    )

    proc = _run(tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == [
        "ts,index,portfolio",
        f"{_T0},100.0000,",
        f"{_T1},93.2584,",
    ]
    assert not (positions / "demo.portfolio.level.series.json").exists()


def test_bad_level_file_does_not_fall_through_to_last_fill(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    _plant_last_fill(positions)
    payloads = (
        [],
        {"unit": "usd", "series": [{"ts": _T0, "value": 8.01}]},
        {"unit": "index_level"},
        {"unit": "index_level", "series": []},
        {"unit": "index_level", "series": [{"ts": _T0, "value": "8.01"}]},
    )
    for payload in payloads:
        _dump(positions / "demo.index.level.series.json", payload)
        proc = _run(tmp_path)
        assert proc.returncode == 1, payload
        assert proc.stdout == "", payload
        assert proc.stderr.strip() != "", payload
        assert "Traceback" not in proc.stderr
        assert "101.0000" not in proc.stdout


def test_zero_first_level_exits_before_writing_csv(tmp_path: Path) -> None:
    positions = tmp_path / "positions"
    _dump(
        positions / "demo.index.level.series.json",
        _level([{"ts": _T0, "value": 0}, {"ts": _T1, "value": 7.47}]),
    )
    proc = _run(tmp_path)
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert "Traceback" not in proc.stderr

    _dump(
        positions / "demo.index.level.series.json",
        _level([{"ts": _T0, "value": 8.01}, {"ts": _T1, "value": 7.47}]),
    )
    _dump(
        positions / "demo.portfolio.level.series.json",
        _level([{"ts": _T0, "value": 0}, {"ts": _T2, "value": 7.44}]),
    )
    proc = _run(tmp_path)
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert "Traceback" not in proc.stderr


def test_tracking_csv_uses_level_file_without_old_sidecars(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ADJACENT_DATA_DIR", str(tmp_path))
    positions = tmp_path / "positions"
    _dump(
        positions / "demo.index.level.series.json",
        _level(
            [
                {"ts": _T0, "value": 8.01},
                {"ts": _T1, "value": 7.47},
            ]
        ),
    )
    output = tmp_path / "chart.csv"
    result = load_script("chart-build.py").tracking_csv("demo", output)
    assert result == {"ok": True}
    assert output.read_text(encoding="utf-8").splitlines() == [
        "ts,index,portfolio",
        f"{_T0},100.0000,",
        f"{_T1},93.2584,",
    ]
    assert not (positions / "demo.last_fill_ts").exists()
    assert not (positions / "demo.index.series.json").exists()
    assert not (positions / "demo.portfolio.series.json").exists()
    assert not (positions / "demo.portfolio.level.series.json").exists()


def test_tracking_csv_keeps_missing_file_error_without_level_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ADJACENT_DATA_DIR", str(tmp_path))
    positions = tmp_path / "positions"
    positions.mkdir()
    result = load_script("chart-build.py").tracking_csv("demo", tmp_path / "chart.csv")
    assert result["ok"] is False
    error = result["error"]
    assert error.startswith("tracking data for 'demo' is not installed (missing ")
    assert str(positions / "demo.last_fill_ts") in error
    assert str(positions / "demo.index.series.json") in error
    assert str(positions / "demo.portfolio.series.json") in error
    assert not (tmp_path / "chart.csv").exists()
