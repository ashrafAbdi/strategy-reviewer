import json
import sqlite3

import pytest

from app.storage import hash_prices, init_db, list_runs, save_run


def make_run(**overrides):
    run = {
        "created_at": "2026-01-01T00:00:00+00:00",
        "strategy": "sma_cross",
        "price_count": 3,
        "price_hash": "abc123",
        "fast_period": 5,
        "slow_period": 10,
        "initial_cash": 10000.0,
        "fee_bps": 1.0,
        "slippage_bps": 2.0,
        "total_trades": 12,
        "final_equity": 10500.0,
        "verdict": "PASS",
        "passed_count": 6,
        "total_gates": 6,
        "metrics": {"profit_factor": 1.5},
    }
    run.update(overrides)
    return run


def test_hash_prices_is_deterministic():
    prices = [100.0, 101.5, 99.25, 102.0]

    assert hash_prices(prices) == hash_prices(prices)


def test_hash_prices_golden_value():
    assert hash_prices([1.0, 2.0, 3.0]) == "76a2396268f15ecc"


def test_hash_prices_distinguishes_order_and_values():
    assert hash_prices([1.0, 2.0]) != hash_prices([2.0, 1.0])
    assert hash_prices([1.0, 2.0]) != hash_prices([1.0, 2.1])


def test_hash_prices_treats_ints_and_floats_equivalently():
    assert hash_prices([1, 2, 3]) == hash_prices([1.0, 2.0, 3.0])


def test_hash_prices_empty_and_single_price():
    empty_hash = hash_prices([])
    single_hash = hash_prices([1])

    assert len(empty_hash) == 16
    assert len(single_hash) == 16
    assert empty_hash != single_hash


def test_init_db_creates_database_and_table(tmp_path):
    db_path = tmp_path / "fresh.sqlite3"

    init_db(db_path)

    assert db_path.is_file()
    with sqlite3.connect(db_path) as connection:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'backtest_runs'"
        ).fetchone()
    assert table == ("backtest_runs",)


def test_init_db_is_idempotent_and_preserves_rows(tmp_path):
    db_path = tmp_path / "history.sqlite3"
    init_db(db_path)
    run_id = save_run(make_run(), db_path)

    init_db(db_path)

    runs = list_runs(db_path=db_path)
    assert len(runs) == 1
    assert runs[0]["id"] == run_id


def test_init_db_migrates_legacy_strategy_column(tmp_path):
    db_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE backtest_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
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

    init_db(db_path)

    with sqlite3.connect(db_path) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(backtest_runs)")
        }
    assert "strategy" in columns


def test_save_run_returns_id_and_list_runs_returns_saved_fields(tmp_path):
    db_path = tmp_path / "saved-run.sqlite3"
    init_db(db_path)

    run_id = save_run(make_run(), db_path)
    runs = list_runs(db_path=db_path)

    assert isinstance(run_id, int)
    assert run_id > 0
    assert len(runs) == 1
    saved_run = runs[0]
    assert saved_run["id"] == run_id
    assert saved_run["strategy"] == "sma_cross"
    assert saved_run["verdict"] == "PASS"
    assert saved_run["passed_count"] == 6
    assert saved_run["total_gates"] == 6
    assert saved_run["final_equity"] == pytest.approx(10500.0)
    assert "metrics_json" not in saved_run


def test_list_runs_orders_newest_first(tmp_path):
    db_path = tmp_path / "ordered-runs.sqlite3"
    init_db(db_path)
    for index in range(3):
        save_run(make_run(price_hash=f"h{index}"), db_path)

    runs = list_runs(db_path=db_path)

    assert [run["price_hash"] for run in runs] == ["h2", "h1", "h0"]


def test_list_runs_respects_limit(tmp_path):
    db_path = tmp_path / "limited-runs.sqlite3"
    init_db(db_path)
    for index in range(5):
        save_run(make_run(price_hash=f"h{index}"), db_path)

    assert len(list_runs(limit=2, db_path=db_path)) == 2
    assert len(list_runs(limit=100, db_path=db_path)) == 5


@pytest.mark.parametrize("limit", [0, -5])
def test_list_runs_clamps_nonpositive_limit_to_one(tmp_path, limit):
    db_path = tmp_path / f"clamped-{limit}.sqlite3"
    init_db(db_path)
    for index in range(3):
        save_run(make_run(price_hash=f"h{index}"), db_path)

    assert len(list_runs(limit=limit, db_path=db_path)) == 1


def test_list_runs_on_empty_database(tmp_path):
    db_path = tmp_path / "empty.sqlite3"
    init_db(db_path)

    assert list_runs(db_path=db_path) == []


def test_save_run_serializes_nested_metrics_as_json(tmp_path):
    db_path = tmp_path / "metrics.sqlite3"
    init_db(db_path)
    metrics = {"profit_factor": 1.5, "nested": {"a": [1, 2, 3]}}
    run_id = save_run(make_run(metrics=metrics), db_path)

    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT metrics_json FROM backtest_runs WHERE id = ?",
            (run_id,),
        ).fetchone()

    assert row is not None
    assert json.loads(row[0]) == metrics
