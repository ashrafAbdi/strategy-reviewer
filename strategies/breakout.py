from collections.abc import Sequence
from math import isfinite


def breakout_signals(
    close_prices: Sequence[float],
    lookback: int = 20,
) -> list[int]:
    if lookback < 2:
        raise ValueError("Lookback must be at least 2")
    if any(not isfinite(price) or price <= 0 for price in close_prices):
        raise ValueError("Prices must be positive finite numbers")

    signals = [0] * len(close_prices)
    for index in range(lookback, len(close_prices)):
        previous_prices = close_prices[index - lookback:index]
        if close_prices[index] > max(previous_prices):
            signals[index] = 1
        elif close_prices[index] < min(previous_prices):
            signals[index] = -1

    return signals
