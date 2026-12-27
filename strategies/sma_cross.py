
from collections.abc import Sequence


def generate_signals(
    close_prices: Sequence[float],
    fast_period: int = 10,
    slow_period: int = 30,
) -> list[int]:
    """Generate example moving-average crossover signals.

    Returns:
        1: positive crossover
       -1: negative crossover
        0: no crossover
    """

    if fast_period < 1 or slow_period < 1:
        raise ValueError("Moving-average periods must be positive")

    if fast_period >= slow_period:
        raise ValueError("fast_period must be smaller than slow_period")

    if any(price <= 0 for price in close_prices):
        raise ValueError("Prices must be positive")

    signals = [0] * len(close_prices)

    if len(close_prices) < slow_period + 1:
        return signals

    for index in range(slow_period, len(close_prices)):
        fast_previous = sum(
            close_prices[index - fast_period:index]
        ) / fast_period

        slow_previous = sum(
            close_prices[index - slow_period:index]
        ) / slow_period

        fast_current = sum(
            close_prices[index - fast_period + 1:index + 1]
        ) / fast_period

        slow_current = sum(
            close_prices[index - slow_period + 1:index + 1]
        ) / slow_period

        if fast_previous <= slow_previous and fast_current > slow_current:
            signals[index] = 1

        elif fast_previous >= slow_previous and fast_current < slow_current:
            signals[index] = -1

    return signals
