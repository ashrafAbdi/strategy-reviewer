
from math import isfinite
from datetime import datetime, timezone
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    close_prices: list[float] = Field(
        min_length=2,
        max_length=10000,
    )

    @field_validator("close_prices")
    @classmethod
    def validate_close_prices(cls, prices: list[float]) -> list[float]:
        if any(not isfinite(price) or price <= 0 for price in prices):
            raise ValueError(
                "close_prices must contain only positive finite prices"
            )
        return prices

    fast_period: int = Field(default=10, ge=1)
    slow_period: int = Field(default=30, ge=2)
    strategy: Literal["sma_cross", "rsi_reversion", "breakout"] = "sma_cross"
    rsi_period: int = Field(default=14, ge=2)
    oversold: float = Field(default=30.0, ge=0, le=100)
    overbought: float = Field(default=70.0, ge=0, le=100)
    lookback: int = Field(default=20, ge=2)

    initial_cash: float = Field(default=10000.0, gt=0)
    risk_free_rate: float = 0.0
    risk_per_trade: float = Field(default=0.01, gt=0, lt=1)
    fee_bps: float = Field(default=0.0, ge=0, le=1000)
    slippage_bps: float = Field(default=0.0, ge=0, le=1000)

    @field_validator("risk_free_rate", "risk_per_trade")
    @classmethod
    def validate_risk_values(cls, value: float) -> float:
        if not isfinite(value):
            raise ValueError("Risk parameters must be finite")
        return value

    @field_validator("risk_free_rate", "risk_per_trade", mode="before")
    @classmethod
    def validate_risk_types(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Risk parameters must be finite")
        return value

    @field_validator("fee_bps", "slippage_bps")
    @classmethod
    def validate_cost_values(cls, value: float) -> float:
        if not isfinite(value):
            raise ValueError("Cost values must be finite")
        return value

    @field_validator("fee_bps", "slippage_bps", mode="before")
    @classmethod
    def validate_cost_types(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Cost values must be finite")
        return value

    @model_validator(mode="after")
    def validate_combined_costs(self) -> "BacktestRequest":
        if self.fee_bps + self.slippage_bps >= 10_000:
            raise ValueError("Combined costs must be below 10,000 bps")
        return self

    @model_validator(mode="after")
    def validate_rsi_thresholds(self) -> "BacktestRequest":
        if self.oversold >= self.overbought:
            raise ValueError("oversold must be smaller than overbought")
        return self

    @model_validator(mode="after")
    def validate_sma_periods(self) -> "BacktestRequest":
        if self.strategy == "sma_cross" and self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be smaller than slow_period.")
        return self


class WalkForwardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    close_prices: list[float] = Field(
        min_length=3,
        max_length=10000,
    )

    fast_periods: list[int] = Field(
        min_length=1,
        max_length=100,
    )

    slow_periods: list[int] = Field(
        min_length=1,
        max_length=100,
    )

    is_window: int = Field(ge=2, le=9999)
    oos_window: int = Field(ge=1, le=9999)

    initial_cash: float = Field(default=10000.0, gt=0)
    risk_free_rate: float = 0.0
    risk_per_trade: float = Field(default=0.01, gt=0, lt=1)

    fee_bps: float = Field(default=0.0, ge=0, le=1000)
    slippage_bps: float = Field(default=0.0, ge=0, le=1000)

    @field_validator("close_prices", mode="before")
    @classmethod
    def validate_close_price_types(cls, prices: object) -> object:
        if isinstance(prices, list) and any(
            isinstance(price, bool) or not isinstance(price, (int, float))
            for price in prices
        ):
            raise ValueError("close_prices must contain only positive finite prices")
        return prices

    @field_validator("close_prices")
    @classmethod
    def validate_close_prices(cls, prices: list[float]) -> list[float]:
        if any(not isfinite(price) or price <= 0 for price in prices):
            raise ValueError(
                "close_prices must contain only positive finite prices"
            )
        return prices

    @field_validator("fast_periods", "slow_periods")
    @classmethod
    def validate_periods(cls, periods: list[int]) -> list[int]:
        if any(isinstance(period, bool) or not isinstance(period, int) or period <= 0 for period in periods):
            raise ValueError("All SMA periods must be positive integers")
        return periods

    @field_validator("fast_periods", "slow_periods", mode="before")
    @classmethod
    def validate_period_types(cls, periods: object) -> object:
        if isinstance(periods, list) and any(
            isinstance(period, bool) or not isinstance(period, int)
            for period in periods
        ):
            raise ValueError("All SMA periods must be positive integers")
        return periods

    @field_validator("is_window", "oos_window", mode="before")
    @classmethod
    def validate_window_types(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Window sizes must be positive integers")
        return value

    @field_validator("initial_cash")
    @classmethod
    def validate_initial_cash(cls, value: float) -> float:
        if not isfinite(value) or value <= 0:
            raise ValueError("initial_cash must be positive and finite")
        return value

    @field_validator("initial_cash", mode="before")
    @classmethod
    def validate_initial_cash_type(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("initial_cash must be positive and finite")
        return value

    @field_validator("risk_free_rate", "risk_per_trade")
    @classmethod
    def validate_risk_values(cls, value: float) -> float:
        if not isfinite(value):
            raise ValueError("Risk parameters must be finite")
        return value

    @field_validator("risk_free_rate", mode="before")
    @classmethod
    def validate_risk_types(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Risk parameters must be finite")
        return value

    @field_validator("fee_bps", "slippage_bps")
    @classmethod
    def validate_cost_values(cls, value: float) -> float:
        if not isfinite(value):
            raise ValueError("Cost values must be finite")
        return value

    @field_validator("fee_bps", "slippage_bps", mode="before")
    @classmethod
    def validate_cost_types(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Cost values must be finite")
        return value

    @model_validator(mode="after")
    def validate_combined_costs(self) -> "WalkForwardRequest":
        if self.fee_bps + self.slippage_bps >= 10_000:
            raise ValueError("Combined costs must be below 10,000 bps")
        return self

    @model_validator(mode="after")
    def validate_period_combinations(self) -> "WalkForwardRequest":
        if not any(
            fast < slow
            for fast in self.fast_periods
            for slow in self.slow_periods
        ):
            raise ValueError(
                "At least one valid fast/slow SMA pair is required"
            )
        return self


class BacktestResponse(BaseModel):
    initial_cash: float
    final_equity: float
    total_return: float
    total_trades: int
    trade_pnls: list[float]
    equity_curve: list[float]
    metrics: dict
    review: dict


class OHLCVCandle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    is_closed: bool = True

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Candle timestamps must be timezone-aware")
        return value.astimezone(timezone.utc)

    @field_validator("open", "high", "low", "close", "volume", mode="before")
    @classmethod
    def validate_numeric_types(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("OHLCV values must be finite numbers")
        return value

    @field_validator("open", "high", "low", "close")
    @classmethod
    def validate_prices(cls, value: float) -> float:
        if not isfinite(value) or value <= 0:
            raise ValueError("OHLC prices must be positive and finite")
        return value

    @field_validator("volume")
    @classmethod
    def validate_volume(cls, value: float) -> float:
        if not isfinite(value) or value < 0:
            raise ValueError("Volume must be non-negative and finite")
        return value

    @model_validator(mode="after")
    def validate_ohlc_relationships(self) -> "OHLCVCandle":
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be greater than or equal to open, low, and close")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be less than or equal to open, high, and close")
        return self


class ASHRAPHRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candles_1h: list[OHLCVCandle] = Field(min_length=2)
    candles_1m: list[OHLCVCandle] = Field(min_length=5)

    @model_validator(mode="after")
    def validate_ordering(self) -> "ASHRAPHRequest":
        for label, candles in (
            ("1h", self.candles_1h),
            ("1m", self.candles_1m),
        ):
            timestamps = [candle.timestamp for candle in candles]
            if len(set(timestamps)) != len(timestamps):
                raise ValueError(f"{label} candles contain duplicate timestamps")
            if timestamps != sorted(timestamps):
                raise ValueError(f"{label} candles must be in chronological order")
        return self