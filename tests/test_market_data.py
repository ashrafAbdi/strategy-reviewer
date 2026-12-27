import csv
from datetime import datetime, timedelta, timezone

import pytest

from app.market_data.csv_loader import (
    REQUIRED_COLUMNS,
    load_csv_candles,
)
from app.market_data.resampling import (
    build_ashraph_payload,
    build_import_report,
    resample_hourly,
)
from app.market_data.validation import (
    Candle,
    MarketDataValidationError,
    detect_missing_intervals,
    parse_utc_timestamp,
    source_open_to_close_timestamp,
    validate_candle_sequence,
)
from app.models import ASHRAPHRequest


UTC = timezone.utc


def candle(
    minute: int,
    open: float = 100,
    high: float = 101,
    low: float = 99,
    close: float = 100,
    volume: float = 10,
    hour: int = 10,
) -> Candle:
    source_open = datetime(2025, 1, 1, hour, minute, tzinfo=UTC)
    return Candle(
        timestamp=source_open + timedelta(minutes=1),
        open=open,
        high=high,
        low=low,
        close=close,
        volume=volume,
        source_open_timestamp=source_open,
    )


def write_csv(tmp_path, rows, fieldnames=None):
    path = tmp_path / "market.csv"
    fieldnames = fieldnames or list(REQUIRED_COLUMNS)
    with path.open("w", encoding="utf-8", newline="") as source:
        writer = csv.DictWriter(source, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_open_to_close_timestamp_conversion():
    opening = datetime(2025, 1, 1, 10, 28, tzinfo=UTC)
    assert source_open_to_close_timestamp(opening) == datetime(
        2025, 1, 1, 10, 29, tzinfo=UTC
    )


def test_hour_boundary_close_timestamp():
    opening = datetime(2025, 1, 1, 10, 59, tzinfo=UTC)
    assert source_open_to_close_timestamp(opening) == datetime(
        2025, 1, 1, 11, 0, tzinfo=UTC
    )
    candles = [
        candle(index, open=100 + index, high=105 + index,
               low=95 + index, close=101 + index, volume=index + 1)
        for index in range(60)
    ]
    hourly = resample_hourly(candles)
    assert hourly[0]["timestamp"] == "2025-01-01T11:00:00+00:00"


def test_correct_hourly_ohlc_aggregation():
    candles = [
        candle(
            index,
            open=100 if index == 0 else 101,
            high=150 if index == 30 else 120,
            low=80 if index == 29 else 90,
            close=130 if index == 59 else 110,
            volume=index + 1,
        )
        for index in range(60)
    ]
    hourly = resample_hourly(candles)
    assert len(hourly) == 1
    assert hourly[0]["open"] == 100
    assert hourly[0]["high"] == 150
    assert hourly[0]["low"] == 80
    assert hourly[0]["close"] == 130
    assert hourly[0]["is_closed"] is True


def test_tick_volume_summation_and_metadata():
    candles = [
        candle(index, volume=2)
        for index in range(60)
    ]
    hourly = resample_hourly(candles)
    assert hourly[0]["volume"] == 120

    report = build_import_report(candles)
    assert report["volume_semantics"] == "provider_tick_volume"


def test_missing_minute_invalidates_hourly_aggregation():
    candles = [
        candle(index)
        for index in range(60)
        if index != 30
    ]
    hourly = resample_hourly(candles)
    assert hourly == []


def test_multiple_consecutive_missing_minutes():
    candles = [
        candle(index)
        for index in range(60)
        if index not in (20, 21, 22)
    ]
    gaps = detect_missing_intervals(candles)
    assert gaps
    assert gaps[0]["missing_candle_count"] == 3
    assert resample_hourly(candles) == []


def test_duplicate_source_timestamps(tmp_path):
    rows = [
        {"datetime": "2025-01-01T10:00:00+00:00",
         "open": "100", "high": "101", "low": "99",
         "close": "100", "volume": "10"},
        {"datetime": "2025-01-01T10:00:00+00:00",
         "open": "100", "high": "101", "low": "99",
         "close": "100", "volume": "10"},
    ]
    path = write_csv(tmp_path, rows)
    with pytest.raises(MarketDataValidationError, match="duplicate"):
        load_csv_candles(path)


def test_out_of_order_timestamps(tmp_path):
    rows = [
        {"datetime": "2025-01-01T10:01:00+00:00",
         "open": "100", "high": "101", "low": "99",
         "close": "100", "volume": "10"},
        {"datetime": "2025-01-01T10:00:00+00:00",
         "open": "100", "high": "101", "low": "99",
         "close": "100", "volume": "10"},
    ]
    path = write_csv(tmp_path, rows)
    with pytest.raises(MarketDataValidationError, match="chronological"):
        load_csv_candles(path)


@pytest.mark.parametrize("invalid_row", [
    {"open": "100", "high": "99", "low": "98", "close": "100", "volume": "10"},
    {"open": "100", "high": "101", "low": "102", "close": "100", "volume": "10"},
])
def test_invalid_ohlc_values(tmp_path, invalid_row):
    row = {
        "datetime": "2025-01-01T10:00:00+00:00",
        **invalid_row,
    }
    path = write_csv(tmp_path, [row])
    with pytest.raises(MarketDataValidationError, match="high|low"):
        load_csv_candles(path)


def test_naive_timestamps(tmp_path):
    row = {
        "datetime": "2025-01-01T10:00:00",
        "open": "100", "high": "101", "low": "99",
        "close": "100", "volume": "10",
    }
    path = write_csv(tmp_path, [row])
    with pytest.raises(MarketDataValidationError, match="timezone-aware"):
        load_csv_candles(path)


@pytest.mark.parametrize("column,value", [
    ("open", "nan"),
    ("high", "inf"),
    ("low", "-inf"),
    ("close", "NaN"),
    ("volume", "-1"),
])
def test_non_finite_numeric_or_negative_volume(tmp_path, column, value):
    row = {
        "datetime": "2025-01-01T10:00:00+00:00",
        "open": "100", "high": "101", "low": "99",
        "close": "100", "volume": "10",
    }
    row[column] = value
    path = write_csv(tmp_path, [row])
    with pytest.raises(MarketDataValidationError):
        load_csv_candles(path)


def test_required_columns(tmp_path):
    path = write_csv(
        tmp_path,
        [],
        fieldnames=("datetime", "open", "high", "low", "close"),
    )
    with pytest.raises(MarketDataValidationError, match="missing required"):
        load_csv_candles(path)


def test_partial_first_and_final_hours():
    first_hour = [
        candle(index)
        for index in range(10)
    ]
    first_hour = [
        Candle(
            timestamp=c.source_open_timestamp + timedelta(minutes=1),
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
            is_closed=True,
            source_open_timestamp=c.source_open_timestamp,
        )
        for c in first_hour
    ]
    final_hour = [
        Candle(
            timestamp=datetime(2025, 1, 1, 11, index, tzinfo=UTC)
            + timedelta(minutes=1),
            open=100,
            high=101,
            low=99,
            close=100,
            volume=10,
            is_closed=True,
            source_open_timestamp=datetime(
                2025, 1, 1, 11, index, tzinfo=UTC
            ),
        )
        for index in range(5)
    ]
    hourly = resample_hourly(first_hour + final_hour)
    assert len(hourly) == 2
    assert all(candle["is_closed"] is False for candle in hourly)


def test_gaps_prevent_consecutive_sequence_logic():
    candles = [
        candle(0),
        candle(1),
        candle(3),
        candle(4),
    ]
    gaps = detect_missing_intervals([
        Candle(
            timestamp=c.timestamp,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
            source_open_timestamp=c.source_open_timestamp,
        )
        for c in candles
    ])
    assert gaps[0]["missing_candle_count"] == 1


def test_exact_ashraph_request_compatibility():
    minute_candles = [
        candle(index % 60, hour=10 + index // 60)
        for index in range(120)
    ]
    payload = build_ashraph_payload(minute_candles)
    request = ASHRAPHRequest(
        candles_1m=payload["candles_1m"],
        candles_1h=payload["candles_1h"],
    )
    assert request.candles_1m
    assert len(request.candles_1h) == 2
