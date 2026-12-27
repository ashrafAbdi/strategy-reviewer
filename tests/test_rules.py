
import pytest

from app.review.rules import review_strategy


def valid_metrics():
    return {
        "total_trades": 150,
        "expectancy": 25.0,
        "profit_factor": 1.5,
        "max_drawdown": 0.15,
        "risk_of_ruin": 0.03,
        "sortino": 1.0,
    }


def test_strategy_passes_all_review_gates():
    result = review_strategy(valid_metrics())

    assert result["verdict"] == "PASS"
    assert result["passed"] is True
    assert result["passed_count"] == 6


def test_high_win_rate_does_not_override_negative_expectancy():
    metrics = valid_metrics()
    metrics["expectancy"] = -40.0

    result = review_strategy(metrics)

    assert result["verdict"] == "FAIL"
    assert result["checks"]["expectancy"] is False


def test_insufficient_trade_count_fails():
    metrics = valid_metrics()
    metrics["total_trades"] = 99

    result = review_strategy(metrics)

    assert result["verdict"] == "FAIL"


def test_profit_factor_below_threshold_fails():
    metrics = valid_metrics()
    metrics["profit_factor"] = 1.29

    result = review_strategy(metrics)

    assert result["verdict"] == "FAIL"


def test_profit_factor_none_fails_gate():
    metrics = valid_metrics()
    metrics["profit_factor"] = None

    result = review_strategy(metrics)
    profit_factor_gate = next(
        gate for gate in result["gates"] if gate["name"] == "profit_factor"
    )

    assert profit_factor_gate["passed"] is False
    assert profit_factor_gate["detail"] == "profit_factor not computable (no losing trades)"
    assert result["verdict"] == "FAIL"


def test_infinite_profit_factor_fails_gate():
    metrics = valid_metrics()
    metrics["profit_factor"] = float("inf")

    result = review_strategy(metrics)

    assert result["checks"]["profit_factor"] is False
    assert result["verdict"] == "FAIL"


def test_drawdown_above_25_percent_fails():
    metrics = valid_metrics()
    metrics["max_drawdown"] = 0.26

    result = review_strategy(metrics)

    assert result["verdict"] == "FAIL"


def test_risk_of_ruin_at_5_percent_fails():
    metrics = valid_metrics()
    metrics["risk_of_ruin"] = 0.05

    result = review_strategy(metrics)

    assert result["verdict"] == "FAIL"


def test_missing_metric_raises_error():
    metrics = valid_metrics()
    del metrics["expectancy"]

    with pytest.raises(ValueError):
        review_strategy(metrics)


def test_zero_expectancy_fails():
    metrics = valid_metrics()
    metrics["expectancy"] = 0

    result = review_strategy(metrics)

    assert result["verdict"] == "FAIL"


def test_sortino_none_fails_gate():
    metrics = valid_metrics()
    metrics["sortino"] = None

    result = review_strategy(metrics)

    assert result["checks"]["sortino"] is False
    assert result["verdict"] == "FAIL"


def test_non_finite_sortino_fails_gate():
    metrics = valid_metrics()
    metrics["sortino"] = float("inf")

    result = review_strategy(metrics)

    assert result["checks"]["sortino"] is False
    assert result["verdict"] == "FAIL"


def test_sortino_below_threshold_fails():
    metrics = valid_metrics()
    metrics["sortino"] = 0.99

    result = review_strategy(metrics)

    assert result["checks"]["sortino"] is False
    assert result["verdict"] == "FAIL"


def test_sortino_passes_at_or_above_threshold():
    for sortino in (1.0, 1.25):
        metrics = valid_metrics()
        metrics["sortino"] = sortino

        result = review_strategy(metrics)

        assert result["checks"]["sortino"] is True
        assert result["verdict"] == "PASS"


def make_metrics(**overrides):
    metrics = {
        "total_trades": 100,
        "expectancy": 0.01,
        "profit_factor": 1.3,
        "max_drawdown": 0.25,
        "risk_of_ruin": 0.049,
        "sortino": 1.0,
    }
    metrics.update(overrides)
    return metrics


@pytest.mark.parametrize(
    ("field", "pass_value", "fail_value"),
    [
        ("total_trades", 100, 99),
        ("expectancy", 0.01, 0),
        ("expectancy", 0.01, -0.01),
        ("profit_factor", 1.3, 1.29),
        ("max_drawdown", 0.25, 0.251),
        ("risk_of_ruin", 0.049, 0.05),
        ("sortino", 1.0, 0.99),
    ],
)
def test_review_strategy_threshold_boundaries(field, pass_value, fail_value):
    passing_result = review_strategy(make_metrics(**{field: pass_value}))
    failing_result = review_strategy(make_metrics(**{field: fail_value}))

    assert passing_result["passed"] is True
    assert failing_result["passed"] is False
