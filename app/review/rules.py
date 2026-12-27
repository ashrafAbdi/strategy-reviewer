from collections.abc import Mapping
from math import isfinite


def review_strategy(metrics: Mapping[str, float | int | None]) -> dict:
    """Run six deterministic review gates.

    Missing metrics (None) always fail. They are never treated as passing.
    """
    required_metrics = (
        "total_trades",
        "expectancy",
        "profit_factor",
        "max_drawdown",
        "risk_of_ruin",
    )
    missing = [name for name in required_metrics if name not in metrics]
    if missing:
        raise ValueError(f"Missing required metrics: {', '.join(missing)}")

    gates = []

    def add_gate(name: str, passed: bool, detail: str) -> None:
        gates.append({
            "name": name,
            "passed": passed,
            "detail": detail,
        })

    # Gate 1: Trade count >= 100
    total_trades = metrics.get("total_trades")
    if total_trades is None:
        add_gate("trade_count", False, "trade_count missing")
    else:
        add_gate(
            "trade_count",
            total_trades >= 100,
            f"trade_count={total_trades} (need >=100)",
        )

    # Gate 2: Expectancy > 0
    expectancy = metrics.get("expectancy")
    if expectancy is None:
        add_gate("expectancy", False, "expectancy missing/not computable")
    else:
        add_gate(
            "expectancy",
            expectancy > 0,
            f"expectancy={expectancy} (need >0)",
        )

    # Gate 3: Profit factor >= 1.3
    profit_factor = metrics.get("profit_factor")
    if profit_factor is None or not isfinite(profit_factor):
        add_gate(
            "profit_factor",
            False,
            "profit_factor not computable (no losing trades)",
        )
    else:
        add_gate(
            "profit_factor",
            profit_factor >= 1.3,
            f"profit_factor={profit_factor} (need >=1.3)",
        )

    # Gate 4: Max drawdown <= 25% (0.25)
    max_drawdown = metrics.get("max_drawdown")
    if max_drawdown is None:
        add_gate("max_drawdown", False, "max_drawdown missing")
    else:
        add_gate(
            "max_drawdown",
            max_drawdown <= 0.25,
            f"max_drawdown={max_drawdown} (need <=0.25)",
        )

    # Gate 5: Risk of ruin < 5% (0.05)
    risk_of_ruin = metrics.get("risk_of_ruin")
    if risk_of_ruin is None:
        add_gate("risk_of_ruin", False, "risk_of_ruin missing/not computable")
    else:
        add_gate(
            "risk_of_ruin",
            risk_of_ruin < 0.05,
            f"risk_of_ruin={risk_of_ruin} (need <0.05)",
        )

    # Gate 6: Sortino ratio >= 1.0
    sortino = metrics.get("sortino")
    if sortino is None or not isfinite(sortino):
        add_gate("sortino", False, "sortino not computable")
    else:
        add_gate(
            "sortino",
            sortino >= 1.0,
            f"sortino={sortino} (need >=1.0)",
        )

    passed = all(gate["passed"] for gate in gates)
    checks = {gate["name"]: gate["passed"] for gate in gates}
    verdict = "PASS" if passed else "FAIL"

    return {
        "verdict": verdict,
        "passed": passed,
        "passed_count": sum(checks.values()),
        "checks": checks,
        "gates": gates,
    }