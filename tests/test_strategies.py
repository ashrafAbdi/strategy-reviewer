import pytest

from strategies.breakout import breakout_signals
from strategies.rsi_reversion import rsi_reversion_signals
from strategies.sma_cross import generate_signals as sma_cross_signals


@pytest.mark.parametrize(
    ("strategy", "prices"),
    [
        (rsi_reversion_signals, [100, 90, 80, 90, 100, 110, 100, 90, 80, 90]),
        (breakout_signals, [3, 2, 4, 1, 5, 2, 6, 1]),
    ],
)
def test_strategies_return_valid_signals(strategy, prices):
    signals = strategy(prices)

    assert isinstance(signals, list)
    assert len(signals) == len(prices)
    assert set(signals) <= {-1, 0, 1}


def test_rsi_reversion_short_input_returns_zeros():
    assert rsi_reversion_signals([100, 99, 98], rsi_period=3) == [0, 0, 0]


def test_breakout_short_input_returns_zeros():
    assert breakout_signals([100, 101], lookback=2) == [0, 0]


def test_rsi_reversion_emits_entry_and_exit_on_crossings():
    prices = [100, 90, 80, 90, 100, 110, 100, 90, 80, 90]

    signals = rsi_reversion_signals(prices, rsi_period=2)

    assert signals[3] == 1
    assert signals[6] == -1


def test_breakout_emits_entry_and_exit_on_range_breaks():
    signals = breakout_signals([3, 2, 4, 1], lookback=2)

    assert signals[2] == 1
    assert signals[3] == -1


def test_sma_cross_fast_period_one_returns_same_length_signals():
    prices = [1, 2, 3, 4, 5, 4, 3]

    signals = sma_cross_signals(prices, fast_period=1, slow_period=3)

    assert len(signals) == len(prices)
    assert set(signals) <= {-1, 0, 1}


def test_sma_cross_smallest_valid_period_gap_returns_same_length_signals():
    prices = [1, 2, 3, 4, 5, 4, 3]

    signals = sma_cross_signals(prices, fast_period=2, slow_period=3)

    assert len(signals) == len(prices)
    assert set(signals) <= {-1, 0, 1}


def test_sma_cross_prices_equal_to_slow_period_return_holds():
    prices = [1, 2, 3]

    assert sma_cross_signals(prices, fast_period=1, slow_period=3) == [0, 0, 0]


def test_sma_cross_prices_shorter_than_slow_period_return_holds():
    prices = [1, 2]

    assert sma_cross_signals(prices, fast_period=1, slow_period=3) == [0, 0]


def test_rsi_reversion_prices_shorter_than_period_return_holds():
    prices = [100, 99]

    assert rsi_reversion_signals(prices, rsi_period=3) == [0, 0]


def test_rsi_reversion_monotonically_decreasing_prices_do_not_cross_oversold():
    prices = [10, 9, 8, 7, 6, 5]

    signals = rsi_reversion_signals(
        prices,
        rsi_period=2,
        oversold=30,
    )

    assert signals == [0] * len(prices)


def test_rsi_reversion_monotonically_increasing_prices_do_not_cross_overbought():
    prices = [5, 6, 7, 8, 9, 10]

    signals = rsi_reversion_signals(
        prices,
        rsi_period=2,
        overbought=70,
    )

    assert signals == [0] * len(prices)


def test_rsi_reversion_extreme_thresholds_return_crossing_signals():
    prices = [100, 90, 80, 90, 100, 110, 100, 90, 80, 90]

    signals = rsi_reversion_signals(
        prices,
        rsi_period=2,
        oversold=0,
        overbought=100,
    )

    assert signals == [0, 0, 0, 1, 0, 0, -1, 0, 0, 1]


def test_breakout_lookback_one_is_rejected():
    with pytest.raises(ValueError, match="Lookback must be at least 2"):
        breakout_signals([1, 2, 3], lookback=1)


def test_breakout_lookback_greater_than_prices_returns_holds():
    prices = [1, 2, 3]

    assert breakout_signals(prices, lookback=4) == [0, 0, 0]


def test_breakout_monotonically_increasing_prices_emit_entries():
    prices = [1, 2, 3, 4, 5]

    signals = breakout_signals(prices, lookback=2)

    assert signals == [0, 0, 1, 1, 1]


def test_breakout_monotonically_decreasing_prices_emit_no_entries():
    prices = [5, 4, 3, 2, 1]

    signals = breakout_signals(prices, lookback=2)

    assert signals == [0, 0, -1, -1, -1]
    assert 1 not in signals
