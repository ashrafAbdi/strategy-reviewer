from collections.abc import Sequence
from math import isfinite


def max_drawdown(equity_curve: Sequence[float]) -> float:
    """Return max drawdown as a positive fraction between 0.0 and 1.0."""
    if not equity_curve:
        return 0.0

    peak = equity_curve[0]
    worst_drawdown = 0.0

    for value in equity_curve:
        if value > peak:
            peak = value
        if peak > 0:
            drawdown = min((peak - value) / peak, 1.0)
            if drawdown > worst_drawdown:
                worst_drawdown = drawdown

    return worst_drawdown


def run_backtest(
    close_prices: Sequence[float],
    signals: Sequence[int],
    initial_cash: float = 10_000.0,
    fee_bps: float = 0.0,
    slippage_bps: float = 0.0,
) -> dict:
    """Run a simple historical simulation using close-price signals.

    Signals:
        1: enter a simulated long position
       -1: exit a simulated long position
        0: do nothing

    A signal is processed at its bar's closing price.
    This simplified engine excludes short positions.
    """

    if len(close_prices) != len(signals):
        raise ValueError("Prices and signals must have the same length")

    if not isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash must be positive and finite")

    if (
        not isfinite(fee_bps)
        or not isfinite(slippage_bps)
        or fee_bps < 0
        or slippage_bps < 0
    ):
        raise ValueError("Costs must be non-negative and finite")

    if fee_bps + slippage_bps >= 10_000:
        raise ValueError("Combined costs must be below 10,000 bps")

    cost_rate = (fee_bps + slippage_bps) / 10_000.0
    if not isfinite(cost_rate):
        raise ValueError("Combined costs must be finite")

    if any(not isfinite(price) or price <= 0 for price in close_prices):
        raise ValueError("All prices must be positive and finite")

    if any(signal not in (-1, 0, 1) for signal in signals):
        raise ValueError("Signals must be -1, 0 or 1")

    cash = initial_cash
    position = None
    trades = []
    equity_curve = []

    for price, signal in zip(close_prices, signals):
        if signal == 1 and position is None:
            position = price * (1 + cost_rate)

        elif signal == -1 and position is not None:
            exit_price = price * (1 - cost_rate)
            pnl = exit_price - position
            trades.append(pnl)
            cash += pnl
            position = None

        unrealized_pnl = price - position if position is not None else 0.0
        equity_curve.append(cash + unrealized_pnl)

    if position is not None and close_prices:
        exit_price = close_prices[-1] * (1 - cost_rate)
        pnl = exit_price - position
        trades.append(pnl)
        cash += pnl
        position = None

    return {
        "initial_cash": initial_cash,
        "final_equity": cash,
        "total_return": (cash - initial_cash) / initial_cash,
        "trade_pnls": trades,
        "total_trades": len(trades),
        "equity_curve": equity_curve,
        "max_drawdown": max_drawdown(equity_curve),
    }