from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.ashraph.engine import (
    _confirmed_swings,
    _one_hour_confirmations,
    run_ashraph,
)
from app.main import app
from app.models import ASHRAPHRequest, OHLCVCandle


UTC = timezone.utc


def candle(
    timestamp: datetime,
    open: float,
    high: float,
    low: float,
    close: float,
    is_closed: bool = True,
) -> OHLCVCandle:
    return OHLCVCandle(
        timestamp=timestamp,
        open=open,
        high=high,
        low=low,
        close=close,
        volume=100,
        is_closed=is_closed,
    )


def minute_candle(
    start: datetime,
    index: int,
    open: float,
    high: float,
    low: float,
    close: float,
    is_closed: bool = True,
) -> OHLCVCandle:
    return candle(
        start + timedelta(minutes=index),
        open,
        high,
        low,
        close,
        is_closed,
    )


def hourly_candles(start: datetime) -> tuple[list[OHLCVCandle], list[OHLCVCandle]]:
    bullish = [
        candle(start, 105, 110, 100, 105),
        candle(start + timedelta(hours=1), 99, 108, 99, 101),
    ]
    bearish = [
        candle(start, 105, 110, 100, 105),
        candle(start + timedelta(hours=1), 112, 112, 101, 109),
    ]
    return bullish, bearish


def test_bullish_one_hour_confirmation():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    bullish, _ = hourly_candles(start)
    confirmations, _, _ = _one_hour_confirmations(bullish)
    assert confirmations[0]["direction"] == "BULLISH"
    assert confirmations[0]["previous_low"] == 100
    assert confirmations[0]["current_close"] == 101


def test_bearish_one_hour_confirmation():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    _, bearish = hourly_candles(start)
    confirmations, _, _ = _one_hour_confirmations(bearish)
    assert confirmations[0]["direction"] == "BEARISH"
    assert confirmations[0]["previous_high"] == 110
    assert confirmations[0]["current_close"] == 109


def test_equal_sweep_level_is_not_confirmed():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    bullish, _ = hourly_candles(start)
    bullish[1].low = 100
    bullish[1].close = 100
    confirmations, _, _ = _one_hour_confirmations(bullish)
    assert confirmations == []


def test_candle_satisfying_both_hourly_confirmations_records_both():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    candles = [
        candle(start, 105, 110, 100, 105),
        candle(start + timedelta(hours=1), 105, 111, 99, 105),
    ]
    confirmations, _, _ = _one_hour_confirmations(candles)
    assert {confirmation["direction"] for confirmation in confirmations} == {
        "BULLISH",
        "BEARISH",
    }


def test_confirmed_swing_low_after_two_right_candles():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    candles = [
        minute_candle(start, index, 105, 106, low, 105)
        for index, low in enumerate([100, 101, 90, 101, 102])
    ]
    swings, _ = _confirmed_swings(candles)
    lows = [swing for swing in swings if swing["type"] == "SWING_LOW"]
    assert len(lows) == 1
    assert lows[0]["price"] == 90
    assert lows[0]["confirmed_at"] == candles[4].timestamp.isoformat()


def test_confirmed_swing_high_after_two_right_candles():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    candles = [
        minute_candle(start, index, 100, high, 98, 99)
        for index, high in enumerate([100, 101, 120, 102, 103])
    ]
    swings, _ = _confirmed_swings(candles)
    highs = [swing for swing in swings if swing["type"] == "SWING_HIGH"]
    assert len(highs) == 1
    assert highs[0]["price"] == 120


def test_equal_pivot_highs_and_lows_do_not_form_pivots():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    equal_lows = [
        minute_candle(start, index, 105, 106, 90 if index == 2 else 90, 105)
        for index in range(5)
    ]
    equal_highs = [
        minute_candle(start, index, 105, 120 if index == 2 else 120, 98, 105)
        for index in range(5)
    ]
    swings_low, _ = _confirmed_swings(equal_lows)
    swings_high, _ = _confirmed_swings(equal_highs)
    assert not any(swing["type"] == "SWING_LOW" for swing in swings_low)
    assert not any(swing["type"] == "SWING_HIGH" for swing in swings_high)


def test_swing_is_not_confirmed_before_two_right_candles():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    candles = [
        minute_candle(start, index, 105, 106, low, 105)
        for index, low in enumerate([100, 101, 90, 101])
    ]
    swings, _ = _confirmed_swings(candles)
    assert not any(swing["type"] == "SWING_LOW" for swing in swings)


