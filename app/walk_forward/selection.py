
from math import isfinite
from typing import Any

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
    """Rank eligible candidates using PF, expectancy, then SMA periods.

    Candidates need at least one trade, a computable profit factor,
    and a finite expectancy.

    Positive infinite profit factor is eligible and ranks highest.
    """

    eligible = []

    for candidate in candidates:
        metrics = candidate.get("metrics", {})

        total_trades = metrics.get("total_trades")
        profit_factor = metrics.get("profit_factor")
        expectancy = metrics.get("expectancy")

        if isinstance(total_trades, bool) or not isinstance(total_trades, (int, float)) or total_trades < 1:
            continue

        if isinstance(expectancy, bool) or not isinstance(expectancy, (int, float)) or not isfinite(expectancy):
            continue

        if isinstance(profit_factor, bool) or not isinstance(profit_factor, (int, float)):
            continue

        if profit_factor != float("inf") and (
            not isfinite(profit_factor) or profit_factor < 0
        ):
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
