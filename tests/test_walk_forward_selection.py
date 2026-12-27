
import math

from app.walk_forward.selection import rank_sma_candidates


def make_candidate(fast, slow, profit_factor, expectancy, trades=10):
    return {
        "fast_period": fast,
        "slow_period": slow,
        "metrics": {
            "total_trades": trades,
            "profit_factor": profit_factor,
            "expectancy": expectancy,
        },
    }


def test_higher_profit_factor_ranks_first():
    candidates = [
        make_candidate(10, 30, 1.5, 2.0),
        make_candidate(5, 20, 2.0, 1.0),
    ]
    ranked = rank_sma_candidates(candidates)
    assert ranked[0]["fast_period"] == 5


def test_infinite_profit_factor_ranks_first():
    candidates = [
        make_candidate(5, 20, 2.0, 1.0),
        make_candidate(10, 30, float("inf"), 0.5),
    ]
    ranked = rank_sma_candidates(candidates)
    assert math.isinf(ranked[0]["metrics"]["profit_factor"])


def test_expectancy_breaks_profit_factor_tie():
    candidates = [
        make_candidate(5, 20, 2.0, 1.0),
        make_candidate(10, 30, 2.0, 3.0),
    ]
    ranked = rank_sma_candidates(candidates)
    assert ranked[0]["metrics"]["expectancy"] == 3.0


def test_smaller_periods_break_complete_ties():
    candidates = [
        make_candidate(10, 30, 2.0, 3.0),
        make_candidate(5, 20, 2.0, 3.0),
    ]
    ranked = rank_sma_candidates(candidates)
    assert ranked[0]["fast_period"] == 5


def test_candidates_without_trades_are_excluded():
    candidates = [
        make_candidate(5, 20, 2.0, 1.0, trades=0),
        make_candidate(10, 30, 1.5, 0.5),
    ]
    ranked = rank_sma_candidates(candidates)
    assert len(ranked) == 1
    assert ranked[0]["fast_period"] == 10


def test_candidates_with_missing_metrics_are_excluded():
    candidates = [
        {
            "fast_period": 5,
            "slow_period": 20,
            "metrics": {
                "total_trades": 10,
                "profit_factor": None,
                "expectancy": 1.0,
            },
        }
    ]
    assert rank_sma_candidates(candidates) == []


def test_candidates_with_non_finite_expectancy_are_excluded():
    candidates = [
        make_candidate(5, 20, 2.0, float("nan")),
    ]
    assert rank_sma_candidates(candidates) == []
