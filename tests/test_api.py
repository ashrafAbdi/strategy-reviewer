import sqlite3
from math import isfinite

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import _allowed_origins, app
from app.models import BacktestRequest, WalkForwardRequest
from app.storage import init_db, list_runs
from tests.helpers import make_passing_prices


client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_history_database(tmp_path, monkeypatch):
    db_path = tmp_path / "history.sqlite3"
    monkeypatch.setenv("STRATEGY_REVIEWER_DB", str(db_path))
    init_db(db_path)


def test_health_check():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_backtest_success_shape():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100 + index for index in range(40)],
            "fast_period": 5,
            "slow_period": 10,
            "initial_cash": 10000,
        },
    )

    assert response.status_code == 200
    body = response.json()

    assert {
        "initial_cash",
        "final_equity",
        "total_return",
        "total_trades",
        "trade_pnls",
        "equity_curve",
        "metrics",
        "review",
    } <= body.keys()
    assert {
        "total_trades",
        "wins",
        "losses",
        "breakeven",
        "win_rate",
        "avg_win",
        "avg_loss",
        "payoff_ratio",
        "expectancy",
        "breakeven_win_rate",
        "profit_factor",
        "sortino",
        "risk_of_ruin",
        "max_drawdown",
    } <= body["metrics"].keys()
    assert {"verdict", "passed", "passed_count", "checks", "gates"} <= body["review"].keys()
    assert isinstance(body["metrics"]["max_drawdown"], (int, float))
    assert body["review"]["verdict"] in ("PASS", "FAIL")


def test_backtest_returns_sortino_and_risk_of_ruin():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100 + index for index in range(40)],
            "fast_period": 5,
            "slow_period": 10,
            "initial_cash": 10000,
        },
    )

    assert response.status_code == 200
    metrics = response.json()["metrics"]
    sortino = metrics["sortino"]
    risk_of_ruin = metrics["risk_of_ruin"]

    assert sortino is None or isinstance(sortino, float)
    assert risk_of_ruin is None or (
        isinstance(risk_of_ruin, (int, float)) and 0 <= risk_of_ruin <= 1
    )


def test_backtest_can_pass_all_gates():
    prices = make_passing_prices()
    client = TestClient(app)
    response = client.post(
        "/backtest",
        json={
            "close_prices": prices,
            "fast_period": 5,
            "slow_period": 10,
            "initial_cash": 10000,
            "risk_free_rate": 0.0,
            "risk_per_trade": 0.01,
        },
    )

    assert response.status_code == 200
    body = response.json()
    metrics = body["metrics"]

    assert body["total_trades"] >= 100
    for name in (
        "sortino",
        "max_drawdown",
        "expectancy",
        "profit_factor",
        "risk_of_ruin",
    ):
        assert isinstance(metrics[name], (int, float))
        assert isfinite(metrics[name])
    assert 0.0 <= metrics["risk_of_ruin"] <= 1.0

    review = body["review"]
    assert review["verdict"] == "PASS"
    assert review["passed"] is True
    assert review["passed_count"] == 6


def test_api_costs_reduce_final_equity():
    payload = {
        "close_prices": make_passing_prices(),
        "fast_period": 5,
        "slow_period": 10,
        "initial_cash": 10000,
        "risk_free_rate": 0,
        "risk_per_trade": 0.01,
    }
    without_costs = client.post(
        "/backtest",
        json={**payload, "fee_bps": 0, "slippage_bps": 0},
    )
    with_costs = client.post(
        "/backtest",
        json={**payload, "fee_bps": 10, "slippage_bps": 5},
    )

    assert without_costs.status_code == 200
    assert with_costs.status_code == 200
    assert with_costs.json()["final_equity"] < without_costs.json()["final_equity"]


def test_api_costs_validation():
    response = client.post(
        "/backtest",
        json={
            "close_prices": make_passing_prices(),
            "fast_period": 5,
            "slow_period": 10,
            "fee_bps": -1,
        },
    )

    assert response.status_code == 422


def test_cost_upper_bound_validation():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 101],
            "fast_period": 1,
            "slow_period": 2,
            "fee_bps": 5000,
        },
    )

    assert response.status_code == 422


def test_costs_can_flip_pass_to_fail():
    response = client.post(
        "/backtest",
        json={
            "close_prices": make_passing_prices(),
            "fast_period": 5,
            "slow_period": 10,
            "initial_cash": 10000,
            "risk_free_rate": 0,
            "risk_per_trade": 0.01,
            "fee_bps": 500,
            "slippage_bps": 500,
        },
    )

    assert response.status_code == 200
    assert response.json()["review"]["verdict"] == "FAIL"


def test_api_strategy_selector_sma():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100 + index for index in range(40)],
            "fast_period": 5,
            "slow_period": 10,
        },
    )

    assert response.status_code == 200
    assert "strategy" not in response.json()


