from collections.abc import Sequence
from math import isfinite, sqrt


def sortino_ratio(
    equity_curve: Sequence[float],
    risk_free_rate: float = 0.0,
) -> float | None:
    if not isfinite(risk_free_rate):
        return None

    equity_values = list(equity_curve)
    if any(not isfinite(value) or value < 0 for value in equity_values):
        return None

    returns = []
    for previous, current in zip(equity_values, equity_values[1:]):
        if previous <= 0:
            return None
        periodic_return = (current - previous) / previous
        if not isfinite(periodic_return):
            return None
        returns.append(periodic_return)

    if len(returns) < 2:
        return None

    downside = [
        periodic_return - risk_free_rate
        for periodic_return in returns
        if periodic_return < risk_free_rate
    ]
    if not downside:
        return None

    downside_deviation = sqrt(sum(value**2 for value in downside) / len(downside))
    if not isfinite(downside_deviation) or downside_deviation == 0:
        return None

    excess_mean = sum(returns) / len(returns) - risk_free_rate
    if not isfinite(excess_mean):
        return None
    ratio = excess_mean / downside_deviation
    return ratio if isfinite(ratio) else None


def risk_of_ruin(
    win_rate: float | None,
    payoff_ratio: float | None,
    risk_per_trade: float,
) -> float | None:
    if win_rate is None or payoff_ratio is None:
        return None
    if not all(isfinite(value) for value in (win_rate, payoff_ratio, risk_per_trade)):
        return None
    if win_rate <= 0 or win_rate >= 1:
        return None
    if payoff_ratio <= 0 or risk_per_trade <= 0 or risk_per_trade >= 1:
        return None

    edge = win_rate * payoff_ratio - (1 - win_rate)
    if not isfinite(edge):
        return None
    if edge <= 0:
        return 1.0

    units = 1.0 / risk_per_trade
    base = (1 - edge) / (1 + edge)
    if not isfinite(units) or not isfinite(base):
        return None
    if base < 0 and not units.is_integer():
        return None

    result = base**units
    if not isfinite(result):
        return None
    return float(min(1.0, max(0.0, result)))


def calculate_metrics(
    trade_pnls: Sequence[float],
    max_drawdown: float | None = None,
    equity_curve: Sequence[float] | None = None,
    risk_free_rate: float = 0.0,
    risk_per_trade: float = 0.01,
) -> dict:
    """Compute deterministic performance metrics from trade PnLs.

    Missing or undefined metrics return None and must never be treated as passing.
    """
    if risk_per_trade < 0:
        raise ValueError("risk_per_trade must not be negative")

    if any(not isfinite(pnl) for pnl in trade_pnls):
        raise ValueError("Trade PnLs must be finite")

    total_trades = len(trade_pnls)
    wins = [pnl for pnl in trade_pnls if pnl > 0]
    losses = [pnl for pnl in trade_pnls if pnl < 0]
    breakeven = [pnl for pnl in trade_pnls if pnl == 0]

    win_count = len(wins)
    loss_count = len(losses)
    breakeven_count = len(breakeven)

    win_rate = win_count / total_trades if total_trades > 0 else None

    avg_win = sum(wins) / win_count if win_count > 0 else None
    avg_loss = sum(losses) / loss_count if loss_count > 0 else None

    payoff_ratio = (
        abs(avg_win / avg_loss)
        if avg_win is not None and avg_loss is not None and avg_loss != 0
        else None
    )

    expectancy = (
        (win_rate * avg_win) + ((1 - win_rate) * avg_loss)
        if win_rate is not None and avg_win is not None and avg_loss is not None
        else None
    )

    breakeven_win_rate = (
        abs(avg_loss) / (avg_win + abs(avg_loss))
        if avg_win is not None and avg_loss is not None and (avg_win + abs(avg_loss)) > 0
        else None
    )

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else (
        float("inf") if gross_profit > 0 else None
    )

    sortino = (
        sortino_ratio(equity_curve, risk_free_rate)
        if equity_curve
        else None
    )
    risk_of_ruin_val = (
        risk_of_ruin(win_rate, payoff_ratio, risk_per_trade)
        if equity_curve
        else None
    )

    return {
        "total_trades": total_trades,
        "wins": win_count,
        "losses": loss_count,
        "breakeven": breakeven_count,
        "win_rate": win_rate,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff_ratio": payoff_ratio,
        "expectancy": expectancy,
        "breakeven_win_rate": breakeven_win_rate,
        "profit_factor": profit_factor,
        "sortino": sortino,
        "risk_of_ruin": risk_of_ruin_val,
        "max_drawdown": max_drawdown,
    }