from collections.abc import Sequence
from math import isfinite


def rsi_reversion_signals(
    close_prices: Sequence[float],
    rsi_period: int = 14,
    oversold: float = 30.0,
    overbought: float = 70.0,
) -> list[int]:
    if rsi_period < 2:
        raise ValueError("RSI period must be at least 2")
    if (
        not isfinite(oversold)
        or not isfinite(overbought)
        or not 0 <= oversold < overbought <= 100
    ):
        raise ValueError("RSI thresholds must satisfy 0 <= oversold < overbought <= 100")
    if any(not isfinite(price) or price <= 0 for price in close_prices):
        raise ValueError("Prices must be positive finite numbers")

    signals = [0] * len(close_prices)
    rsi_values: list[float | None] = [None] * len(close_prices)

    for index in range(rsi_period, len(close_prices)):
        changes = [
            close_prices[offset] - close_prices[offset - 1]
            for offset in range(index - rsi_period + 1, index + 1)
        ]
        average_gain = sum(max(change, 0.0) for change in changes) / rsi_period
        average_loss = sum(max(-change, 0.0) for change in changes) / rsi_period

        if average_loss == 0:
            rsi_values[index] = 50.0 if average_gain == 0 else 100.0
        else:
            relative_strength = average_gain / average_loss
            rsi_values[index] = 100.0 - 100.0 / (1.0 + relative_strength)

        previous_rsi = rsi_values[index - 1]
        current_rsi = rsi_values[index]
        if previous_rsi is None or current_rsi is None:
            continue
        if current_rsi > oversold and previous_rsi <= oversold:
            signals[index] = 1
        elif current_rsi < overbought and previous_rsi >= overbought:
            signals[index] = -1

    return signals
