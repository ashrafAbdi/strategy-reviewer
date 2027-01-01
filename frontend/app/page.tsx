"use client";

import {
  ChangeEvent,
  FormEvent,
  useEffect,
  useMemo,
  useState,
} from "react";

// Base URL of the Strategy Reviewer API. Set NEXT_PUBLIC_API_BASE_URL when the
// backend is not running on the local development host. A trailing slash is
// stripped so callers can always interpolate `${API_BASE_URL}/path`.
const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000"
).replace(/\/+$/, "");

type MetricValue = number | null;
type Strategy = "sma_cross" | "rsi_reversion" | "breakout";

type BacktestMetrics = {
  total_trades: number;
  win_rate: MetricValue;
  avg_win: MetricValue;
  avg_loss: MetricValue;
  expectancy: MetricValue;
  profit_factor: MetricValue;
  sortino: MetricValue;
  risk_of_ruin: MetricValue;
  max_drawdown: MetricValue;
};

type ReviewGate = {
  name: string;
  passed: boolean;
  detail: string;
};

type BacktestResponse = {
  initial_cash: number;
  final_equity: number;
  total_return: number;
  total_trades: number;
  trade_pnls: number[];
  equity_curve: number[];
  metrics: BacktestMetrics;
  review: {
    verdict: "PASS" | "FAIL";
    passed: boolean;
    passed_count: number;
    checks: Record<string, boolean>;
    gates: ReviewGate[];
  };
};

type WalkForwardMetrics = {
  total_trades: number;
  wins?: number;
  losses?: number;
  breakeven?: number;
  win_rate: MetricValue;
  avg_win: MetricValue;
  avg_loss: MetricValue;
  payoff_ratio?: MetricValue;
  expectancy: MetricValue;
  breakeven_win_rate?: MetricValue;
  profit_factor: MetricValue;
  sortino: MetricValue;
  risk_of_ruin: MetricValue;
  max_drawdown: MetricValue;
};

type WalkForwardWindow = {
  window: number;
  status: "COMPLETED" | "UNRANKABLE";
  is_start: number;
  is_end: number;
  oos_start: number;
  oos_end: number;
  selected_parameters: {
    fast_period: number;
    slow_period: number;
  } | null;
  in_sample_metrics?: WalkForwardMetrics;
  oos_trade_count: number;
  oos_trade_pnls?: number[];
  starting_equity: number;
  ending_equity: number;
};

type WalkForwardResponse = {
  initial_cash: number;
  final_equity: number;
  total_return: number;
  windows: WalkForwardWindow[];
  window_count: number;
  completed_windows: number;
  unrankable_windows: number;
  coverage_complete: boolean;
  covered_price_count: number;
  total_price_count: number;
  oos_trade_pnls: number[];
  equity_curve: number[];
  metrics: WalkForwardMetrics;
  review: {
    verdict: "PASS" | "FAIL";
    passed: boolean;
    passed_count: number;
    checks: Record<string, boolean>;
    gates: ReviewGate[];
  };
};

type HistoryRun = {
  id: number;
  created_at: string;
  strategy: Strategy;
  price_count: number;
  price_hash: string;
  fast_period: number;
  slow_period: number;
  initial_cash: number;
  fee_bps: number;
  slippage_bps: number;
  total_trades: number;
  final_equity: number;
  verdict: "PASS" | "FAIL";
  passed_count: number;
  total_gates: number;
};

const passPattern = [2, 2, 2, 2, 2, -2, -2, -2];
const failPrices = Array.from({ length: 40 }, (_, index) => 100 + index);

function makePassPrices(): number[] {
  const prices = [100];
  for (let index = 0; index < 999; index += 1) {
    prices.push(prices[index] + passPattern[index % passPattern.length]);
  }
  for (let index = 0; index < 3; index += 1) {
    prices.push(prices[prices.length - 1] - 1);
  }
  for (let index = 0; index < 400; index += 1) {
    prices.push(prices[prices.length - 1] + 10);
  }
  return prices;
}

function parsePrices(value: string): number[] {
  const trimmed = value.trim();
  const parsed: unknown = trimmed.startsWith("[")
    ? JSON.parse(trimmed)
    : trimmed.split(",").map((part) => Number(part.trim()));

  if (!Array.isArray(parsed) || parsed.length < 2) {
    throw new Error("Enter at least two close prices.");
  }

  const prices = parsed.map(Number);
  if (prices.some((price) => !Number.isFinite(price) || price <= 0)) {
    throw new Error("Close prices must be positive finite numbers.");
  }
  return prices;
}

function parseCsvPrices(contents: string): number[] {
  const rows = contents
    .replace(/^\uFEFF/, "")
    .split(/\r?\n/)
    .map((line) => line.split(",").map((cell) => cell.trim()))
    .filter((row) => row.some((cell) => cell !== ""));
  if (rows.length === 0) {
    throw new Error("The CSV file is empty.");
  }

  const isNumeric = (value: string) =>
    /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value) &&
    Number.isFinite(Number(value));
  const hasHeader = rows[0].some((cell) => cell !== "" && !isNumeric(cell));
  const header = hasHeader ? rows.shift() : undefined;

  let columnIndex = header?.findIndex((cell) => cell.toLowerCase().includes("close")) ?? -1;
  if (columnIndex < 0) {
    columnIndex = rows.reduce(
      (lastNumericColumn, row) =>
        row.reduce(
          (lastNumericCell, cell, index) =>
            isNumeric(cell) ? Math.max(lastNumericCell, index) : lastNumericCell,
          lastNumericColumn,
        ),
      -1,
    );
  }
  if (columnIndex < 0) {
    throw new Error("The CSV file does not contain a numeric price column.");
  }

  const prices = rows
    .map((row) => row[columnIndex])
    .filter((cell): cell is string => cell !== undefined && isNumeric(cell))
    .map(Number);
  if (prices.length < 2) {
    throw new Error("The CSV file must contain at least two valid prices.");
  }
  return prices;
}

