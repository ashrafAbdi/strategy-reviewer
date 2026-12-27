import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Sequence

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "strategy_reviewer.db"


def hash_prices(prices: Sequence[float]) -> str:
    canonical_prices = ",".join(str(float(price)) for price in prices)
    return hashlib.sha256(canonical_prices.encode("utf-8")).hexdigest()[:16]


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    connection = sqlite3.connect(db_path, timeout=10)
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS backtest_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                strategy TEXT NOT NULL DEFAULT 'sma_cross',
                price_count INTEGER NOT NULL,
                price_hash TEXT NOT NULL,
                fast_period INTEGER NOT NULL,
                slow_period INTEGER NOT NULL,
                initial_cash REAL NOT NULL,
                fee_bps REAL NOT NULL,
                slippage_bps REAL NOT NULL,
                total_trades INTEGER NOT NULL,
                final_equity REAL NOT NULL,
                verdict TEXT NOT NULL,
                passed_count INTEGER NOT NULL,
                total_gates INTEGER NOT NULL,
                metrics_json TEXT NOT NULL
            )
            """
        )
        try:
            connection.execute(
                "ALTER TABLE backtest_runs "
                "ADD COLUMN strategy TEXT NOT NULL DEFAULT 'sma_cross'"
            )
        except sqlite3.OperationalError as error:
            if "duplicate column name" not in str(error).lower():
                raise
        connection.commit()
    finally:
        connection.close()


def save_run(run: dict, db_path: Path = DEFAULT_DB_PATH) -> int:
    connection = sqlite3.connect(db_path, timeout=10)
    try:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO backtest_runs (
                    created_at, strategy, price_count, price_hash, fast_period, slow_period,
                    initial_cash, fee_bps, slippage_bps, total_trades,
                    final_equity, verdict, passed_count, total_gates, metrics_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run["created_at"],
                    run["strategy"],
                    run["price_count"],
                    run["price_hash"],
                    run["fast_period"],
                    run["slow_period"],
                    run["initial_cash"],
                    run["fee_bps"],
                    run["slippage_bps"],
                    run["total_trades"],
                    run["final_equity"],
                    run["verdict"],
                    run["passed_count"],
                    run["total_gates"],
                    json.dumps(run["metrics"]),
                ),
            )
            run_id = cursor.lastrowid
            if run_id is None:
                raise RuntimeError("SQLite did not return an id for the saved run")
            return run_id
    finally:
        connection.close()


def list_runs(limit: int = 20, db_path: Path = DEFAULT_DB_PATH) -> list[dict]:
    connection = sqlite3.connect(db_path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT id, created_at, strategy, price_count, price_hash, fast_period, slow_period,
                   initial_cash, fee_bps, slippage_bps, total_trades, final_equity,
                   verdict, passed_count, total_gates
            FROM backtest_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()
