
import pytest

from app.backtest.engine import run_backtest


def test_profitable_simulated_trade():
    result = run_backtest(
        close_prices=[100, 110],
        signals=[1, -1],
    )

    assert result["total_trades"] == 1
    assert result["trade_pnls"] == [10]
    assert result["final_equity"] == pytest.approx(10010)


def test_losing_simulated_trade():
    result = run_backtest(
        close_prices=[100, 90],
        signals=[1, -1],
    )

    assert result["trade_pnls"] == [-10]
    assert result["final_equity"] == pytest.approx(9990)


def test_no_signals_produces_no_trades():
    result = run_backtest(
        close_prices=[100, 105, 110],
        signals=[0, 0, 0],
    )

    assert result["total_trades"] == 0
    assert result["final_equity"] == pytest.approx(10000)


def test_open_position_is_closed_at_final_price():
    result = run_backtest(
        close_prices=[100, 105, 110],
        signals=[1, 0, 0],
    )

    assert result["total_trades"] == 1
    assert result["trade_pnls"] == [10]
    assert result["final_equity"] == pytest.approx(10010)


def test_multiple_simulated_trades():
    result = run_backtest(
        close_prices=[100, 110, 120, 115],
        signals=[1, -1, 1, -1],
    )

    assert result["total_trades"] == 2
    assert result["trade_pnls"] == [10, -5]
    assert result["final_equity"] == pytest.approx(10005)


def test_price_and_signal_lengths_must_match():
    with pytest.raises(ValueError):
        run_backtest([100, 110], [1])


def test_invalid_initial_cash_is_rejected():
    with pytest.raises(ValueError):
        run_backtest([100], [0], initial_cash=0)


def test_invalid_signal_is_rejected():
    with pytest.raises(ValueError):
        run_backtest([100], [2])


def test_invalid_price_is_rejected():
    with pytest.raises(ValueError):
        run_backtest([100, 0], [1, -1])


def test_costs_reduce_equity():
    arguments = {
        "close_prices": [100, 110],
        "signals": [1, -1],
    }

    without_costs = run_backtest(**arguments)
    with_costs = run_backtest(**arguments, fee_bps=10)

    assert with_costs["final_equity"] < without_costs["final_equity"]


def test_costs_zero_matches_original():
    arguments = {
        "close_prices": [100, 110, 105],
        "signals": [1, -1, 1],
    }

    assert run_backtest(**arguments, fee_bps=0, slippage_bps=0) == run_backtest(**arguments)


def test_costs_validation():
    with pytest.raises(ValueError):
        run_backtest([100, 110], [1, -1], fee_bps=-1)
    with pytest.raises(ValueError):
        run_backtest([100, 110], [1, -1], slippage_bps=-1)
    with pytest.raises(ValueError, match="Combined costs must be below 10,000 bps"):
        run_backtest([100, 110], [1, -1], fee_bps=5000, slippage_bps=5000)
