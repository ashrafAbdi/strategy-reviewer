# Strategy Reviewer

Strategy Reviewer runs historical trading-strategy backtests and evaluates the
results with deterministic review gates. The backend is a FastAPI application;
the browser interface is a Next.js application.

## Project structure

- `app/main.py` — FastAPI routes, strategy dispatch, review orchestration, and
  run-history persistence.
- `app/models.py` — Pydantic request/response models and input validation.
- `app/storage.py` — SQLite schema, run persistence, price hashing, and history
  queries.
- `app/backtest/engine.py` — long-only simulation using close-price signals,
  including fees and slippage.
- `app/backtest/metrics.py` — trade, drawdown, Sortino, and risk-of-ruin metrics.
- `app/review/rules.py` — the six deterministic performance review gates.
- `app/walk_forward/engine.py` — rolling SMA parameter selection and
  out-of-sample (OOS) backtesting.
- `app/ashraph/engine.py` — timestamp-aware ASHRAPH simulation using 1-hour and
  1-minute OHLCV candles.
- `app/market_data/` — CSV candle loading, timestamp handling, validation, and
  resampling utilities.
- `strategies/` — SMA crossover, RSI reversion, and breakout signal generators.
- `frontend/app/page.tsx` — strategy and price input, CSV upload, backtest and
  walk-forward controls, metrics, review gates, and recent history.
- `tests/` — backend API, engine, strategy, market-data, metrics, review, storage,
  and walk-forward tests.

## Backend API

Run the API on `127.0.0.1:8000`. Backtest requests accept positive finite close
prices (2–10,000 values). Values described below are JSON fields.

### `GET /`

Health check. Returns `status` and a descriptive `message`.

### `POST /backtest`

Request: `BacktestRequest`, containing `close_prices`, `strategy`, strategy
parameters, and risk/cost settings. The response has `initial_cash`,
`final_equity`, `total_return`, `total_trades`, `trade_pnls`, `equity_curve`,
`metrics`, and `review`. Metrics include trade statistics, expectancy, profit
factor, Sortino, risk of ruin, and max drawdown. Review includes a verdict,
pass status/count, checks, and gate details. Successful runs are saved to SQLite.

### `POST /walk-forward`

Request: `close_prices`, `fast_periods`, `slow_periods`, `is_window`,
`oos_window`, and optional cash, risk, and transaction-cost settings. The
response includes aggregate equity and OOS metrics, window results and counts,
coverage fields, and a review with the six performance gates plus OOS coverage.
Windows report their status, date/index ranges, selected parameters when
rankable, OOS trade count, and starting/ending equity.

### `POST /ashraph/simulate`

Request: `candles_1h` and `candles_1m` arrays. Each candle has a timezone-aware
`timestamp` and `open`, `high`, `low`, and `close`; `volume` (default `0`) and
`is_closed` (default `true`) are optional. The response reports confirmations,
liquidity events, entries, completed/ambiguous/unresolved trades, rejected
setups, summary counts, and data-quality gaps or incomplete candles.

### `GET /history?limit=N`

Returns `{"runs": [...]}` with recent run records, newest first. The route clamps
`limit` to the range 1–100. Each record includes its ID, timestamp, strategy,
price count/hash, parameters and costs, trade count, final equity, and review
verdict/counts. Stored metric JSON is not included in this response.

## Supported backtest strategies

`BacktestRequest.strategy` accepts `sma_cross` (default), `rsi_reversion`, or
`breakout`.

- **SMA crossover:** `fast_period` (default `10`) and `slow_period` (default
  `30`); for this strategy the fast period must be smaller than the slow period.
- **RSI reversion:** `rsi_period` (default `14`), `oversold` (default `30`), and
  `overbought` (default `70`); thresholds must satisfy
  `0 <= oversold < overbought <= 100`.
- **Breakout:** `lookback` (default `20`, minimum `2`).

Common request settings include `initial_cash` (default `10000`),
`risk_free_rate` (default `0`), `risk_per_trade` (default `0.01`), and
`fee_bps`/`slippage_bps` (default `0` each).

## Review gates

The deterministic review in `app/review/rules.py` passes only when all six gates
pass. Missing or uncomputable metrics fail their gate.

| Gate name | Requirement |
| --- | --- |
| `trade_count` | `total_trades >= 100` |
| `expectancy` | `expectancy > 0` |
| `profit_factor` | `profit_factor >= 1.3` |
| `max_drawdown` | `max_drawdown <= 0.25` |
| `risk_of_ruin` | `risk_of_ruin < 0.05` |
| `sortino` | `sortino >= 1.0` |

Drawdown and risk of ruin are fractions. Walk-forward review adds the
`oos_coverage` gate, which passes only when coverage is complete and there are no
unrankable windows.

## Setup and run

### Backend

Install the pinned backend and test dependencies from `requirements.txt`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

### Docker

`docker compose up -d --build` runs the API, the frontend, and a Caddy reverse
proxy that serves both on one HTTPS domain. See `DEPLOY.md` for the required
`DOMAIN` and `ACME_EMAIL` variables and the full deployment walkthrough.

The frontend calls the backend at `NEXT_PUBLIC_API_BASE_URL`, falling back to
`http://127.0.0.1:8000` when it is unset. Copy `frontend/.env.example` to
`frontend/.env.local` and set `NEXT_PUBLIC_API_BASE_URL` to the public backend URL
when the two services are not on the same host. This value is inlined at build
time, so rebuild after changing it. In `frontend/`, run `npm run build` for a
production build or `npm run lint` for ESLint.

## Testing

Run the backend tests from the project root:

```bash
source .venv/bin/activate
pytest
```

Test files:

- `tests/test_api.py` — API routes, request validation, and history behavior.
- `tests/test_ashraph.py` — ASHRAPH confirmations, sweeps, trades, and API data
  quality.
- `tests/test_engine.py` — backtest positions, PnL, costs, and input validation.
- `tests/test_market_data.py` — CSV candles, timestamps, OHLCV validation, and
  resampling.
- `tests/test_metrics.py` — performance metric calculations and edge cases.
- `tests/test_rules.py` — deterministic review gates and their boundaries.
- `tests/test_storage.py` — price hashes and SQLite schema, persistence, and
  history behavior.
- `tests/test_strategies.py` — signal generation for the three backtest
  strategies.
- `tests/test_walk_forward.py` — rolling OOS windows and aggregate equity.
- `tests/test_walk_forward_selection.py` — ranking and filtering SMA candidates.

## Environment variables

`STRATEGY_REVIEWER_DB` optionally sets the SQLite database path. If unset, the
application uses `strategy_reviewer.db` in the project root.

`STRATEGY_REVIEWER_CORS_ORIGINS` optionally sets the browser origins allowed to
call the API, as a comma-separated list. It defaults to
`http://localhost:3000,http://127.0.0.1:3000`. A deployment must list its public
frontend origin, for example `https://strategy-reviewer.example.com`.

`NEXT_PUBLIC_API_BASE_URL` sets the backend URL the browser calls. It defaults to
`http://127.0.0.1:8000`.

Both example files are tracked: `.env.example` for the backend and
`frontend/.env.example` for the frontend.

## Sample data

`data/raw/XAUUSD_1m.csv` is the included one-minute OHLCV sample. The backend
does not load this path automatically. `app.market_data.csv_loader.load_csv_candles`
accepts a CSV path with `datetime`, `open`, `high`, `low`, `close`, and `volume`
columns; the frontend also supports uploading a CSV to supply close prices.