function parsePeriodList(value: string, label: string): number[] {
  const periods = value
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part !== "")
    .map((part) => Number(part));
  if (
    periods.length === 0 ||
    periods.some((period) => !Number.isInteger(period) || period <= 0)
  ) {
    throw new Error(`${label} must be a comma-separated list of positive integers.`);
  }
  return periods;
}

function formatMetric(value: unknown): string {
  if (
    value === null ||
    value === undefined ||
    typeof value !== "number" ||
    !Number.isFinite(value)
  ) {
    return "not computable";
  }
  if (value !== 0 && Math.abs(value) < 0.001) return value.toExponential(3);
  return value.toLocaleString(undefined, { maximumFractionDigits: 4 });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function extractErrorDetail(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) =>
        isRecord(item) && "msg" in item ? String(item.msg) : String(item),
      )
      .join("; ");
  }
  return fallback;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isMetricValue(value: unknown): value is number | null {
  return value === null || isFiniteNumber(value);
}

function isFiniteNumberArray(value: unknown): value is number[] {
  return Array.isArray(value) && value.every(isFiniteNumber);
}

function isReviewGate(value: unknown): value is ReviewGate {
  return (
    isRecord(value) &&
    typeof value.name === "string" &&
    typeof value.passed === "boolean" &&
    typeof value.detail === "string"
  );
}

function isReview(value: unknown): value is BacktestResponse["review"] {
  if (!isRecord(value)) return false;
  if (value.verdict !== "PASS" && value.verdict !== "FAIL") return false;
  return (
    typeof value.passed === "boolean" &&
    isFiniteNumber(value.passed_count) &&
    isRecord(value.checks) &&
    Object.values(value.checks).every((check) => typeof check === "boolean") &&
    Array.isArray(value.gates) &&
    value.gates.every(isReviewGate)
  );
}

function isBacktestResponse(value: unknown): value is BacktestResponse {
  if (!isRecord(value) || !isRecord(value.metrics)) return false;
  const metrics = value.metrics;
  return (
    isFiniteNumber(value.initial_cash) &&
    isFiniteNumber(value.final_equity) &&
    isFiniteNumber(value.total_return) &&
    isFiniteNumber(value.total_trades) &&
    isFiniteNumberArray(value.trade_pnls) &&
    isFiniteNumberArray(value.equity_curve) &&
    isFiniteNumber(metrics.total_trades) &&
    isMetricValue(metrics.win_rate) &&
    isMetricValue(metrics.avg_win) &&
    isMetricValue(metrics.avg_loss) &&
    isMetricValue(metrics.expectancy) &&
    isMetricValue(metrics.profit_factor) &&
    isMetricValue(metrics.sortino) &&
    isMetricValue(metrics.risk_of_ruin) &&
    isMetricValue(metrics.max_drawdown) &&
    isReview(value.review)
  );
}

function isWalkForwardMetrics(value: unknown): value is WalkForwardMetrics {
  if (!isRecord(value)) return false;
  return (
    isFiniteNumber(value.total_trades) &&
    isMetricValue(value.win_rate) &&
    isMetricValue(value.avg_win) &&
    isMetricValue(value.avg_loss) &&
    isMetricValue(value.expectancy) &&
    isMetricValue(value.profit_factor) &&
    isMetricValue(value.sortino) &&
    isMetricValue(value.risk_of_ruin) &&
    isMetricValue(value.max_drawdown) &&
    (value.wins === undefined || isFiniteNumber(value.wins)) &&
    (value.losses === undefined || isFiniteNumber(value.losses)) &&
    (value.breakeven === undefined || isFiniteNumber(value.breakeven)) &&
    (value.payoff_ratio === undefined || isMetricValue(value.payoff_ratio)) &&
    (value.breakeven_win_rate === undefined ||
      isMetricValue(value.breakeven_win_rate))
  );
}

function isWalkForwardWindow(value: unknown): value is WalkForwardWindow {
  if (!isRecord(value)) return false;
  if (
    !isFiniteNumber(value.window) ||
    (value.status !== "COMPLETED" && value.status !== "UNRANKABLE") ||
    !isFiniteNumber(value.is_start) ||
    !isFiniteNumber(value.is_end) ||
    !isFiniteNumber(value.oos_start) ||
    !isFiniteNumber(value.oos_end) ||
    !isFiniteNumber(value.oos_trade_count) ||
    !isFiniteNumber(value.starting_equity) ||
    !isFiniteNumber(value.ending_equity)
  ) {
    return false;
  }
  if (
    value.selected_parameters !== null &&
    (!isRecord(value.selected_parameters) ||
      !isFiniteNumber(value.selected_parameters.fast_period) ||
      !isFiniteNumber(value.selected_parameters.slow_period))
  ) {
    return false;
  }
  if (
    value.in_sample_metrics !== undefined &&
    !isWalkForwardMetrics(value.in_sample_metrics)
  ) {
    return false;
  }
  return (
    value.oos_trade_pnls === undefined ||
    isFiniteNumberArray(value.oos_trade_pnls)
  );
}

