import os
from math import isfinite
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.models import BacktestRequest, BacktestResponse, WalkForwardRequest
from app.backtest.engine import run_backtest
from app.backtest.metrics import calculate_metrics
from app.review.rules import review_strategy
from app.storage import DEFAULT_DB_PATH, hash_prices, init_db, list_runs, save_run
from strategies.breakout import breakout_signals
from strategies.rsi_reversion import rsi_reversion_signals
from strategies.sma_cross import generate_signals as sma_cross_signals
from app.walk_forward.engine import walk_forward_sma
from app.models import ASHRAPHRequest
from app.ashraph.engine import run_ashraph


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db(_database_path())
    yield


app = FastAPI(
    title="Strategy Reviewer API",
    description="Historical strategy backtesting and deterministic review.",
    version="0.1.0",
    lifespan=lifespan,
)

def _allowed_origins() -> list[str]:
    """Browser origins allowed to call the API.

    Defaults to the local Next.js development server. Deployments set
    STRATEGY_REVIEWER_CORS_ORIGINS to a comma-separated list of origins, for
    example "https://strategy-reviewer.example.com".
    """
    configured = os.environ.get("STRATEGY_REVIEWER_CORS_ORIGINS")
    if not configured:
        return ["http://localhost:3000", "http://127.0.0.1:3000"]
    return [
        origin.strip().rstrip("/")
        for origin in configured.split(",")
        if origin.strip()
    ]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)


def _database_path() -> Path:
    configured_path = os.environ.get("STRATEGY_REVIEWER_DB")
    return Path(configured_path) if configured_path else DEFAULT_DB_PATH


def _safe_json_value(value):
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, dict):
        return {key: _safe_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json_value(item) for item in value]
    return value


@app.get("/")
def health_check():
    return {
        "status": "ok",
        "message": "Strategy Reviewer API is running."
    }


@app.post("/backtest", response_model=BacktestResponse)
def create_backtest(request: BacktestRequest):
    try:
        if request.strategy == "sma_cross":
            signals = sma_cross_signals(
                request.close_prices,
                fast_period=request.fast_period,
                slow_period=request.slow_period,
            )
        elif request.strategy == "rsi_reversion":
            signals = rsi_reversion_signals(
                request.close_prices,
                rsi_period=request.rsi_period,
                oversold=request.oversold,
                overbought=request.overbought,
            )
        else:
            signals = breakout_signals(
                request.close_prices,
                lookback=request.lookback,
            )

        result = run_backtest(
            close_prices=request.close_prices,
            signals=signals,
            initial_cash=request.initial_cash,
            fee_bps=request.fee_bps,
            slippage_bps=request.slippage_bps,
        )

        metrics = calculate_metrics(
            trade_pnls=result["trade_pnls"],
            max_drawdown=result["max_drawdown"],
            equity_curve=result["equity_curve"],
            risk_free_rate=request.risk_free_rate,
            risk_per_trade=request.risk_per_trade,
        )
        review = review_strategy({
            **metrics,
            "total_trades": result["total_trades"],
        })

        run = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "strategy": request.strategy,
            "price_count": len(request.close_prices),
            "price_hash": hash_prices(request.close_prices),
            "fast_period": request.fast_period,
            "slow_period": request.slow_period,
            "initial_cash": request.initial_cash,
            "fee_bps": request.fee_bps,
            "slippage_bps": request.slippage_bps,
            "total_trades": result["total_trades"],
            "final_equity": result["final_equity"],
            "verdict": review["verdict"],
            "passed_count": review["passed_count"],
            "total_gates": len(review["gates"]),
            "metrics": metrics,
        }
        save_run(run, _database_path())

        return {
            **result,
            "metrics": metrics,
            "review": review,
        }

    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/walk-forward")
def create_walk_forward(request: WalkForwardRequest):
    try:
        result = walk_forward_sma(
            close_prices=request.close_prices,
            fast_periods=request.fast_periods,
            slow_periods=request.slow_periods,
            is_window=request.is_window,
            oos_window=request.oos_window,
            initial_cash=request.initial_cash,
            fee_bps=request.fee_bps,
            slippage_bps=request.slippage_bps,
            risk_free_rate=request.risk_free_rate,
            risk_per_trade=request.risk_per_trade,
        )

        review = review_strategy({
            **result["metrics"],
            "total_trades": sum(
                window["oos_trade_count"]
                for window in result["windows"]
                if window["status"] == "COMPLETED"
            ),
        })

        coverage_passed = (
            result["unrankable_windows"] == 0
            and result["coverage_complete"]
        )
        if coverage_passed:
            coverage_detail = (
                f"oos_coverage=complete ({result['covered_price_count']}/"
                f"{result['total_price_count']} prices)"
            )
        else:
            coverage_detail = (
                f"oos_coverage=incomplete "
                f"({result['covered_price_count']}/{result['total_price_count']} prices); "
                f"unrankable_windows={result['unrankable_windows']}"
            )

        coverage_gate = {
            "name": "oos_coverage",
            "passed": coverage_passed,
            "detail": coverage_detail,
        }
        review["gates"].append(coverage_gate)
        review["checks"]["oos_coverage"] = coverage_passed
        review["passed_count"] = sum(
            gate["passed"] for gate in review["gates"]
        )
        review["passed"] = all(gate["passed"] for gate in review["gates"])
        review["verdict"] = "PASS" if review["passed"] else "FAIL"

        response = {
            **result,
            "metrics": result["metrics"],
            "review": review,
        }
        return _safe_json_value(response)

    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.post("/ashraph/simulate")
def create_ashraph_simulation(request: ASHRAPHRequest):
    try:
        return run_ashraph(
            candles_1h=request.candles_1h,
            candles_1m=request.candles_1m,
        )
    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail=str(error))


@app.get("/history")
def history(limit: int = 20) -> dict:
    runs = list_runs(limit=min(max(limit, 1), 100), db_path=_database_path())
    return {"runs": runs}