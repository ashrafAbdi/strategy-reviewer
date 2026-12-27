
from math import isfinite
from typing import Any

from app.backtest.engine import run_backtest
from app.backtest.engine import max_drawdown
from app.backtest.metrics import calculate_metrics
from app.walk_forward.selection import (
    evaluate_sma_candidate,
    rank_sma_candidates,
)
from strategies.sma_cross import generate_signals


def walk_forward_sma(
    close_prices: list[float],
    fast_periods: list[int],
    slow_periods: list[int],
    is_window: int,
    oos_window: int,
    initial_cash: float = 10_000.0,
    fee_bps: float = 0.0,
    slippage_bps: float = 0.0,
    risk_free_rate: float = 0.0,
    risk_per_trade: float = 0.01,
) -> dict[str, Any]:
    """Run rolling SMA walk-forward analysis on historical closing prices.

    Aggregate equity curves preserve every OOS bar observation. The first
    observation is omitted only when it duplicates the previous window's shared
    starting equity; unchanged observations within an OOS segment are retained.
    Open positions are liquidated at the segment endpoint using the existing
    backtest engine convention.
    """

    # Validate input data.
    if not isinstance(close_prices, list) or not close_prices:
        raise ValueError("close_prices must be a non-empty list.")

    for price in close_prices:
        if (
            not isinstance(price, (int, float))
            or isinstance(price, bool)
            or not isfinite(price)
            or price <= 0
        ):
            raise ValueError("All closing prices must be positive and finite.")

    if not isinstance(is_window, int) or isinstance(is_window, bool) or is_window <= 0:
        raise ValueError("is_window must be a positive integer.")

    if not isinstance(oos_window, int) or isinstance(oos_window, bool) or oos_window <= 0:
        raise ValueError("oos_window must be a positive integer.")

    if not isinstance(fast_periods, list) or not fast_periods:
        raise ValueError("fast_periods must be a non-empty list.")

    if not isinstance(slow_periods, list) or not slow_periods:
        raise ValueError("slow_periods must be a non-empty list.")

    for period in fast_periods + slow_periods:
        if not isinstance(period, int) or isinstance(period, bool) or period <= 0:
            raise ValueError("All SMA periods must be positive integers.")

    candidates_config = [
        (fast, slow)
        for fast in sorted(set(fast_periods))
        for slow in sorted(set(slow_periods))
        if fast < slow
    ]

    if not candidates_config:
        raise ValueError("At least one valid fast/slow SMA pair is required.")

    if not isinstance(initial_cash, (int, float)) or isinstance(initial_cash, bool) or not isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash must be positive and finite.")

    if not isinstance(fee_bps, (int, float)) or isinstance(fee_bps, bool) or not isfinite(fee_bps) or fee_bps < 0:
        raise ValueError("fee_bps must be non-negative and finite.")

    if not isinstance(slippage_bps, (int, float)) or isinstance(slippage_bps, bool) or not isfinite(slippage_bps) or slippage_bps < 0:
        raise ValueError("slippage_bps must be non-negative and finite.")

    if fee_bps + slippage_bps >= 10_000:
        raise ValueError("Combined costs must be below 10,000 bps.")

    if not isinstance(risk_free_rate, (int, float)) or isinstance(risk_free_rate, bool) or not isfinite(risk_free_rate):
        raise ValueError("risk_free_rate must be a finite number.")

    if not isinstance(risk_per_trade, (int, float)) or isinstance(risk_per_trade, bool) or not isfinite(risk_per_trade) or risk_per_trade < 0:
        raise ValueError("risk_per_trade must be non-negative and finite.")

    if len(close_prices) < is_window + oos_window:
        raise ValueError("Not enough prices for one complete IS/OOS window.")

    # Rolling windows: each OOS segment is evaluated exactly once.
    windows = []
    all_oos_trade_pnls = []
    aggregate_equity_curve = [float(initial_cash)]
    current_equity = float(initial_cash)
    covered_oos_end = 0
    previous_window_completed = False

    start = 0
    window_number = 1

    while start + is_window + oos_window <= len(close_prices):
        is_start = start
        is_end = start + is_window
        oos_start = is_end
        oos_end = oos_start + oos_window

        is_prices = close_prices[is_start:is_end]
        oos_prices = close_prices[oos_start:oos_end]

        evaluated_candidates = []

        for fast, slow in candidates_config:
            candidate = evaluate_sma_candidate(
                close_prices=is_prices,
                fast_period=fast,
                slow_period=slow,
                initial_cash=float(current_equity),
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
            )
            evaluated_candidates.append(candidate)

        ranked_candidates = rank_sma_candidates(evaluated_candidates)

        if not ranked_candidates:
            windows.append(
                {
                    "window": window_number,
                    "status": "UNRANKABLE",
                    "is_start": is_start,
                    "is_end": is_end,
                    "oos_start": oos_start,
                    "oos_end": oos_end,
                    "selected_parameters": None,
                    "oos_trade_count": 0,
                    "starting_equity": current_equity,
                    "ending_equity": current_equity,
                }
            )
            # No fabricated OOS trades or equity observations for this window.
            previous_window_completed = False

        else:
            selected = ranked_candidates[0]
            fast = selected["fast_period"]
            slow = selected["slow_period"]

            # Use all historical IS prices as warm-up, but run the backtest
            # only on OOS prices so IS trades cannot enter aggregate OOS metrics.
            signal_prices = is_prices + oos_prices

            combined_signals = generate_signals(
                signal_prices,
                fast_period=fast,
                slow_period=slow,
            )

            oos_signals = combined_signals[len(is_prices):]

            oos_result = run_backtest(
                close_prices=oos_prices,
                signals=oos_signals,
                initial_cash=current_equity,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
            )

            all_oos_trade_pnls.extend(oos_result["trade_pnls"])

            for index, equity in enumerate(oos_result["equity_curve"]):
                if (
                    previous_window_completed
                    and index == 0
                    and equity == aggregate_equity_curve[-1]
                ):
                    continue
                aggregate_equity_curve.append(float(equity))

            current_equity = float(oos_result["final_equity"])
            if current_equity != aggregate_equity_curve[-1]:
                aggregate_equity_curve.append(current_equity)
            previous_window_completed = True

            windows.append(
                {
                    "window": window_number,
                    "status": "COMPLETED",
                    "is_start": is_start,
                    "is_end": is_end,
                    "oos_start": oos_start,
                    "oos_end": oos_end,
                    "selected_parameters": {
                        "fast_period": fast,
                        "slow_period": slow,
                    },
                    "in_sample_metrics": selected["metrics"],
                    "oos_trade_count": oos_result["total_trades"],
                    "oos_trade_pnls": oos_result["trade_pnls"],
                    "starting_equity": oos_result["initial_cash"],
                    "ending_equity": current_equity,
                }
            )

        covered_oos_end = oos_end
        window_number += 1
        start += oos_window

    coverage_complete = covered_oos_end == len(close_prices)

    # Aggregate performance across OOS trades only.
    aggregate_drawdown = max_drawdown(aggregate_equity_curve)

    aggregate_metrics = calculate_metrics(
        trade_pnls=all_oos_trade_pnls,
        max_drawdown=aggregate_drawdown,
        equity_curve=aggregate_equity_curve,
        risk_free_rate=risk_free_rate,
        risk_per_trade=risk_per_trade,
    )

    return {
        "initial_cash": float(initial_cash),
        "final_equity": current_equity,
        "total_return": (current_equity - initial_cash) / initial_cash,
        "windows": windows,
        "window_count": len(windows),
        "completed_windows": sum(
            window["status"] == "COMPLETED" for window in windows
        ),
        "unrankable_windows": sum(
            window["status"] == "UNRANKABLE" for window in windows
        ),
        "coverage_complete": coverage_complete,
        "covered_price_count": covered_oos_end,
        "total_price_count": len(close_prices),
        "oos_trade_pnls": all_oos_trade_pnls,
        "equity_curve": aggregate_equity_curve,
        "metrics": aggregate_metrics,
    }
