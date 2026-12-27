import csv
from datetime import timedelta
from pathlib import Path

from app.market_data.validation import (
    Candle,
    MarketDataValidationError,
    parse_utc_timestamp,
    source_open_to_close_timestamp,
    validate_candle,
    validate_candle_sequence,
)


REQUIRED_COLUMNS = ("datetime", "open", "high", "low", "close", "volume")


def _parse_finite_float(row_number: int, column: str, value: str) -> float:
    try:
        return float(value.strip())
    except (AttributeError, TypeError, ValueError) as error:
        raise MarketDataValidationError(
            f"CSV row {row_number}: {column} must be numeric"
        ) from error


def load_csv_candles(
    csv_path: str | Path,
) -> list[Candle]:
    path = Path(csv_path)
    try:
        source = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as error:
        raise MarketDataValidationError(
            f"Could not read CSV file: {path}"
        ) from error

    with source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None:
            raise MarketDataValidationError(
                "CSV file is missing a header row"
            )
        missing_columns = [
            column
            for column in REQUIRED_COLUMNS
            if column not in reader.fieldnames
        ]
        if missing_columns:
            raise MarketDataValidationError(
                "CSV is missing required columns: "
                + ", ".join(missing_columns)
            )

        candles: list[Candle] = []
        source_open_timestamps: list = []
        for row_number, row in enumerate(reader, start=2):
            if row.get("datetime") is None:
                raise MarketDataValidationError(
                    f"CSV row {row_number}: datetime is required"
                )
            source_open = parse_utc_timestamp(row["datetime"])
            if source_open in source_open_timestamps:
                raise MarketDataValidationError(
                    f"CSV row {row_number}: duplicate source timestamp "
                    f"{source_open.isoformat()}"
                )
            source_open_timestamps.append(source_open)

            candle = Candle(
                timestamp=source_open_to_close_timestamp(source_open),
                open=_parse_finite_float(row_number, "open", row["open"]),
                high=_parse_finite_float(row_number, "high", row["high"]),
                low=_parse_finite_float(row_number, "low", row["low"]),
                close=_parse_finite_float(row_number, "close", row["close"]),
                volume=_parse_finite_float(row_number, "volume", row["volume"]),
                is_closed=True,
                source_open_timestamp=source_open,
            )
            candles.append(validate_candle(candle))

    validate_candle_sequence(candles, timedelta(minutes=1))

    return candles

