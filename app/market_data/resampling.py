from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Sequence

from app.market_data.validation import (
    Candle,
    MarketDataValidationError,
    detect_missing_intervals,
)


@dataclass(frozen=True)
class HourlyCandle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    tick_volume: float
    is_closed: bool
    source_minute_count: int


def _source_hour(open_timestamp: datetime) -> datetime:
    return open_timestamp.replace(minute=0, second=0, microsecond=0)


def resample_hourly(candles: Sequence[Candle]) -> list[dict]:
    if not candles:
        return []

    grouped: dict[datetime, list[Candle]] = {}
    for candle in candles:
        if candle.source_open_timestamp is None:
            raise MarketDataValidationError(
                "Hourly resampling requires source opening timestamps"
            )
        hour = _source_hour(candle.source_open_timestamp)
        grouped.setdefault(hour, []).append(candle)

    ordered_hours = sorted(grouped)
    hourly: list[dict] = []
    first_hour = ordered_hours[0]
    last_hour = ordered_hours[-1]

    for hour in ordered_hours:
        minute_candles = sorted(
            grouped[hour],
            key=lambda candle: candle.source_open_timestamp,
        )
        expected_source_minutes = [
            hour + timedelta(minutes=index)
            for index in range(60)
        ]
        source_times = [
            candle.source_open_timestamp
            for candle in minute_candles
        ]
        has_all_expected_minutes = (
            len(source_times) == 60
            and source_times == expected_source_minutes
        )

        if has_all_expected_minutes:
            close_timestamp = hour + timedelta(hours=1)
            hourly.append(
                {
                    "timestamp": close_timestamp.isoformat(),
                    "open": minute_candles[0].open,
                    "high": max(candle.high for candle in minute_candles),
                    "low": min(candle.low for candle in minute_candles),
                    "close": minute_candles[-1].close,
                    "volume": sum(candle.volume for candle in minute_candles),
                    "is_closed": True,
                }
            )
            continue

        is_partial_edge_hour = hour == first_hour or hour == last_hour
        consecutive_prefix = source_times == expected_source_minutes[:len(source_times)]
        consecutive_suffix = (
            source_times
            == expected_source_minutes[60 - len(source_times):]
        )
        if (
            is_partial_edge_hour
            and len(source_times) < 60
            and (consecutive_prefix or consecutive_suffix)
        ):
            hourly.append(
                {
                    "timestamp": (hour + timedelta(hours=1)).isoformat(),
                    "open": minute_candles[0].open,
                    "high": max(candle.high for candle in minute_candles),
                    "low": min(candle.low for candle in minute_candles),
                    "close": minute_candles[-1].close,
                    "volume": sum(candle.volume for candle in minute_candles),
                    "is_closed": False,
                }
            )
    return hourly


def build_1m_payload(candles: Sequence[Candle]) -> list[dict]:
    return [
        {
            "timestamp": candle.timestamp.isoformat(),
            "open": candle.open,
            "high": candle.high,
            "low": candle.low,
            "close": candle.close,
            "volume": candle.volume,
            "is_closed": candle.is_closed,
        }
        for candle in candles
    ]


def build_ashraph_payload(candles: Sequence[Candle]) -> dict:
    return {
        "candles_1m": build_1m_payload(candles),
        "candles_1h": resample_hourly(candles),
    }


def build_import_report(candles: Sequence[Candle]) -> dict:
    hourly = resample_hourly(candles)
    return {
        "volume_semantics": "provider_tick_volume",
        "missing_1m_intervals": detect_missing_intervals(candles),
        "hourly_candle_count": len(hourly),
        "closed_hourly_candle_count": sum(
            candle["is_closed"] for candle in hourly
        ),
        "source_candle_count": len(candles),
    }
