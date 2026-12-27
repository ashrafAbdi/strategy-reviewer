from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Iterable, Sequence


@dataclass(frozen=True)
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    is_closed: bool = True
    source_open_timestamp: datetime | None = None


@dataclass(frozen=True)
class MissingInterval:
    after: datetime
    before: datetime
    missing_candle_count: int


class MarketDataValidationError(ValueError):
    pass


def parse_utc_timestamp(value: str) -> datetime:
    text = value.strip()
    if not text:
        raise MarketDataValidationError("datetime is required")
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        timestamp = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise MarketDataValidationError(
            f"Invalid ISO 8601 datetime: {value}"
        ) from error
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise MarketDataValidationError(
            "Candle timestamps must be timezone-aware"
        )
    return timestamp.astimezone(timezone.utc)


def source_open_to_close_timestamp(open_timestamp: datetime) -> datetime:
    return open_timestamp + timedelta(minutes=1)


def validate_candle(candle: Candle) -> Candle:
    if candle.timestamp.tzinfo is None or candle.timestamp.utcoffset() is None:
        raise MarketDataValidationError(
            "Candle timestamps must be timezone-aware"
        )
    timestamp = candle.timestamp.astimezone(timezone.utc)
    if (
        candle.source_open_timestamp is not None
        and (
            candle.source_open_timestamp.tzinfo is None
            or candle.source_open_timestamp.utcoffset() is None
        )
    ):
        raise MarketDataValidationError(
            "Source opening timestamps must be timezone-aware"
        )
    values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        raise MarketDataValidationError(
            "OHLC and volume values must be finite numbers"
        )
    if any(not isfinite(float(value)) for value in values):
        raise MarketDataValidationError(
            "OHLC and volume values must be finite"
        )
    if any(float(value) <= 0 for value in (candle.open, candle.high, candle.low, candle.close)):
        raise MarketDataValidationError(
            "OHLC prices must be positive and finite"
        )
    if not isfinite(candle.volume) or candle.volume < 0:
        raise MarketDataValidationError(
            "Volume must be non-negative and finite"
        )
    if candle.high < max(candle.open, candle.close, candle.low):
        raise MarketDataValidationError(
            "high must be greater than or equal to open, low, and close"
        )
    if candle.low > min(candle.open, candle.close, candle.high):
        raise MarketDataValidationError(
            "low must be less than or equal to open, high, and close"
        )
    return Candle(
        timestamp=timestamp,
        open=float(candle.open),
        high=float(candle.high),
        low=float(candle.low),
        close=float(candle.close),
        volume=float(candle.volume),
        is_closed=candle.is_closed,
        source_open_timestamp=(
            candle.source_open_timestamp.astimezone(timezone.utc)
            if candle.source_open_timestamp is not None
            else None
        ),
    )


def validate_candle_sequence(
    candles: Sequence[Candle],
    interval: timedelta,
) -> list[MissingInterval]:
    previous: Candle | None = None
    timestamps: list[datetime] = []
    missing: list[MissingInterval] = []

    for candle in candles:
        validated = validate_candle(candle)
        if validated.timestamp in timestamps:
            raise MarketDataValidationError(
                "Candles contain duplicate timestamps"
            )
        timestamps.append(validated.timestamp)
        if previous is not None:
            difference = validated.timestamp - previous.timestamp
            if difference <= timedelta(0):
                raise MarketDataValidationError(
                    "Candles must be in chronological order"
                )
            if difference > interval:
                missing_count = int(difference // interval) - 1
                if missing_count > 0:
                    missing.append(
                        MissingInterval(
                            after=previous.timestamp,
                            before=validated.timestamp,
                            missing_candle_count=missing_count,
                        )
                    )
        previous = validated
    return missing


def detect_missing_intervals(
    candles: Sequence[Candle],
    interval: timedelta = timedelta(minutes=1),
) -> list[dict]:
    return [
        {
            "after": gap.after.isoformat(),
            "before": gap.before.isoformat(),
            "missing_candle_count": gap.missing_candle_count,
        }
        for gap in validate_candle_sequence(candles, interval)
    ]