function isWalkForwardResponse(
  value: unknown,
): value is WalkForwardResponse {
  if (!isRecord(value) || !isRecord(value.metrics)) return false;
  return (
    isFiniteNumber(value.initial_cash) &&
    isFiniteNumber(value.final_equity) &&
    isFiniteNumber(value.total_return) &&
    Array.isArray(value.windows) &&
    value.windows.every(isWalkForwardWindow) &&
    isFiniteNumber(value.window_count) &&
    isFiniteNumber(value.completed_windows) &&
    isFiniteNumber(value.unrankable_windows) &&
    typeof value.coverage_complete === "boolean" &&
    isFiniteNumber(value.covered_price_count) &&
    isFiniteNumber(value.total_price_count) &&
    isFiniteNumberArray(value.oos_trade_pnls) &&
    isFiniteNumberArray(value.equity_curve) &&
    isWalkForwardMetrics(value.metrics) &&
    isReview(value.review)
  );
}

function isHistoryRun(value: unknown): value is HistoryRun {
  if (!isRecord(value)) return false;
  return (
    isFiniteNumber(value.id) &&
    typeof value.created_at === "string" &&
    (value.strategy === "sma_cross" ||
      value.strategy === "rsi_reversion" ||
      value.strategy === "breakout") &&
    isFiniteNumber(value.price_count) &&
    typeof value.price_hash === "string" &&
    isFiniteNumber(value.fast_period) &&
    isFiniteNumber(value.slow_period) &&
    isFiniteNumber(value.initial_cash) &&
    isFiniteNumber(value.fee_bps) &&
    isFiniteNumber(value.slippage_bps) &&
    isFiniteNumber(value.total_trades) &&
    isFiniteNumber(value.final_equity) &&
    (value.verdict === "PASS" || value.verdict === "FAIL") &&
    isFiniteNumber(value.passed_count) &&
    isFiniteNumber(value.total_gates)
  );
}

function makePolyline(values: number[]): string {
  const finiteValues = values.filter(
    (value) => typeof value === "number" && Number.isFinite(value),
  );
  if (finiteValues.length < 2) return "";

  const width = 720;
  const height = 220;
  const padding = 12;
  const minimum = finiteValues.reduce((lowest, value) => Math.min(lowest, value), Infinity);
  const maximum = finiteValues.reduce((highest, value) => Math.max(highest, value), -Infinity);
  const range = maximum - minimum || 1;
  const pointCount = Math.min(finiteValues.length, 240);

  return Array.from({ length: pointCount }, (_, index) => {
    const sourceIndex = Math.round((index * (finiteValues.length - 1)) / (pointCount - 1));
    const x = padding + (index * (width - padding * 2)) / (pointCount - 1);
    const y =
      height -
      padding -
      ((finiteValues[sourceIndex] - minimum) / range) * (height - padding * 2);
    return `${x},${y}`;
  }).join(" ");
}

async function fetchHistory(): Promise<HistoryRun[]> {
  const response = await fetch(`${API_BASE_URL}/history?limit=20`);
  if (!response.ok) {
    throw new Error(`History request failed (${response.status}).`);
  }
  const body: unknown = await response.json();
  if (!isRecord(body) || !Array.isArray(body.runs)) {
    throw new Error("The history response is invalid.");
  }
  if (!body.runs.every(isHistoryRun)) {
    throw new Error("The history response contains invalid run data.");
  }
  return body.runs;
}

function historyErrorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Could not load backtest history.";
}