def test_newest_confirmed_swing_selected_and_old_swing_has_no_age_limit():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    lows = [100, 101, 90, 101, 102, 103, 80, 103, 104]
    candles = [
        minute_candle(start, index, 105, 106, low, 105)
        for index, low in enumerate(lows)
    ]
    swings, _ = _confirmed_swings(candles)
    swing_lows = [swing for swing in swings if swing["type"] == "SWING_LOW"]
    assert [swing["price"] for swing in swing_lows] == [90, 80]

    old_swings, _ = _confirmed_swings(
        candles[:6]
        + [
            minute_candle(start, index, 105, 106, 99, 105)
            for index in range(6, 100)
        ]
    )
    old_lows = [swing for swing in old_swings if swing["type"] == "SWING_LOW"]
    assert old_lows[0]["price"] == 90


def test_no_confirmed_swing_available():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    candles = [
        minute_candle(start, index, 100, 102, 99, 101)
        for index in range(5)
    ]
    swings, _ = _confirmed_swings(candles)
    assert swings == []


def test_bullish_previous_candle_sweep_entry_at_cisd_close_and_target():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, 0, 100, 101, 100, 100),
        minute_candle(start_1m, 1, 100, 101, 100, 100),
        minute_candle(start_1m, 2, 100, 102, 100, 101),
        minute_candle(start_1m, 3, 101, 103, 100, 102),
        minute_candle(start_1m, 4, 101, 103, 100, 102),
        minute_candle(start_1m, 5, 102, 103, 97, 103),
        minute_candle(start_1m, 6, 103, 104, 102, 104),
        minute_candle(start_1m, 7, 104, 106, 103, 105),
        minute_candle(start_1m, 8, 105, 107, 104, 106),
        minute_candle(start_1m, 9, 106, 108, 105, 107),
        minute_candle(start_1m, 10, 107, 109, 106, 108),
        minute_candle(start_1m, 11, 118, 120, 118, 119),
    ]
    result = run_ashraph(h1, m1)
    assert result["summary"]["entries"] == 1
    entry = result["entries"][0]
    assert entry["direction"] == "BULLISH"
    assert entry["entry_price"] == 104
    assert entry["stop_loss"] == 97
    assert entry["target_price"] == 118
    assert result["completed_trades"][0]["outcome"] == "TARGET"


def test_bearish_cisd_and_stop_outcome():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 112, 112, 101, 109),
    ]
    m1 = [
        minute_candle(start_1m, i, 100, 101, 99, 100)
        for i in range(5)
    ]
    m1 += [
        minute_candle(start_1m, 5, 101, 112, 100, 111),
        minute_candle(start_1m, 6, 111, 112, 98, 99),
        minute_candle(start_1m, 7, 99, 113, 97, 98),
    ]
    result = run_ashraph(h1, m1)
    assert result["summary"]["entries"] == 1
    entry = result["entries"][0]
    assert entry["direction"] == "BEARISH"
    assert entry["entry_price"] == 99
    assert entry["stop_loss"] == 112
    assert entry["target_price"] == 73
    assert result["completed_trades"][0]["outcome"] == "STOP"


def test_both_levels_swept_records_two_events_with_swing_priority():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, 0, 100, 101, 100, 100),
        minute_candle(start_1m, 1, 100, 101, 95, 100),
        minute_candle(start_1m, 2, 100, 101, 94, 100),
        minute_candle(start_1m, 3, 100, 101, 96, 100),
        minute_candle(start_1m, 4, 100, 101, 97, 100),
        minute_candle(start_1m, 5, 100, 101, 93, 100),
        minute_candle(start_1m, 6, 100, 102, 92, 101),
    ]
    result = run_ashraph(h1, m1)
    events = [
        event
        for event in result["liquidity_events"]
        if event["timestamp"] == m1[5].timestamp.isoformat()
    ]
    assert {event["level_type"] for event in events} >= {
        "CONFIRMED_SWING_LOW",
        "PREVIOUS_CANDLE_LOW",
    }
    assert sum(event["selected_reference"] for event in events) == 1
    assert next(
        event for event in events if event["level_type"] == "CONFIRMED_SWING_LOW"
    )["selected_reference"]


def test_cisd_equality_rejected():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, i, 100, 101, 99, 100)
        for i in range(5)
    ]
    m1 += [
        minute_candle(start_1m, 5, 100, 101, 98, 100),
        minute_candle(start_1m, 6, 100, 101, 99, 100),
    ]
    result = run_ashraph(h1, m1)
    assert result["summary"]["entries"] == 0
    assert any("CISD" in rejection["reason"] for rejection in result["rejected_setups"])


def test_sweep_before_confirmation_closes_is_invalid():
    start_1h = datetime(2025, 1, 1, 9, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1h, i, 100, 101, 98, 100)
        for i in range(5)
    ]
    result = run_ashraph(h1, m1)
    assert result["summary"]["entries"] == 0
    assert result["liquidity_events"] == []