def test_api_strategy_selector_rsi():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 90, 80, 90, 100, 110, 100, 90, 80, 90],
            "strategy": "rsi_reversion",
            "rsi_period": 2,
        },
    )

    assert response.status_code == 200
    assert response.json()["total_trades"] >= 1


def test_api_strategy_selector_breakout():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [3, 2, 4, 1, 5, 2, 6, 1],
            "strategy": "breakout",
            "lookback": 2,
            "fast_period": 10,
            "slow_period": 5,
        },
    )

    assert response.status_code == 200
    assert response.json()["total_trades"] >= 1


def test_api_invalid_strategy():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 101],
            "strategy": "not_a_strategy",
        },
    )

    assert response.status_code == 422


def test_backtest_rejects_invalid_sma_periods():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 101],
            "strategy": "sma_cross",
            "fast_period": 10,
            "slow_period": 10,
        },
    )

    assert response.status_code == 422
    assert any(
        "fast_period must be smaller than slow_period" in error["msg"]
        for error in response.json()["detail"]
    )


def test_backtest_request_rejects_invalid_sma_periods():
    with pytest.raises(ValidationError, match="fast_period must be smaller than slow_period"):
        BacktestRequest(
            close_prices=[100, 101],
            strategy="sma_cross",
            fast_period=30,
            slow_period=10,
        )


def test_api_rejects_invalid_rsi_threshold_order():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 101],
            "strategy": "rsi_reversion",
            "oversold": 70,
            "overbought": 30,
        },
    )

    assert response.status_code == 422


def test_history_includes_strategy():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 90, 80, 90, 100, 110, 100, 90, 80, 90],
            "strategy": "rsi_reversion",
            "rsi_period": 2,
        },
    )

    assert response.status_code == 200
    runs = client.get("/history").json()["runs"]

    assert runs[0]["strategy"] == "rsi_reversion"