export default function Home() {
  const [closePrices, setClosePrices] = useState(failPrices.join(", "));
  const [strategy, setStrategy] = useState<Strategy>("sma_cross");
  const [fastPeriod, setFastPeriod] = useState(5);
  const [slowPeriod, setSlowPeriod] = useState(10);
  const [rsiPeriod, setRsiPeriod] = useState(14);
  const [oversold, setOversold] = useState(30);
  const [overbought, setOverbought] = useState(70);
  const [lookback, setLookback] = useState(20);
  const [initialCash, setInitialCash] = useState(10000);
  const [riskFreeRate, setRiskFreeRate] = useState(0);
  const [riskPerTrade, setRiskPerTrade] = useState(0.01);
  const [feeBps, setFeeBps] = useState(0);
  const [slippageBps, setSlippageBps] = useState(0);
  const [appliedCosts, setAppliedCosts] = useState({ feeBps: 0, slippageBps: 0 });
  const [priceFileMessage, setPriceFileMessage] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);
  const [result, setResult] = useState<BacktestResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [historyRuns, setHistoryRuns] = useState<HistoryRun[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [walkFastPeriods, setWalkFastPeriods] = useState("2, 5");
  const [walkSlowPeriods, setWalkSlowPeriods] = useState("10, 20");
  const [walkIsWindow, setWalkIsWindow] = useState(40);
  const [walkOosWindow, setWalkOosWindow] = useState(20);
  const [walkInitialCash, setWalkInitialCash] = useState(10000);
  const [walkRiskFreeRate, setWalkRiskFreeRate] = useState(0);
  const [walkRiskPerTrade, setWalkRiskPerTrade] = useState(0.01);
  const [walkFeeBps, setWalkFeeBps] = useState(0);
  const [walkSlippageBps, setWalkSlippageBps] = useState(0);
  const [walkResult, setWalkResult] = useState<WalkForwardResponse | null>(null);
  const [walkLoading, setWalkLoading] = useState(false);
  const [walkError, setWalkError] = useState<string | null>(null);

  const equityPoints = useMemo(
    () => (result ? makePolyline(result.equity_curve) : ""),
    [result],
  );
  const walkEquityPoints = useMemo(
    () =>
      walkResult?.equity_curve
        ? makePolyline(walkResult.equity_curve)
        : "",
    [walkResult],
  );

  async function refreshHistory() {
    try {
      setHistoryRuns(await fetchHistory());
      setHistoryError(null);
    } catch (historyError) {
      setHistoryError(historyErrorMessage(historyError));
    }
  }

  useEffect(() => {
    let active = true;
    fetchHistory()
      .then((runs) => {
        if (active) {
          setHistoryRuns(runs);
          setHistoryError(null);
        }
      })
      .catch((historyError: unknown) => {
        if (active) setHistoryError(historyErrorMessage(historyError));
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  function handleCsvUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = () => {
      try {
        const prices = parseCsvPrices(
          typeof reader.result === "string" ? reader.result : "",
        );
        setClosePrices(prices.join(", "));
        setPriceFileMessage({
          type: "success",
          text: `Loaded ${prices.length} prices from ${file.name}`,
        });
        setError(null);
      } catch (parseError) {
        setPriceFileMessage({
          type: "error",
          text:
            parseError instanceof Error
              ? parseError.message
              : "Could not parse the CSV file.",
        });
      }
    };
    reader.onerror = () => {
      setPriceFileMessage({
        type: "error",
        text: `Could not read ${file.name}.`,
      });
    };
    reader.readAsText(file);
    event.target.value = "";
  }

  async function runBacktest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setResult(null);

    let prices: number[];
    try {
      prices = parsePrices(closePrices);
    } catch (parseError) {
      setError(parseError instanceof Error ? parseError.message : "Invalid prices.");
      return;
    }

    setLoading(true);
    try {
      const response = await fetch(`${API_BASE_URL}/backtest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          close_prices: prices,
          strategy,
          fast_period: fastPeriod,
          slow_period: slowPeriod,
          ...(strategy === "rsi_reversion" && {
            rsi_period: rsiPeriod,
            oversold,
            overbought,
          }),
          ...(strategy === "breakout" && { lookback }),
          initial_cash: initialCash,
          risk_free_rate: riskFreeRate,
          risk_per_trade: riskPerTrade,
          fee_bps: feeBps,
          slippage_bps: slippageBps,
        }),
      });

      if (!response.ok) {
        const body: unknown = await response.json();
        const detail = extractErrorDetail(
          isRecord(body) ? body.detail : undefined,
          `Request failed (${response.status}).`,
        );
        throw new Error(detail);
      }

      const body: unknown = await response.json();
      if (!isBacktestResponse(body)) {
        throw new Error("The backtest response has an invalid structure.");
      }
      setResult(body);
      setAppliedCosts({ feeBps, slippageBps });
      await refreshHistory();
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Could not connect to the backtest API.",
      );
    } finally {
      setLoading(false);
    }
  }

  async function runWalkForward() {
    setWalkError(null);
    setWalkResult(null);

    let prices: number[];
    let fastPeriods: number[];
    let slowPeriods: number[];
    try {
      prices = parsePrices(closePrices);
      if (prices.length < 3) {
        throw new Error("Walk-forward requires at least three close prices.");
      }
      fastPeriods = parsePeriodList(walkFastPeriods, "Fast periods");
      slowPeriods = parsePeriodList(walkSlowPeriods, "Slow periods");
      if (!fastPeriods.some((fast) =>
        slowPeriods.some((slow) => fast < slow),
      )) {
        throw new Error("At least one fast period must be smaller than a slow period.");
      }
      if (
        !Number.isInteger(walkIsWindow) ||
        walkIsWindow < 2 ||
        walkIsWindow > 9999
      ) {
        throw new Error("The in-sample window must be an integer from 2 to 9999.");
      }
      if (
        !Number.isInteger(walkOosWindow) ||
        walkOosWindow < 1 ||
        walkOosWindow > 9999
      ) {
        throw new Error("The out-of-sample window must be an integer from 1 to 9999.");
      }
    } catch (parseError) {
      setWalkError(
        parseError instanceof Error
          ? parseError.message
          : "Invalid walk-forward configuration.",
      );
      return;
    }

    setWalkLoading(true);
    try {
      const response = await fetch(`${API_BASE_URL}/walk-forward`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          close_prices: prices,
          fast_periods: fastPeriods,
          slow_periods: slowPeriods,
          is_window: walkIsWindow,
          oos_window: walkOosWindow,
          initial_cash: walkInitialCash,
          fee_bps: walkFeeBps,
          slippage_bps: walkSlippageBps,
          risk_free_rate: walkRiskFreeRate,
          risk_per_trade: walkRiskPerTrade,
        }),
      });

      if (!response.ok) {
        const body: unknown = await response.json();
        const detail = extractErrorDetail(
          isRecord(body) ? body.detail : undefined,
          `Request failed (${response.status}).`,
        );
        throw new Error(detail);
      }

      const body: unknown = await response.json();
      if (!isWalkForwardResponse(body)) {
        throw new Error("The walk-forward response has an invalid structure.");
      }
      setWalkResult(body);
    } catch (requestError) {
      setWalkError(
        requestError instanceof Error
          ? requestError.message
          : "Could not connect to the walk-forward API.",
      );
    } finally {
      setWalkLoading(false);
    }
  }

  const metrics = result?.metrics;
  const metricRows = metrics
    ? [
        ["Total trades", metrics.total_trades],
        ["Win rate", metrics.win_rate],
        ["Average win", metrics.avg_win],
        ["Average loss", metrics.avg_loss],
        ["Expectancy", metrics.expectancy],
        ["Profit factor", metrics.profit_factor],
        ["Sortino", metrics.sortino],
        ["Risk of ruin", metrics.risk_of_ruin],
        ["Max drawdown", metrics.max_drawdown],
      ] as const
    : [];

  const walkMetrics = walkResult?.metrics;
  const walkMetricRows = walkMetrics
    ? [
        ["Total OOS trades", walkMetrics.total_trades],
        ["Win rate", walkMetrics.win_rate],
        ["Average win", walkMetrics.avg_win],
        ["Average loss", walkMetrics.avg_loss],
        ["Expectancy", walkMetrics.expectancy],
        ["Profit factor", walkMetrics.profit_factor],
        ["Sortino", walkMetrics.sortino],
        ["Risk of ruin", walkMetrics.risk_of_ruin],
        ["Max drawdown", walkMetrics.max_drawdown],
      ] as const
    : [];

  return (
    <main className="shell">
      <header className="page-header">
        <div>
          <p className="eyebrow">STRATEGY REVIEWER</p>
          <h1>Backtest your strategy</h1>
          <p className="subtitle">
            Compare deterministic strategies and inspect their performance gates.
          </p>
        </div>
        <div className="api-status">
          <span className="status-dot" />
          API <code>{API_BASE_URL}</code>
        </div>
      </header>

      <form className="workspace" onSubmit={runBacktest} aria-busy={loading}>
        <section className="panel inputs-panel">
          <div className="section-heading">
            <div>
              <p className="eyebrow">CONFIGURATION</p>
              <h2>Price data</h2>
            </div>
            <span className="muted">Comma-separated or JSON array</span>
          </div>

          <label className="field-label" htmlFor="close-prices">
            Close prices
          </label>
          <label className="file-input-label" htmlFor="prices-file">
            Upload CSV
            <input
              id="prices-file"
              type="file"
              accept=".csv,text/csv"
              onChange={handleCsvUpload}
            />
          </label>
          {priceFileMessage && (
            <p
              className={`file-message ${priceFileMessage.type === "error" ? "file-message-error" : "file-message-success"}`}
              role={priceFileMessage.type === "error" ? "alert" : "status"}
            >
              {priceFileMessage.text}
            </p>
          )}
          <textarea
            id="close-prices"
            className="prices-input"
            value={closePrices}
            onChange={(event) => {
              setClosePrices(event.target.value);
              setPriceFileMessage(null);
            }}
            spellCheck={false}
            required
          />

          <div className="example-actions">
            <button
              className="button button-secondary"
              type="button"
              onClick={() => {
                setStrategy("sma_cross");
                setClosePrices(makePassPrices().join(", "));
                setPriceFileMessage(null);
                setError(null);
              }}
            >
              Use PASS example
            </button>
            <button
              className="button button-secondary"
              type="button"
              onClick={() => {
                setStrategy("sma_cross");
                setClosePrices(failPrices.join(", "));
                setPriceFileMessage(null);
                setError(null);
              }}
            >
              Use FAIL example
            </button>
          </div>

          <div className="parameter-grid">
            <label>
              Strategy
              <select
                value={strategy}
                onChange={(event) => setStrategy(event.target.value as Strategy)}
              >
                <option value="sma_cross">SMA crossover</option>
                <option value="rsi_reversion">RSI reversion</option>
                <option value="breakout">Breakout</option>
              </select>
            </label>
            {strategy === "sma_cross" && (
              <>
                <label>
                  Fast period
                  <input
                    type="number"
                    min="1"
                    value={fastPeriod}
                    onChange={(event) => setFastPeriod(Number(event.target.value))}
                  />
                </label>
                <label>
                  Slow period
                  <input
                    type="number"
                    min="2"
                    value={slowPeriod}
                    onChange={(event) => setSlowPeriod(Number(event.target.value))}
                  />
                </label>
              </>
            )}
            {strategy === "rsi_reversion" && (
              <>
                <label>
                  RSI period
                  <input
                    type="number"
                    min="2"
                    value={rsiPeriod}
                    onChange={(event) => setRsiPeriod(Number(event.target.value))}
                  />
                </label>
                <label>
                  Oversold
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="any"
                    value={oversold}
                    onChange={(event) => setOversold(Number(event.target.value))}
                  />
                </label>
                <label>
                  Overbought
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="any"
                    value={overbought}
                    onChange={(event) => setOverbought(Number(event.target.value))}
                  />
                </label>
              </>
            )}
            {strategy === "breakout" && (
              <label>
                Lookback
                <input
                  type="number"
                  min="2"
                  value={lookback}
                  onChange={(event) => setLookback(Number(event.target.value))}
                />
              </label>
            )}
            <label>
              Initial cash
              <input
                type="number"
                min="0"
                step="any"
                value={initialCash}
                onChange={(event) => setInitialCash(Number(event.target.value))}
              />
            </label>
            <label>
              Risk-free rate
              <input
                type="number"
                step="any"
                value={riskFreeRate}
                onChange={(event) => setRiskFreeRate(Number(event.target.value))}
              />
            </label>
            <label>
              Risk per trade
              <input
                type="number"
                min="0.0001"
                max="0.9999"
                step="any"
                value={riskPerTrade}
                onChange={(event) => setRiskPerTrade(Number(event.target.value))}
              />
            </label>
            <label>
              Fee (bps)
              <input
                type="number"
                min="0"
                max="1000"
                step="any"
                value={feeBps}
                onChange={(event) => setFeeBps(Number(event.target.value))}
              />
            </label>
            <label>
              Slippage (bps)
              <input
                type="number"
                min="0"
                max="1000"
                step="any"
                value={slippageBps}
                onChange={(event) => setSlippageBps(Number(event.target.value))}
              />
            </label>
          </div>

          <button className="button button-primary run-button" type="submit" disabled={loading}>
            {loading ? "Running backtest…" : "Run Backtest"}
          </button>
          {error && <p className="error-message" role="alert">{error}</p>}
        </section>

        <section className="results-column" aria-live="polite">
          {result ? (
            <>
              <div
                className={`verdict-banner ${result.review.verdict === "PASS" ? "verdict-pass" : "verdict-fail"}`}
              >
                <div>
                  <p className="eyebrow">STRATEGY VERDICT</p>
                  <h2>{result.review.verdict}</h2>
                </div>
                <p>
                  {result.review.passed_count} of {result.review.gates.length} gates passed
                </p>
              </div>

              <section className="panel">
                <div className="section-heading">
                  <div>
                    <p className="eyebrow">PERFORMANCE</p>
                    <h2>Metrics</h2>
                  </div>
                  <span className="muted">
                    Final equity {formatMetric(result.final_equity)}
                  </span>
                </div>
                <p className="cost-summary">
                  Costs applied: fee={appliedCosts.feeBps} bps, slippage={appliedCosts.slippageBps} bps
                </p>
                <div className="metrics-table-wrap">
                  <table className="metrics-table">
                    <tbody>
                      {metricRows.map(([label, value]) => (
                        <tr key={label}>
                          <th scope="row">{label}</th>
                          <td>{formatMetric(value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              <section className="panel">
                <div className="section-heading">
                  <div>
                    <p className="eyebrow">RULE CHECKS</p>
                    <h2>Review gates</h2>
                  </div>
                </div>
                <ul className="gate-list">
                  {result.review.gates.map((gate) => (
                    <li className="gate-item" key={gate.name}>
                      <span className="gate-icon" aria-label={gate.passed ? "Passed" : "Failed"}>
                        {gate.passed ? "✅" : "❌"}
                      </span>
                      <div>
                        <strong>{gate.name.replaceAll("_", " ")}</strong>
                        <p>{gate.detail}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>

              <section className="panel chart-panel">
                <div className="section-heading">
                  <div>
                    <p className="eyebrow">EQUITY HISTORY</p>
                    <h2>Equity curve</h2>
                  </div>
                </div>
                <svg
                  className="equity-chart"
                  viewBox="0 0 720 220"
                  role="img"
                  aria-label="Equity curve"
                  preserveAspectRatio="none"
                >
                  <title>Backtest equity curve</title>
                  <desc>
                    Equity over the simulated trading period. Final equity:{" "}
                    {formatMetric(result.final_equity)}.
                  </desc>
                  <line x1="12" y1="208" x2="708" y2="208" className="chart-axis" />
                  <polyline points={equityPoints} className="chart-line" />
                </svg>
              </section>
            </>
          ) : (
            <div className="empty-state panel">
              <div className="empty-icon">↗</div>
              <h2>Results will appear here</h2>
              <p>Choose an example or enter prices, then run your backtest.</p>
            </div>
          )}

          <section className="panel history-panel">
            <div className="section-heading">
              <div>
                <p className="eyebrow">RECENT ACTIVITY</p>
                <h2>History</h2>
              </div>
              {historyRuns.length > 0 && (
                <span className="muted">Last {historyRuns.length} runs</span>
              )}
            </div>
            {historyError && <p className="error-message" role="alert">{historyError}</p>}
            {historyLoading && historyRuns.length === 0 ? (
              <p className="history-empty">Loading history…</p>
            ) : historyRuns.length === 0 && !historyError ? (
              <p className="history-empty">No runs yet.</p>
            ) : historyRuns.length > 0 ? (
              <div className="history-table-wrap">
                <table className="history-table">
                  <thead>
                    <tr>
                      <th scope="col">Time</th>
                      <th scope="col">Strategy</th>
                      <th scope="col">Verdict</th>
                      <th scope="col">Gates</th>
                      <th scope="col">Trades</th>
                      <th scope="col">Final equity</th>
                      <th scope="col">Costs</th>
                      <th scope="col">Prices</th>
                    </tr>
                  </thead>
                  <tbody>
                    {historyRuns.map((run) => (
                      <tr key={run.id}>
                        <td>{new Date(run.created_at).toLocaleString()}</td>
                        <td>{run.strategy.replace("_", " ")}</td>
                        <td>
                          <span
                            className={`history-verdict ${run.verdict === "PASS" ? "history-verdict-pass" : "history-verdict-fail"}`}
                          >
                            {run.verdict}
                          </span>
                        </td>
                        <td>{run.passed_count}/{run.total_gates}</td>
                        <td>{run.total_trades}</td>
                        <td>{formatMetric(run.final_equity)}</td>
                        <td>{run.fee_bps} / {run.slippage_bps} bps</td>
                        <td>{run.price_count} · {run.price_hash}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </section>
        </section>
      </form>

      <section className="walk-forward-section" aria-labelledby="walk-forward-title">
        <div className="walk-forward-heading">
          <div>
            <p className="eyebrow">HISTORICAL SIMULATION</p>
            <h2 id="walk-forward-title">Walk-Forward Analysis</h2>
            <p className="subtitle">
              Rank SMA candidates on in-sample data, then evaluate selected
              parameters on chronological out-of-sample windows.
            </p>
          </div>
        </div>

        <div className="walk-forward-layout">
          <section className="panel walk-forward-controls">
            <div className="section-heading">
              <div>
                <p className="eyebrow">CONFIGURATION</p>
                <h3>Walk-forward parameters</h3>
              </div>
              <span className="muted">Uses the shared close-price data</span>
            </div>
            <div className="parameter-grid walk-forward-grid">
              <label>
                In-sample window
                <input
                  type="number"
                  min="2"
                  max="9999"
                  value={walkIsWindow}
                  onChange={(event) => setWalkIsWindow(Number(event.target.value))}
                />
              </label>
              <label>
                Out-of-sample window
                <input
                  type="number"
                  min="1"
                  max="9999"
                  value={walkOosWindow}
                  onChange={(event) => setWalkOosWindow(Number(event.target.value))}
                />
              </label>
              <label>
                Fast periods
                <input
                  type="text"
                  value={walkFastPeriods}
                  onChange={(event) => setWalkFastPeriods(event.target.value)}
                  aria-describedby="walk-fast-help"
                />
                <small id="walk-fast-help" className="input-help">
                  Comma-separated positive integers
                </small>
              </label>
              <label>
                Slow periods
                <input
                  type="text"
                  value={walkSlowPeriods}
                  onChange={(event) => setWalkSlowPeriods(event.target.value)}
                  aria-describedby="walk-slow-help"
                />
                <small id="walk-slow-help" className="input-help">
                  At least one value must be larger
                </small>
              </label>
              <label>
                Initial cash
                <input
                  type="number"
                  min="0"
                  step="any"
                  value={walkInitialCash}
                  onChange={(event) => setWalkInitialCash(Number(event.target.value))}
                />
              </label>
              <label>
                Risk-free rate
                <input
                  type="number"
                  step="any"
                  value={walkRiskFreeRate}
                  onChange={(event) => setWalkRiskFreeRate(Number(event.target.value))}
                />
              </label>
              <label>
                Risk per trade
                <input
                  type="number"
                  min="0.0001"
                  max="0.9999"
                  step="any"
                  value={walkRiskPerTrade}
                  onChange={(event) => setWalkRiskPerTrade(Number(event.target.value))}
                />
              </label>
              <label>
                Fee (bps)
                <input
                  type="number"
                  min="0"
                  max="1000"
                  step="any"
                  value={walkFeeBps}
                  onChange={(event) => setWalkFeeBps(Number(event.target.value))}
                />
              </label>
              <label>
                Slippage (bps)
                <input
                  type="number"
                  min="0"
                  max="1000"
                  step="any"
                  value={walkSlippageBps}
                  onChange={(event) => setWalkSlippageBps(Number(event.target.value))}
                />
              </label>
            </div>
            <button
              className="button button-primary run-button"
              type="button"
              onClick={runWalkForward}
              disabled={walkLoading}
            >
              {walkLoading ? "Running walk-forward…" : "Run Walk-Forward"}
            </button>
            {walkError && (
              <p className="error-message" role="alert">
                {walkError}
              </p>
            )}
          </section>

          <div className="walk-forward-results" aria-live="polite">
            {walkResult ? (
              <>
                <div
                  className={`verdict-banner ${walkResult.review.verdict === "PASS" ? "verdict-pass" : "verdict-fail"}`}
                >
                  <div>
                    <p className="eyebrow">HISTORICAL SIMULATION VERDICT</p>
                    <h2>{walkResult.review.verdict}</h2>
                  </div>
                  <p>
                    {walkResult.review.passed_count} of{" "}
                    {walkResult.review.gates.length} gates passed
                  </p>
                </div>

                <section className="panel">
                  <div className="section-heading">
                    <div>
                      <p className="eyebrow">OVERALL PERFORMANCE</p>
                      <h3>Out-of-sample summary</h3>
                    </div>
                    <span className="muted">
                      Historical simulation, not a prediction
                    </span>
                  </div>
                  <div className="walk-summary-grid">
                    <div>
                      <span>Final equity</span>
                      <strong>{formatMetric(walkResult.final_equity)}</strong>
                    </div>
                    <div>
                      <span>Total return</span>
                      <strong>{formatMetric(walkResult.total_return)}</strong>
                    </div>
                    <div>
                      <span>Windows</span>
                      <strong>{walkResult.window_count}</strong>
                    </div>
                    <div>
                      <span>Completed</span>
                      <strong>{walkResult.completed_windows}</strong>
                    </div>
                    <div>
                      <span>Unrankable</span>
                      <strong>{walkResult.unrankable_windows}</strong>
                    </div>
                    <div>
                      <span>OOS coverage</span>
                      <strong>
                        {walkResult.coverage_complete ? "Complete" : "Incomplete"}
                      </strong>
                    </div>
                    <div>
                      <span>Covered prices</span>
                      <strong>
                        {walkResult.covered_price_count} /{" "}
                        {walkResult.total_price_count}
                      </strong>
                    </div>
                  </div>
                </section>

                <section className="panel">
                  <div className="section-heading">
                    <div>
                      <p className="eyebrow">AGGREGATE OOS METRICS</p>
                      <h3>Performance</h3>
                    </div>
                  </div>
                  <div className="metrics-table-wrap">
                    <table className="metrics-table">
                      <tbody>
                        {walkMetricRows.map(([label, value]) => (
                          <tr key={label}>
                            <th scope="row">{label}</th>
                            <td>{formatMetric(value)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="panel metrics-table-wrap">
                  <div className="section-heading">
                    <div>
                      <p className="eyebrow">WINDOW DETAILS</p>
                      <h3>Selected parameters and equity changes</h3>
                    </div>
                  </div>
                  <table className="walk-window-table">
                    <thead>
                      <tr>
                        <th scope="col">Window</th>
                        <th scope="col">Status</th>
                        <th scope="col">IS / OOS range</th>
                        <th scope="col">Selected SMA</th>
                        <th scope="col">IS expectancy</th>
                        <th scope="col">IS profit factor</th>
                        <th scope="col">OOS trades</th>
                        <th scope="col">Starting / ending equity</th>
                      </tr>
                    </thead>
                    <tbody>
                      {walkResult.windows.map((window) => (
                        <tr key={window.window}>
                          <td>{window.window}</td>
                          <td>
                            <span
                              className={
                                window.status === "COMPLETED"
                                  ? "walk-status-completed"
                                  : "walk-status-unrankable"
                              }
                            >
                              {window.status}
                            </span>
                          </td>
                          <td>
                            {window.is_start}-{window.is_end} /{" "}
                            {window.oos_start}-{window.oos_end}
                          </td>
                          <td>
                            {window.selected_parameters
                              ? `${window.selected_parameters.fast_period} / ${window.selected_parameters.slow_period}`
                              : "—"}
                          </td>
                          <td>
                            {formatMetric(
                              window.in_sample_metrics?.expectancy,
                            )}
                          </td>
                          <td>
                            {formatMetric(
                              window.in_sample_metrics?.profit_factor,
                            )}
                          </td>
                          <td>{window.oos_trade_count}</td>
                          <td>
                            {formatMetric(window.starting_equity)} /{" "}
                            {formatMetric(window.ending_equity)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {walkResult.windows.map((window) => (
                    <div className="walk-window-pnl" key={`pnl-${window.window}`}>
                      <strong>Window {window.window} OOS trades:</strong>{" "}
                      {window.oos_trade_pnls?.length
                        ? window.oos_trade_pnls
                            .map((pnl) => formatMetric(pnl))
                            .join(", ")
                        : "No trades"}
                    </div>
                  ))}
                </section>

                <section className="panel">
                  <div className="section-heading">
                    <div>
                      <p className="eyebrow">RULE CHECKS</p>
                      <h3>Walk-forward review gates</h3>
                    </div>
                  </div>
                  <ul className="gate-list">
                    {walkResult.review.gates.map((gate) => (
                      <li className="gate-item" key={gate.name}>
                        <span
                          className="gate-icon"
                          aria-label={gate.passed ? "Passed" : "Failed"}
                        >
                          {gate.passed ? "✅" : "❌"}
                        </span>
                        <div>
                          <strong>{gate.name.replaceAll("_", " ")}</strong>
                          <p>{gate.detail}</p>
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>

                <section className="panel chart-panel">
                  <div className="section-heading">
                    <div>
                      <p className="eyebrow">EQUITY HISTORY</p>
                      <h3>Aggregate OOS equity curve</h3>
                    </div>
                    <span className="muted">Historical simulation only</span>
                  </div>
                  {walkEquityPoints ? (
                    <svg
                      className="equity-chart"
                      viewBox="0 0 720 220"
                      role="img"
                      aria-label="Walk-forward aggregate OOS equity curve"
                      preserveAspectRatio="none"
                    >
                      <title>Walk-forward aggregate out-of-sample equity curve</title>
                      <desc>
                        Aggregate equity across chronological walk-forward
                        out-of-sample windows. Final equity:{" "}
                        {formatMetric(walkResult.final_equity)}.
                      </desc>
                      <line
                        x1="12"
                        y1="208"
                        x2="708"
                        y2="208"
                        className="chart-axis"
                      />
                      <polyline
                        points={walkEquityPoints}
                        className="chart-line"
                      />
                    </svg>
                  ) : (
                    <p className="history-empty">
                      Equity observations are unavailable.
                    </p>
                  )}
                </section>
              </>
            ) : (
              <div className="empty-state panel">
                <div className="empty-icon">⌁</div>
                <h3>Walk-forward results will appear here</h3>
                <p>
                  Configure rolling windows and run the historical simulation.
                </p>
              </div>
            )}
          </div>
        </div>
      </section>
    </main>
  );
}