def test_sweep_exactly_at_hour_confirmation_close_is_allowed():
    start_1h = datetime(2025, 1, 1, 9, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 9, 55, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, index, 100, 106, low, 105)
        for index, low in enumerate([100, 100, 99, 100, 100, 98, 100])
    ]
    result = run_ashraph(h1, m1)
    boundary_timestamp = (start_1h + timedelta(hours=1)).isoformat()
    assert any(
        event["timestamp"] == boundary_timestamp
        for event in result["liquidity_events"]
    )


def test_zero_risk_rejected():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, i, 100, 101, 99, 100)
        for i in range(5)
    ]
    m1 += [
        minute_candle(start_1m, 5, 100, 101, 99, 100),
        minute_candle(start_1m, 6, 100, 101, 99, 100),
    ]
    result = run_ashraph(h1, m1)
    assert result["summary"]["entries"] == 0


def test_stop_target_ambiguity_not_counted_as_completed():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, i, 100, 101, 99, 100)
        for i in range(5)
    ]
    m1 += [
        minute_candle(start_1m, 5, 100, 101, 98, 100),
        minute_candle(start_1m, 6, 100, 102, 97, 101),
        minute_candle(start_1m, 7, 101, 120, 97, 119),
    ]
    result = run_ashraph(h1, m1)
    assert len(result["entries"]) == 1
    assert result["summary"]["completed_trades"] == 0
    assert len(result["ambiguous_trades"]) == 1


def test_cisd_intrabar_high_low_cannot_touch_stop_or_target_before_close():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, 0, 100, 101, 100, 100),
        minute_candle(start_1m, 1, 100, 101, 100, 100),
        minute_candle(start_1m, 2, 100, 102, 100, 101),
        minute_candle(start_1m, 3, 101, 103, 100, 102),
        minute_candle(start_1m, 4, 101, 103, 100, 102),
        minute_candle(start_1m, 5, 102, 103, 97, 103),
        minute_candle(start_1m, 6, 103, 120, 96, 104),
        minute_candle(start_1m, 7, 104, 106, 103, 105),
    ]
    result = run_ashraph(h1, m1)
    assert len(result["entries"]) == 1
    assert result["entries"][0]["entry_timestamp"] == m1[6].timestamp.isoformat()
    assert result["entries"][0]["entry_price"] == m1[6].close
    assert result["summary"]["completed_trades"] == 0
    assert result["ambiguous_trades"] == []


def test_no_double_counting_entries():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    h1 = [
        candle(start_1h, 105, 110, 100, 105),
        candle(start_1h + timedelta(hours=1), 99, 108, 99, 101),
    ]
    m1 = [
        minute_candle(start_1m, i, 100, 101, 99, 100)
        for i in range(5)
    ]
    m1 += [
        minute_candle(start_1m, 5, 100, 101, 98, 101),
        minute_candle(start_1m, 6, 101, 102, 97, 102),
        minute_candle(start_1m, 7, 102, 103, 96, 103),
        minute_candle(start_1m, 8, 103, 104, 95, 104),
    ]
    result = run_ashraph(h1, m1)
    assert len(result["entries"]) <= 1


def test_no_future_candle_used_for_swing_confirmation():
    start = datetime(2025, 1, 1, 9, tzinfo=UTC)
    candles = [
        minute_candle(start, 0, 100, 102, 100, 101),
        minute_candle(start, 1, 105, 106, 101, 105),
        minute_candle(start, 2, 100, 102, 90, 101),
        minute_candle(start, 3, 105, 106, 101, 105),
    ]
    swings, _ = _confirmed_swings(candles)
    assert swings == []


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValidationError):
        ASHRAPHRequest(
            candles_1h=[
                OHLCVCandle(timestamp=datetime(2025, 1, 1, 9), open=100, high=101, low=99, close=100),
                OHLCVCandle(timestamp=datetime(2025, 1, 1, 10), open=100, high=101, low=99, close=100),
            ],
            candles_1m=[
                OHLCVCandle(timestamp=datetime(2025, 1, 1, 11, minute=index), open=100, high=101, low=99, close=100)
                for index in range(5)
            ],
        )


def test_equivalent_timezone_aware_timestamps_normalize_to_utc():
    utc = timezone.utc
    eastern = timezone(timedelta(hours=-5))
    request = ASHRAPHRequest(
        candles_1h=[
            OHLCVCandle(timestamp=datetime(2025, 1, 1, 9, tzinfo=utc), open=100, high=101, low=99, close=100),
            OHLCVCandle(timestamp=datetime(2025, 1, 1, 5, tzinfo=eastern), open=100, high=102, low=98, close=101),
        ],
        candles_1m=[
            OHLCVCandle(timestamp=datetime(2025, 1, 1, 11, minute=index, tzinfo=utc), open=100, high=101, low=99, close=100)
            for index in range(5)
        ],
    )
    assert all(
        candle.timestamp.tzinfo is utc
        for candle in request.candles_1h + request.candles_1m
    )
    assert request.candles_1h[1].timestamp == datetime(
        2025, 1, 1, 10, tzinfo=utc
    )