def test_history_migrates_existing_database(tmp_path):
    db_path = tmp_path / "legacy-history.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE backtest_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                price_count INTEGER NOT NULL,
                price_hash TEXT NOT NULL,
                fast_period INTEGER NOT NULL,
                slow_period INTEGER NOT NULL,
                initial_cash REAL NOT NULL,
                fee_bps REAL NOT NULL,
                slippage_bps REAL NOT NULL,
                total_trades INTEGER NOT NULL,
                final_equity REAL NOT NULL,
                verdict TEXT NOT NULL,
                passed_count INTEGER NOT NULL,
                total_gates INTEGER NOT NULL,
                metrics_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO backtest_runs (
                created_at, price_count, price_hash, fast_period, slow_period,
                initial_cash, fee_bps, slippage_bps, total_trades, final_equity,
                verdict, passed_count, total_gates, metrics_json
            ) VALUES ('2026-01-01T00:00:00+00:00', 2, 'abc', 5, 10,
                      10000, 0, 0, 0, 10000, 'FAIL', 1, 6, '{}')
            """
        )

    init_db(db_path)

    runs = list_runs(db_path=db_path)
    assert runs[0]["strategy"] == "sma_cross"


def test_backtest_invalid_prices():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [0, 0],
            "fast_period": 5,
            "slow_period": 10,
        },
    )
    assert response.status_code == 422

    for price in (-1, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError, match="positive finite prices"):
            BacktestRequest(close_prices=[price, 100])


def test_backtest_fast_greater_or_equal_slow():
    response = client.post(
        "/backtest",
        json={
            "close_prices": [100, 101, 102],
            "fast_period": 10,
            "slow_period": 5,
        },
    )

    assert response.status_code in (400, 422)


def test_history_empty_or_growing():
    before_response = client.get("/history")

    assert before_response.status_code == 200
    before = before_response.json()["runs"]
    assert isinstance(before, list)

    payload = {
        "close_prices": [100, 101],
        "fast_period": 1,
        "slow_period": 2,
    }
    assert client.post("/backtest", json=payload).status_code == 200
    assert client.post("/backtest", json=payload).status_code == 200

    after_response = client.get("/history")
    assert after_response.status_code == 200
    after = after_response.json()["runs"]

    assert len(after) >= len(before) + 1
    assert after[0]["id"] > after[1]["id"]
    assert "metrics_json" not in after[0]


def test_history_limit_validation():
    too_small = client.get("/history?limit=0")
    too_large = client.get("/history?limit=99999")

    assert too_small.status_code == 200
    assert len(too_small.json()["runs"]) <= 1
    assert too_large.status_code == 200
    assert len(too_large.json()["runs"]) <= 100


def test_walk_forward_success_shape():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100 + (index % 10) for index in range(100)],
            "fast_periods": [2, 5],
            "slow_periods": [10, 20],
            "is_window": 40,
            "oos_window": 20,
            "initial_cash": 10000,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert {
        "initial_cash",
        "final_equity",
        "total_return",
        "windows",
        "window_count",
        "completed_windows",
        "unrankable_windows",
        "coverage_complete",
        "covered_price_count",
        "total_price_count",
        "oos_trade_pnls",
        "equity_curve",
        "metrics",
        "review",
    } <= body.keys()
    assert body["coverage_complete"] is True
    assert len(body["windows"]) == 3
    assert {
        "verdict",
        "passed",
        "passed_count",
        "checks",
        "gates",
    } <= body["review"].keys()
    assert len(body["review"]["gates"]) == 7
    assert body["review"]["checks"]["oos_coverage"] is (
        body["unrankable_windows"] == 0
        and body["coverage_complete"]
    )
    assert body["review"]["passed_count"] == sum(
        gate["passed"] for gate in body["review"]["gates"]
    )


def test_walk_forward_invalid_sma_combination():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100, 101, 102, 103, 104],
            "fast_periods": [10],
            "slow_periods": [5],
            "is_window": 3,
            "oos_window": 2,
        },
    )
    assert response.status_code == 422


def test_walk_forward_invalid_prices():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100, 0, 102],
            "fast_periods": [2],
            "slow_periods": [3],
            "is_window": 2,
            "oos_window": 1,
        },
    )
    assert response.status_code == 422

    for price in (-1, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            WalkForwardRequest(
                close_prices=[100, price, 102],
                fast_periods=[2],
                slow_periods=[3],
                is_window=2,
                oos_window=1,
            )


def test_walk_forward_invalid_transaction_costs():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100, 101, 102, 103],
            "fast_periods": [1],
            "slow_periods": [2],
            "is_window": 2,
            "oos_window": 2,
            "fee_bps": 5000,
            "slippage_bps": 5000,
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize("field", ["risk_free_rate", "fee_bps", "slippage_bps"])
def test_walk_forward_rejects_boolean_risk_and_cost_values(field):
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100, 101, 102, 103],
            "fast_periods": [1],
            "slow_periods": [2],
            "is_window": 2,
            "oos_window": 2,
            field: True,
        },
    )

    assert response.status_code == 422


def test_walk_forward_insufficient_historical_data():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100, 101, 102],
            "fast_periods": [1],
            "slow_periods": [2],
            "is_window": 2,
            "oos_window": 2,
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Not enough prices for one complete IS/OOS window."
    )


def test_walk_forward_unrankable_causes_coverage_gate_failure():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100] * 20,
            "fast_periods": [1],
            "slow_periods": [2],
            "is_window": 10,
            "oos_window": 5,
            "initial_cash": 10000,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["unrankable_windows"] > 0
    coverage = next(
        gate for gate in body["review"]["gates"]
        if gate["name"] == "oos_coverage"
    )
    assert coverage["passed"] is False
    assert body["review"]["verdict"] == "FAIL"


def test_walk_forward_incomplete_coverage_gate_failure():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100 + (index % 5) for index in range(55)],
            "fast_periods": [2],
            "slow_periods": [5],
            "is_window": 20,
            "oos_window": 30,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["coverage_complete"] is False
    coverage = next(
        gate for gate in body["review"]["gates"]
        if gate["name"] == "oos_coverage"
    )
    assert coverage["passed"] is False


def test_walk_forward_does_not_add_history_run():
    before = client.get("/history").json()["runs"]
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100] * 15,
            "fast_periods": [1],
            "slow_periods": [2],
            "is_window": 10,
            "oos_window": 5,
        },
    )
    after = client.get("/history").json()["runs"]

    assert response.status_code == 200
    assert len(after) == len(before)


def test_walk_forward_json_has_no_infinity_or_nan():
    response = client.post(
        "/walk-forward",
        json={
            "close_prices": [100] * 15,
            "fast_periods": [1],
            "slow_periods": [2],
            "is_window": 10,
            "oos_window": 5,
        },
    )

    assert response.status_code == 200
    assert "Infinity" not in response.text
    assert "NaN" not in response.text


def test_allowed_origins_defaults_to_local_dev_servers(monkeypatch):
    monkeypatch.delenv("STRATEGY_REVIEWER_CORS_ORIGINS", raising=False)

    assert _allowed_origins() == [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]


def test_allowed_origins_parses_configured_list(monkeypatch):
    monkeypatch.setenv(
        "STRATEGY_REVIEWER_CORS_ORIGINS",
        " https://strategy-reviewer.example.com/ , https://www.example.com ,, ",
    )

    assert _allowed_origins() == [
        "https://strategy-reviewer.example.com",
        "https://www.example.com",
    ]
