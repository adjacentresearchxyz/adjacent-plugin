"""FCM routing. Public is ready. IBKR and Robinhood are closed."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from tests._hookutil import ROOT, load_script


_HOLD = (
    "public routes through MCP; the agent sends these after the user accepts. "
    "This process must not send them.\n"
)
_CLOSED = "event contracts are not on this MCP"


def _yes_buy():
    return {
        "index": "msry",
        "sells": [],
        "buys": [
            {
                "market_id": "kalshi:KXU3-26DEC-T3.9",
                "side": "yes",
                "size": 3,
                "mid": 0.715,
            }
        ],
    }


def _write_plan(path, plan=None):
    path.write_text(json.dumps(plan or _yes_buy()), encoding="utf-8")


def _allow_catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("ADJACENT_DATA_DIR", str(tmp_path))
    catalog = tmp_path / "adjacent_direct_indices.json"
    catalog.write_text(
        json.dumps({"_schema": {"_placeholders": {"value": False}}}),
        encoding="utf-8",
    )


def _run(*args, env=None):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/rebalance-index.py"), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def test_public_route_builds_a_yes_buy_intent():
    module = load_script("fcm.py")
    assert module.FCMS["public"]["server"] == "https://mcp.public.com/mcp"
    results, missing = module.route("public", _yes_buy())
    assert missing == []
    assert results["fcm"] == "public"
    assert results["transport"] == "mcp"
    assert results["status"] == "ready"
    assert results["reason"] is None
    assert len(results["orders"]) == 1
    order = results["orders"][0]
    assert results["rejected"] == []
    assert order == {
        "tool": "buy_event_contract",
        "contract_symbol": "KALSHI.KXU3-26DEC-T3.9.Y",
        "quantity": "3",
        "limit_price": "0.72",
    }


def test_empty_public_plan_is_closed():
    module = load_script("fcm.py")
    results, missing = module.route("public", {"buys": [], "sells": []})
    assert missing == []
    assert results["status"] == "closed"
    assert results["orders"] == []
    assert results["rejected"] == []
    assert results["reason"] == "no buy to route"


def test_closed_fcms_return_no_orders():
    module = load_script("fcm.py")
    for name in ("ibkr", "hood"):
        results, missing = module.route(name, _yes_buy())
        assert missing == []
        assert results["status"] == "closed"
        assert results["reason"] == _CLOSED
        assert results["orders"] == []
        assert results["transport"] == "mcp"


def test_unknown_fcm_exits_like_an_unknown_exchange():
    module = load_script("fcm.py")
    try:
        module.route("cme", _yes_buy())
    except SystemExit as exc:
        message = str(exc)
    else:
        raise AssertionError("unknown fcm did not exit")
    assert "unknown --fcm" in message
    assert "cme" in message
    assert "hood" in message and "ibkr" in message and "public" in message


def test_public_sell_is_not_a_buy_tool_call():
    module = load_script("fcm.py")
    plan = {
        "sells": [
            {
                "market_id": "kalshi:KXU3-26DEC-T3.9",
                "side": "no",
                "size": 1,
                "mid": 0.29,
            }
        ],
        "buys": [],
    }
    results, _missing = module.route("public", plan)
    assert results["status"] == "closed"
    assert results["orders"] == []
    assert results["rejected"][0]["reason"] == (
        "the Public MCP buys event contracts and does not sell them"
    )


def test_yes_side_and_percent_quote_and_zero_size():
    module = load_script("fcm.py")
    plan = {
        "buys": [
            {"market_id": "kalshi:KXU3-26DEC-T3.9", "side": "YES", "size": 3, "mid": 73},
            {"market_id": "kalshi:KXU3-26DEC-T4.0", "side": "no", "size": 0.4, "mid": 0.285},
            {"market_id": "presr_kalshi", "side": "yes", "size": 1, "mid": 0.5},
            {"market_id": "kalshi:KXU3-26DEC-T3.9", "side": "yes", "size": 0, "mid": 0.72},
        ],
        "sells": [],
    }
    results, _missing = module.route("public", plan)
    assert results["status"] == "ready"
    assert results["orders"] == [
        {
            "tool": "buy_event_contract",
            "contract_symbol": "KALSHI.KXU3-26DEC-T3.9.Y",
            "quantity": "3",
            "limit_price": "0.73",
        },
        {
            "tool": "buy_event_contract",
            "contract_symbol": "KALSHI.KXU3-26DEC-T4.0.N",
            "quantity": "0.40",
            "limit_price": "0.29",
        },
    ]
    assert len(results["rejected"]) == 2


def test_cli_public_dry_run_prints_the_symbol(tmp_path):
    plan = tmp_path / "plan.json"
    _write_plan(plan)
    result = _run("--index", "msry", "--plan", str(plan), "--fcm", "public", "--dry-run")
    assert result.returncode == 0
    assert "KALSHI.KXU3-26DEC-T3.9.Y" in result.stdout
    payload = json.loads(result.stdout)
    assert payload["status"] == "ready"
    assert payload["orders"][0]["limit_price"] == "0.72"
    assert payload["orders"][0]["quantity"] == "3"
    assert payload["orders"][0]["contract_symbol"] == "KALSHI.KXU3-26DEC-T3.9.Y"


def test_cli_public_json_prints_routed_results(tmp_path):
    plan = tmp_path / "plan.json"
    _write_plan(plan)
    result = _run("--index", "msry", "--plan", str(plan), "--fcm", "public", "--json")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["orders"][0]["contract_symbol"] == "KALSHI.KXU3-26DEC-T3.9.Y"
    assert "placed" not in result.stdout.lower()


def test_cli_public_real_run_exits_2_and_does_not_place(tmp_path, monkeypatch):
    _allow_catalog(tmp_path, monkeypatch)
    plan = tmp_path / "plan.json"
    _write_plan(plan)
    result = _run(
        "--index",
        "msry",
        "--plan",
        str(plan),
        "--fcm",
        "public",
        "--allow-weekend",
        env={**os.environ, "ADJACENT_DATA_DIR": str(tmp_path)},
    )
    assert result.returncode == 2
    assert result.stderr == _HOLD
    assert "placed" not in result.stdout.lower()
    assert "placed" not in result.stderr.lower()
    assert "KALSHI.KXU3-26DEC-T3.9.Y" in result.stdout


def test_cli_closed_fcm_real_run_exits_1(tmp_path):
    catalog = tmp_path / "adjacent_direct_indices.json"
    catalog.write_text(
        json.dumps({"_schema": {"_placeholders": {"value": False}}}),
        encoding="utf-8",
    )
    plan = tmp_path / "plan.json"
    _write_plan(plan)
    env = {**os.environ, "ADJACENT_DATA_DIR": str(tmp_path)}
    for name in ("ibkr", "hood"):
        result = _run(
            "--index",
            "msry",
            "--plan",
            str(plan),
            "--fcm",
            name,
            "--allow-weekend",
            env=env,
        )
        assert result.returncode == 1
        payload = json.loads(result.stdout)
        assert payload["status"] == "closed"
        assert payload["reason"] == _CLOSED
        assert payload["orders"] == []


def test_cli_without_fcm_dry_runs_the_exchange_plan(tmp_path):
    plan = tmp_path / "plan.json"
    _write_plan(plan)
    result = _run("--index", "msry", "--plan", str(plan), "--dry-run")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["index"] == "msry"
    assert payload["buys"][0]["market_id"] == "kalshi:KXU3-26DEC-T3.9"
    assert "fcm" not in payload
    assert "_placed_at" in payload


def test_cli_fcm_real_run_keeps_weekend_and_catalog_gates(tmp_path, monkeypatch):
    module = load_script("rebalance-index.py")
    plan = tmp_path / "plan.json"
    _write_plan(plan)
    monkeypatch.setenv("ADJACENT_DATA_DIR", str(tmp_path))

    class Saturday:
        @staticmethod
        def now(tz):
            class Day:
                def weekday(self):
                    return 5
            return Day()

    monkeypatch.setattr(module, "datetime", Saturday)

    def routed(*_args, **_kwargs):
        raise AssertionError("route called")

    monkeypatch.setattr(module, "route", routed)
    monkeypatch.setattr(
        sys,
        "argv",
        ["rebalance-index.py", "--index", "msry", "--plan", str(plan), "--fcm", "public"],
    )
    try:
        module.main()
    except SystemExit as exc:
        message = str(exc)
    else:
        raise AssertionError("weekend gate did not exit")
    assert "weekend" in message

    class Tuesday:
        @staticmethod
        def now(tz):
            class Day:
                def weekday(self):
                    return 1
            return Day()

    monkeypatch.setattr(module, "datetime", Tuesday)
    (tmp_path / "adjacent_direct_indices.json").write_text(
        json.dumps({"_schema": {"_placeholders": {"value": True}}}),
        encoding="utf-8",
    )
    try:
        module.main()
    except SystemExit as exc:
        message = str(exc)
    else:
        raise AssertionError("catalog gate did not exit")
    assert "_placeholders" in message