def test_ashraph_api_contract():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    payload = {
        "candles_1h": [
            {
                "timestamp": start_1h.isoformat(),
                "open": 105,
                "high": 110,
                "low": 100,
                "close": 105,
                "volume": 100,
            },
            {
                "timestamp": (start_1h + timedelta(hours=1)).isoformat(),
                "open": 99,
                "high": 108,
                "low": 99,
                "close": 101,
                "volume": 100,
            },
        ],
        "candles_1m": [
            {
                "timestamp": (start_1m + timedelta(minutes=index)).isoformat(),
                "open": 100,
                "high": 101,
                "low": 99,
                "close": 100,
                "volume": 100,
            }
            for index in range(5)
        ],
    }
    response = TestClient(app).post("/ashraph/simulate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["strategy"] == "ASHRAPH"
    assert "summary" in body
    assert "confirmations" in body
    assert "liquidity_events" in body


def test_api_missing_1h_candle_no_confirmation_or_entry():
    start_1h = datetime(2025, 1, 1, 9, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    payload = {
        "candles_1h": [
            {"timestamp": start_1h.isoformat(), "open": 105, "high": 110, "low": 100, "close": 105},
            {"timestamp": (start_1h + timedelta(hours=2)).isoformat(), "open": 99, "high": 108, "low": 99, "close": 101},
        ],
        "candles_1m": [
            {"timestamp": (start_1m + timedelta(minutes=index)).isoformat(), "open": 100, "high": 101, "low": 98, "close": 100}
            for index in range(5)
        ],
    }
    response = TestClient(app).post("/ashraph/simulate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["confirmations"] == []
    assert body["entries"] == []
    assert body["data_quality"]["missing_1h_candle_count"] == 1


def test_api_incomplete_1h_candle_no_confirmation_or_entry():
    start_1h = datetime(2025, 1, 1, 9, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    payload = {
        "candles_1h": [
            {"timestamp": start_1h.isoformat(), "open": 105, "high": 110, "low": 100, "close": 105},
            {"timestamp": (start_1h + timedelta(hours=1)).isoformat(), "open": 99, "high": 108, "low": 99, "close": 101, "is_closed": False},
        ],
        "candles_1m": [
            {"timestamp": (start_1m + timedelta(minutes=index)).isoformat(), "open": 100, "high": 101, "low": 98, "close": 100}
            for index in range(5)
        ],
    }
    response = TestClient(app).post("/ashraph/simulate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["confirmations"] == []
    assert body["entries"] == []
    assert body["data_quality"]["incomplete_1h_candle_count"] == 1


def test_api_missing_1m_candle_no_entry_across_gap():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    payload = {
        "candles_1h": [
            {"timestamp": start_1h.isoformat(), "open": 105, "high": 110, "low": 100, "close": 105},
            {"timestamp": (start_1h + timedelta(hours=1)).isoformat(), "open": 99, "high": 108, "low": 99, "close": 101},
        ],
        "candles_1m": [
            {"timestamp": (start_1m + timedelta(minutes=minute)).isoformat(), "open": 100, "high": 101, "low": 98, "close": 100}
            for minute in (0, 1, 3, 4, 5)
        ],
    }
    response = TestClient(app).post("/ashraph/simulate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["entries"] == []
    assert body["data_quality"]["missing_1m_candle_count"] == 1


def test_api_incomplete_1m_candle_no_sweep_or_entry():
    start_1h = datetime(2025, 1, 1, 8, tzinfo=UTC)
    start_1m = datetime(2025, 1, 1, 10, tzinfo=UTC)
    payload = {
        "candles_1h": [
            {"timestamp": start_1h.isoformat(), "open": 105, "high": 110, "low": 100, "close": 105},
            {"timestamp": (start_1h + timedelta(hours=1)).isoformat(), "open": 99, "high": 108, "low": 99, "close": 101},
        ],
        "candles_1m": [
            {"timestamp": (start_1m + timedelta(minutes=index)).isoformat(), "open": 100, "high": 101, "low": 98, "close": 100, "is_closed": index != 5}
            for index in range(6)
        ],
    }
    response = TestClient(app).post("/ashraph/simulate", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["liquidity_events"] == []
    assert body["entries"] == []
    assert body["data_quality"]["incomplete_1m_candle_count"] == 1
