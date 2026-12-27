
from math import isfinite

import pytest

from app.backtest.metrics import calculate_metrics, risk_of_ruin, sortino_ratio


def test_negative_expectancy_despite_high_win_rate():
    result = calculate_metrics([200] * 7 + [-600] * 3)

    assert result["win_rate"] == pytest.approx(0.7)
    assert result["expectancy"] == pytest.approx(-40.0)


def test_positive_expectancy_with_low_win_rate():
    result = calculate_metrics([400] * 4 + [-100] * 6)

    assert result["win_rate"] == pytest.approx(0.4)
    assert result["payoff_ratio"] == pytest.approx(4.0)
    assert result["expectancy"] == pytest.approx(100.0)


def test_empty_trade_list():
    result = calculate_metrics([])

    assert result["total_trades"] == 0
    assert result["win_rate"] is None
    assert result["expectancy"] is None


def test_all_winning_trades():
    result = calculate_metrics([100, 200, 300])

    assert result["wins"] == 3
    assert result["losses"] == 0
    assert result["avg_win"] == pytest.approx(200)
    assert result["avg_loss"] is None
    assert result["profit_factor"] == float("inf")


def test_all_losing_trades():
    result = calculate_metrics([-100, -200, -300])

    assert result["wins"] == 0
    assert result["losses"] == 3
    assert result["profit_factor"] == pytest.approx(0)


def test_breakeven_trades_are_not_wins_or_losses():
    result = calculate_metrics([100, 0, -100])

    assert result["wins"] == 1
    assert result["losses"] == 1
    assert result["breakeven"] == 1


def test_single_trade():
    result = calculate_metrics([100])

    assert result["total_trades"] == 1
    assert result["wins"] == 1


def test_invalid_negative_risk_is_rejected():
    with pytest.raises(ValueError):
        calculate_metrics([100], risk_per_trade=-1)


def test_non_finite_pnl_is_rejected():
    with pytest.raises(ValueError):
        calculate_metrics([100, float("nan")])


def test_sortino_and_risk_of_ruin_are_not_estimated():
    result = calculate_metrics([100, -50, 75])

    assert result["sortino"] is None
    assert result["risk_of_ruin"] is None


def test_sortino_ratio_basic():
    result = sortino_ratio([100, 110, 99, 110])

    assert isinstance(result, float)
    assert isfinite(result)
    assert result == pytest.approx(10 / 27)


def test_sortino_ratio_no_downside():
    assert sortino_ratio([100, 105, 110]) is None


def test_sortino_ratio_empty():
    assert sortino_ratio([]) is None


def test_risk_of_ruin_certain():
    assert risk_of_ruin(0.4, 1.0, 0.01) == 1.0


def test_risk_of_ruin_missing_inputs():
    assert risk_of_ruin(None, 1.5, 0.01) is None
    assert risk_of_ruin(0.6, None, 0.01) is None


def test_risk_of_ruin_basic():
    result = risk_of_ruin(0.6, 1.5, 0.02)

    assert isinstance(result, float)
    assert 0 <= result <= 1
