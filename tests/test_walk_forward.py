
from math import isfinite
from typing import Any

import pytest

from app.backtest.engine import run_backtest
from app.backtest.metrics import calculate_metrics
from strategies.sma_cross import generate_signals


def evaluate_sma_candidate(
    close_prices: list[float],
    fast_period: int,
    slow_period: int,
    initial_cash: float,
    fee_bps: float = 0.0,
    slippage_bps: float = 0.0,
) -> dict[str, Any]:
    """Evaluate one SMA parameter pair on in-sample historical prices."""

    if fast_period <= 0 or slow_period <= 0:
        raise ValueError("SMA periods must be positive.")

    if fast_period >= slow_period:
        raise ValueError("fast_period must be smaller than slow_period.")

    signals = generate_signals(
        close_prices,
        fast_period=fast_period,
        slow_period=slow_period,
    )

    result = run_backtest(
        close_prices=close_prices,
        signals=signals,
        initial_cash=initial_cash,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
    )

    metrics = calculate_metrics(
        trade_pnls=result["trade_pnls"],
        max_drawdown=result["max_drawdown"],
        equity_curve=result["equity_curve"],
    )

    return {
        "fast_period": fast_period,
        "slow_period": slow_period,
        "metrics": metrics,
    }


def rank_sma_candidates(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Rank eligible candidates using:
    1. Highest profit factor.
    2. Highest expectancy.
    3. Smaller fast period.
    4. Smaller slow period.

    Candidates require at least one trade, a computable profit
    factor, and finite expectancy.

    Positive infinite profit factor is eligible and ranks highest.
    """

    eligible = []

    for candidate in candidates:
        metrics = candidate.get("metrics", {})

        total_trades = metrics.get("total_trades")
        profit_factor = metrics.get("profit_factor")
        expectancy = metrics.get("expectancy")

        if (
            not isinstance(total_trades, (int, float))
            or isinstance(total_trades, bool)
            or total_trades < 1
        ):
            continue

        if (
            not isinstance(expectancy, (int, float))
            or isinstance(expectancy, bool)
            or not isfinite(expectancy)
        ):
            continue

        if (
            not isinstance(profit_factor, (int, float))
            or isinstance(profit_factor, bool)
        ):
            continue

        if profit_factor != float("inf"):
            if not isfinite(profit_factor) or profit_factor < 0:
                continue

        eligible.append(candidate)

    return sorted(
        eligible,
        key=lambda candidate: (
            -candidate["metrics"]["profit_factor"],
            -candidate["metrics"]["expectancy"],
            candidate["fast_period"],
            candidate["slow_period"],
        ),
    )


def test_walk_forward_preserves_flat_oos_observations(monkeypatch):
    import app.walk_forward.engine as engine

    candidate = {
        "fast_period": 1,
        "slow_period": 2,
        "metrics": {
            "total_trades": 1,
            "profit_factor": 1.5,
            "expectancy": 1.0,
        },
    }

    monkeypatch.setattr(
        engine,
        "evaluate_sma_candidate",
        lambda **kwargs: candidate,
    )
    monkeypatch.setattr(
        engine,
        "rank_sma_candidates",
        lambda candidates: [candidate],
    )
    monkeypatch.setattr(engine, "generate_signals", lambda *args, **kwargs: [0] * len(args[0]))

    observed_initial_cash = []

    def flat_backtest(*, close_prices, signals, initial_cash, **kwargs):
        observed_initial_cash.append(initial_cash)
        return {
            "initial_cash": initial_cash,
            "final_equity": initial_cash,
            "total_return": 0.0,
            "trade_pnls": [],
            "total_trades": 0,
            "equity_curve": [initial_cash] * len(close_prices),
            "max_drawdown": 0.0,
        }

    monkeypatch.setattr(engine, "run_backtest", flat_backtest)

    result = engine.walk_forward_sma(
        close_prices=[100.0] * 20,
        fast_periods=[1],
        slow_periods=[2],
        is_window=10,
        oos_window=5,
        initial_cash=10000.0,
    )

    assert len(result["equity_curve"]) == 10
    assert result["equity_curve"].count(10000.0) == 10
    assert observed_initial_cash == [10000.0, 10000.0]


def test_walk_forward_chains_initial_cash_for_is_selection(monkeypatch):
    import app.walk_forward.engine as engine

    candidate = {
        "fast_period": 1,
        "slow_period": 2,
        "metrics": {
            "total_trades": 1,
            "profit_factor": 1.5,
            "expectancy": 1.0,
        },
    }
    is_initial_cash = []

    def evaluate_candidate(**kwargs):
        is_initial_cash.append(kwargs["initial_cash"])
        return candidate

    monkeypatch.setattr(engine, "evaluate_sma_candidate", evaluate_candidate)
    monkeypatch.setattr(
        engine,
        "rank_sma_candidates",
        lambda candidates: [candidate],
    )
    monkeypatch.setattr(engine, "generate_signals", lambda *args, **kwargs: [0] * len(args[0]))

    def increasing_backtest(*, close_prices, signals, initial_cash, **kwargs):
        final_equity = initial_cash + 1.0
        equity_curve = [initial_cash] * (len(close_prices) - 1) + [final_equity]
        return {
            "initial_cash": initial_cash,
            "final_equity": final_equity,
            "total_return": 1.0 / initial_cash,
            "trade_pnls": [1.0],
            "total_trades": 1,
            "equity_curve": equity_curve,
            "max_drawdown": 0.0,
        }

    monkeypatch.setattr(engine, "run_backtest", increasing_backtest)

    engine.walk_forward_sma(
        close_prices=[100.0] * 20,
        fast_periods=[1],
        slow_periods=[2],
        is_window=10,
        oos_window=5,
        initial_cash=10000.0,
    )

    assert is_initial_cash == [10000.0, 10001.0]


def test_walk_forward_appends_distinct_liquidation_equity(monkeypatch):
    import app.walk_forward.engine as engine

    candidate = {
        "fast_period": 1,
        "slow_period": 2,
        "metrics": {
            "total_trades": 1,
            "profit_factor": 1.5,
            "expectancy": 1.0,
        },
    }

    monkeypatch.setattr(
        engine,
        "evaluate_sma_candidate",
        lambda **kwargs: candidate,
    )
    monkeypatch.setattr(
        engine,
        "rank_sma_candidates",
        lambda candidates: [candidate],
    )
    monkeypatch.setattr(
        engine,
        "generate_signals",
        lambda prices, **kwargs: [0] * (len(prices) - 2) + [1, 0],
    )

    result = engine.walk_forward_sma(
        close_prices=[100.0, 110.0] * 6,
        fast_periods=[1],
        slow_periods=[2],
        is_window=10,
        oos_window=2,
        initial_cash=10000.0,
        fee_bps=50,
        slippage_bps=50,
    )

    assert result["final_equity"] == pytest.approx(10007.9)
    assert result["equity_curve"][-2:] == pytest.approx(
        [10009.0, 10007.9]
    )
    assert result["equity_curve"][-1] == pytest.approx(
        result["final_equity"]
    )


def test_walk_forward_does_not_append_duplicate_final_equity(monkeypatch):
    import app.walk_forward.engine as engine

    candidate = {
        "fast_period": 1,
        "slow_period": 2,
        "metrics": {
            "total_trades": 1,
            "profit_factor": 1.5,
            "expectancy": 1.0,
        },
    }

    monkeypatch.setattr(
        engine,
        "evaluate_sma_candidate",
        lambda **kwargs: candidate,
    )
    monkeypatch.setattr(
        engine,
        "rank_sma_candidates",
        lambda candidates: [candidate],
    )
    monkeypatch.setattr(
        engine,
        "generate_signals",
        lambda *args, **kwargs: [0] * len(args[0]),
    )

    def matching_final_backtest(*, close_prices, signals, initial_cash, **kwargs):
        return {
            "initial_cash": initial_cash,
            "final_equity": initial_cash,
            "total_return": 0.0,
            "trade_pnls": [],
            "total_trades": 0,
            "equity_curve": [initial_cash] * len(close_prices),
            "max_drawdown": 0.0,
        }

    monkeypatch.setattr(
        engine,
        "run_backtest",
        matching_final_backtest,
    )

    result = engine.walk_forward_sma(
        close_prices=[100.0] * 20,
        fast_periods=[1],
        slow_periods=[2],
        is_window=10,
        oos_window=5,
        initial_cash=10000.0,
    )

    assert len(result["equity_curve"]) == 10
    assert result["equity_curve"][-1] == 10000.0


def test_walk_forward_no_duplicate_shared_boundary(monkeypatch):
    import app.walk_forward.engine as engine

    candidate = {
        "fast_period": 1,
        "slow_period": 2,
        "metrics": {
            "total_trades": 1,
            "profit_factor": 1.5,
            "expectancy": 1.0,
        },
    }

    monkeypatch.setattr(
        engine,
        "evaluate_sma_candidate",
        lambda **kwargs: candidate,
    )
    monkeypatch.setattr(
        engine,
        "rank_sma_candidates",
        lambda candidates: [candidate],
    )
    monkeypatch.setattr(
        engine,
        "generate_signals",
        lambda *args, **kwargs: [0] * len(args[0]),
    )

    def constant_backtest(*, close_prices, signals, initial_cash, **kwargs):
        return {
            "initial_cash": initial_cash,
            "final_equity": initial_cash,
            "total_return": 0.0,
            "trade_pnls": [],
            "total_trades": 0,
            "equity_curve": [initial_cash] * len(close_prices),
            "max_drawdown": 0.0,
        }

    monkeypatch.setattr(engine, "run_backtest", constant_backtest)

    result = engine.walk_forward_sma(
        close_prices=[100.0] * 20,
        fast_periods=[1],
        slow_periods=[2],
        is_window=10,
        oos_window=5,
        initial_cash=10000.0,
    )

    assert len(result["equity_curve"]) == 10
