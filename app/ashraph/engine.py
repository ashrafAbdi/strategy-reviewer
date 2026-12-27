from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Iterable, Sequence

from app.models import OHLCVCandle


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Candle timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _validate_candles(candles: Sequence[OHLCVCandle], label: str) -> list[OHLCVCandle]:
    if not candles:
        raise ValueError(f"{label} candles must not be empty")

    timestamps: list[datetime] = []
    for candle in candles:
        timestamp = _utc(candle.timestamp)
        if timestamp in timestamps:
            raise ValueError(f"{label} candles contain duplicate timestamps")
        timestamps.append(timestamp)

        if not all(
            isfinite(value) and value > 0
            for value in (candle.open, candle.high, candle.low, candle.close)
        ):
            raise ValueError(f"{label} OHLC prices must be positive and finite")
        if (
            candle.high < max(candle.open, candle.low, candle.close)
            or candle.low > min(candle.open, candle.high, candle.close)
        ):
            raise ValueError(f"{label} candle has invalid OHLC relationships")

    if timestamps != sorted(timestamps):
        raise ValueError(f"{label} candles must be in chronological order")
    return list(candles)


def _gap_details(
    candles: Sequence[OHLCVCandle],
    interval: timedelta,
) -> tuple[int, list[dict]]:
    missing_count = 0
    gaps: list[dict] = []
    for previous, current in zip(candles, candles[1:]):
        difference = current.timestamp - previous.timestamp
        if difference <= timedelta(0):
            raise ValueError("Candles must be in strictly chronological order")
        if difference > interval:
            count = int(difference // interval) - 1
            if count > 0:
                missing_count += count
                gaps.append(
                    {
                        "after": previous.timestamp.isoformat(),
                        "before": current.timestamp.isoformat(),
                        "missing_candle_count": count,
                    }
                )
    return missing_count, gaps


def _consecutive(previous: OHLCVCandle, current: OHLCVCandle, interval: timedelta) -> bool:
    return current.timestamp - previous.timestamp == interval


def _one_hour_confirmations(
    candles: Sequence[OHLCVCandle],
) -> tuple[list[dict], int, list[str]]:
    confirmations: list[dict] = []
    incomplete_count = 0
    incomplete_timestamps: list[str] = []
    closed = [candle for candle in candles if candle.is_closed]

    incomplete_count = sum(not candle.is_closed for candle in candles)
    incomplete_timestamps = [
        candle.timestamp.isoformat()
        for candle in candles
        if not candle.is_closed
    ]

    for previous, current in zip(closed, closed[1:]):
        if not _consecutive(previous, current, timedelta(hours=1)):
            continue
        if current.low < previous.low and current.close > previous.low:
            confirmations.append(
                {
                    "timestamp": current.timestamp.isoformat(),
                    "direction": "BULLISH",
                    "current_low": current.low,
                    "previous_low": previous.low,
                    "current_close": current.close,
                    "previous_high": previous.high,
                }
            )
        if current.high > previous.high and current.close < previous.high:
            confirmations.append(
                {
                    "timestamp": current.timestamp.isoformat(),
                    "direction": "BEARISH",
                    "current_high": current.high,
                    "previous_high": previous.high,
                    "current_close": current.close,
                    "previous_low": previous.low,
                }
            )
    confirmations.sort(key=lambda item: item["timestamp"])
    return confirmations, incomplete_count, incomplete_timestamps


def _confirmed_swings(
    candles: Sequence[OHLCVCandle],
) -> tuple[list[dict], list[dict]]:
    """Identify strict five-candle pivots.

    Equal highs and equal lows do not form pivots: a swing high requires the
    candidate high to be strictly greater than all four neighboring highs,
    and a swing low requires the candidate low to be strictly lower than all
    four neighboring lows. Liquidity sweeps also use strict comparisons:
    equality with a previous-candle or confirmed-swing level does not qualify.
    """
    swings: list[dict] = []
    confirmations: list[dict] = []
    closed = [candle for candle in candles if candle.is_closed]

    for candidate_index in range(2, len(closed) - 2):
        candidate = closed[candidate_index]
        window = closed[candidate_index - 2:candidate_index + 3]
        confirmed_at = closed[candidate_index + 2].timestamp

        if len(window) != 5 or not all(
            _consecutive(left, right, timedelta(minutes=1))
            for left, right in zip(window, window[1:])
        ):
            continue

        is_swing_low = candidate.low < min(
            candle.low for candle in window if candle is not candidate
        )
        is_swing_high = candidate.high > max(
            candle.high for candle in window if candle is not candidate
        )
        if is_swing_low:
            swing = {
                "type": "SWING_LOW",
                "timestamp": candidate.timestamp.isoformat(),
                "confirmed_at": confirmed_at.isoformat(),
                "price": candidate.low,
            }
            swings.append(swing)
            confirmations.append(swing)
        if is_swing_high:
            swing = {
                "type": "SWING_HIGH",
                "timestamp": candidate.timestamp.isoformat(),
                "confirmed_at": confirmed_at.isoformat(),
                "price": candidate.high,
            }
            swings.append(swing)
            confirmations.append(swing)
    swings.sort(key=lambda item: item["confirmed_at"])
    return swings, confirmations


def _latest_before(items: Iterable[dict], timestamp: datetime, key: str = "timestamp") -> dict | None:
    latest = None
    for item in items:
        item_timestamp = datetime.fromisoformat(item[key].replace("Z", "+00:00"))
        if item_timestamp <= timestamp:
            if latest is None or item_timestamp >= datetime.fromisoformat(
                latest[key].replace("Z", "+00:00")
            ):
                latest = item
    return latest


def run_ashraph(
    candles_1h: Sequence[OHLCVCandle],
    candles_1m: Sequence[OHLCVCandle],
) -> dict:
    """Run the ASHRAPH historical simulation without look-ahead.

    Candle timestamps are exact close timestamps. Incomplete candles are
    reported and excluded from confirmation, sweep, CISD, and swing checks.
    Missing intervals are reported in data_quality and act as sequence breaks;
    the engine does not infer or fabricate any missing OHLCV candle.

    If one 1H candle satisfies both bullish and bearish confirmation rules,
    both confirmations are recorded. Execution is deterministic: for an exact
    timestamp tie, the confirmation selected by `_latest_before` is used; the
    confirmations remain separate events, and no duplicate entry is created by
    recording both levels of a single 1M sweep candle.

    Equal pivot highs/lows and equal sweep-level highs/lows do not qualify;
    only strict pivot and liquidity sweeps are eligible.
    """
    one_hour = _validate_candles(candles_1h, "1h")
    one_minute = _validate_candles(candles_1m, "1m")

    missing_1h_count, missing_1h_gaps = _gap_details(one_hour, timedelta(hours=1))
    missing_1m_count, missing_1m_gaps = _gap_details(one_minute, timedelta(minutes=1))

    confirmations, incomplete_1h_count, incomplete_1h_timestamps = (
        _one_hour_confirmations(one_hour)
    )
    incomplete_1m_count = sum(not candle.is_closed for candle in one_minute)
    incomplete_1m_timestamps = [
        candle.timestamp.isoformat()
        for candle in one_minute
        if not candle.is_closed
    ]
    confirmed_swings, _ = _confirmed_swings(one_minute)

    liquidity_events: list[dict] = []
    entries: list[dict] = []
    completed_trades: list[dict] = []
    ambiguous_trades: list[dict] = []
    unresolved_trades: list[dict] = []
    rejected_setups: list[dict] = []

    active_confirmation: dict | None = None
    latest_swings: list[dict] = []
    pending_sweep: dict | None = None
    active_trade: dict | None = None
    trade_id = 0
    event_id = 0
    last_processed: OHLCVCandle | None = None
    registered_confirmed_swings: set[tuple[str, str, str, float]] = set()

    closed_1m = [candle for candle in one_minute if candle.is_closed]
    for candle in closed_1m:
        timestamp = candle.timestamp

        if last_processed is not None and not _consecutive(
            last_processed, candle, timedelta(minutes=1)
        ):
            if pending_sweep is not None:
                rejected_setups.append(
                    {
                        "timestamp": timestamp.isoformat(),
                        "direction": pending_sweep["direction"],
                        "reason": "CISD sequence interrupted by missing or incomplete 1M data",
                    }
                )
                pending_sweep = None
            if active_trade is not None:
                unresolved_trades.append(
                    {
                        **active_trade,
                        "outcome": "UNRESOLVED",
                        "exit_timestamp": timestamp.isoformat(),
                        "reason": "Outcome candles interrupted by missing or incomplete 1M data",
                    }
                )
                active_trade = None
            last_processed = candle
            continue

        latest_confirmation = _latest_before(confirmations, timestamp)
        if latest_confirmation is not None:
            active_confirmation = latest_confirmation

        for swing in confirmed_swings:
            confirmed_at = datetime.fromisoformat(
                swing["confirmed_at"].replace("Z", "+00:00")
            )
            if confirmed_at <= timestamp:
                swing_key = (
                    swing["type"],
                    swing["timestamp"],
                    swing["confirmed_at"],
                    swing["price"],
                )
                if swing_key in registered_confirmed_swings:
                    continue
                registered_confirmed_swings.add(swing_key)
                latest_swings = [
                    item
                    for item in latest_swings
                    if not (
                        item["type"] == swing["type"]
                        and datetime.fromisoformat(
                            item["timestamp"].replace("Z", "+00:00")
                        )
                        < datetime.fromisoformat(
                            swing["timestamp"].replace("Z", "+00:00")
                        )
                    )
                ]
                latest_swings.append(swing)
        latest_swings.sort(
            key=lambda item: datetime.fromisoformat(
                item["timestamp"].replace("Z", "+00:00")
            )
        )

        if active_trade is not None:
            if timestamp <= datetime.fromisoformat(
                active_trade["entry_timestamp"].replace("Z", "+00:00")
            ):
                last_processed = candle
                continue

            direction = active_trade["direction"]
            target_touched = (
                candle.high >= active_trade["target_price"]
                if direction == "BULLISH"
                else candle.low <= active_trade["target_price"]
            )
            stop_touched = (
                candle.low <= active_trade["stop_loss"]
                if direction == "BULLISH"
                else candle.high >= active_trade["stop_loss"]
            )

            if target_touched and stop_touched:
                ambiguous_trades.append(
                    {
                        **active_trade,
                        "outcome": "AMBIGUOUS",
                        "timestamp": timestamp.isoformat(),
                        "reason": "The stop and target are both touched by the same OHLC candle",
                    }
                )
                active_trade = None
            elif target_touched:
                completed_trades.append(
                    {
                        **active_trade,
                        "outcome": "TARGET",
                        "exit_timestamp": timestamp.isoformat(),
                        "exit_price": active_trade["target_price"],
                    }
                )
                active_trade = None
            elif stop_touched:
                completed_trades.append(
                    {
                        **active_trade,
                        "outcome": "STOP",
                        "exit_timestamp": timestamp.isoformat(),
                        "exit_price": active_trade["stop_loss"],
                    }
                )
                active_trade = None

            last_processed = candle
            continue

        if pending_sweep is not None:
            expected_cisd = pending_sweep["sweep_timestamp_dt"] + timedelta(minutes=1)
            if timestamp != expected_cisd:
                rejected_setups.append(
                    {
                        "timestamp": timestamp.isoformat(),
                        "direction": pending_sweep["direction"],
                        "reason": "CISD candle must be the next consecutive 1M candle",
                    }
                )
                pending_sweep = None
            else:
                qualifies = (
                    candle.close > pending_sweep["sweep_open"]
                    if pending_sweep["direction"] == "BULLISH"
                    else candle.close < pending_sweep["sweep_open"]
                )
                if not qualifies:
                    rejected_setups.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "direction": pending_sweep["direction"],
                            "reason": "CISD equality or wrong-side close",
                        }
                    )
                    pending_sweep = None
                    last_processed = candle
                    continue

                entry_price = candle.close
                risk_distance = abs(entry_price - pending_sweep["stop_loss"])
                if not isfinite(risk_distance) or risk_distance <= 0:
                    rejected_setups.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "direction": pending_sweep["direction"],
                            "reason": "Invalid or zero-risk setup",
                        }
                    )
                    pending_sweep = None
                    last_processed = candle
                    continue

                target_price = (
                    entry_price + (2 * risk_distance)
                    if pending_sweep["direction"] == "BULLISH"
                    else entry_price - (2 * risk_distance)
                )
                trade_id += 1
                trade = {
                    "trade_id": trade_id,
                    "direction": pending_sweep["direction"],
                    "entry_timestamp": timestamp.isoformat(),
                    "entry_price": entry_price,
                    "stop_loss": pending_sweep["stop_loss"],
                    "target_price": target_price,
                    "sweep_timestamp": pending_sweep["sweep_timestamp"],
                    "cisd_timestamp": timestamp.isoformat(),
                    "selected_liquidity_reference": pending_sweep[
                        "selected_liquidity_reference"
                    ],
                    "swept_levels": pending_sweep["swept_levels"],
                }
                entries.append(trade)
                active_trade = trade
                pending_sweep = None
                last_processed = candle
                continue

        if active_confirmation is None or len(closed_1m) < 5:
            last_processed = candle
            continue

        direction = active_confirmation["direction"]
        candle_index = closed_1m.index(candle)
        if candle_index == 0:
            last_processed = candle
            continue

        previous = closed_1m[candle_index - 1]
        relevant_swing = next(
            (
                swing
                for swing in reversed(latest_swings)
                if swing["type"] == (
                    "SWING_LOW" if direction == "BULLISH" else "SWING_HIGH"
                )
                and datetime.fromisoformat(
                    swing["confirmed_at"].replace("Z", "+00:00")
                )
                <= timestamp
            ),
            None,
        )

        swept_levels: list[dict] = []
        if direction == "BULLISH":
            previous_level = previous.low
            qualifies_previous = candle.low < previous_level
            swing_level = relevant_swing["price"] if relevant_swing else None
            qualifies_swing = swing_level is not None and candle.low < swing_level
            if not (qualifies_previous or qualifies_swing):
                last_processed = candle
                continue
            if qualifies_swing:
                swept_levels.append(
                    {
                        "level_type": "CONFIRMED_SWING_LOW",
                        "level_price": swing_level,
                        "selected_reference": True,
                    }
                )
            if qualifies_previous:
                swept_levels.append(
                    {
                        "level_type": "PREVIOUS_CANDLE_LOW",
                        "level_price": previous_level,
                        "selected_reference": not qualifies_swing,
                    }
                )
            stop_loss = candle.low
            selected_reference = (
                "CONFIRMED_SWING_LOW"
                if qualifies_swing
                else "PREVIOUS_CANDLE_LOW"
            )
        else:
            previous_level = previous.high
            qualifies_previous = candle.high > previous_level
            swing_level = relevant_swing["price"] if relevant_swing else None
            qualifies_swing = swing_level is not None and candle.high > swing_level
            if not (qualifies_previous or qualifies_swing):
                last_processed = candle
                continue
            if qualifies_swing:
                swept_levels.append(
                    {
                        "level_type": "CONFIRMED_SWING_HIGH",
                        "level_price": swing_level,
                        "selected_reference": True,
                    }
                )
            if qualifies_previous:
                swept_levels.append(
                    {
                        "level_type": "PREVIOUS_CANDLE_HIGH",
                        "level_price": previous_level,
                        "selected_reference": not qualifies_swing,
                    }
                )
            stop_loss = candle.high
            selected_reference = (
                "CONFIRMED_SWING_HIGH"
                if qualifies_swing
                else "PREVIOUS_CANDLE_HIGH"
            )

        event_id += 1
        event_group = str(event_id)
        for level in swept_levels:
            liquidity_events.append(
                {
                    "event_id": event_group,
                    "timestamp": timestamp.isoformat(),
                    "direction": direction,
                    "level_type": level["level_type"],
                    "level_price": level["level_price"],
                    "selected_reference": level["selected_reference"],
                    "sweep_candle_timestamp": timestamp.isoformat(),
                }
            )

        pending_sweep = {
            "direction": direction,
            "sweep_timestamp": timestamp.isoformat(),
            "sweep_timestamp_dt": timestamp,
            "sweep_open": candle.open,
            "stop_loss": stop_loss,
            "selected_liquidity_reference": selected_reference,
            "swept_levels": swept_levels,
        }
        last_processed = candle

    wins = sum(trade["outcome"] == "TARGET" for trade in completed_trades)
    losses = sum(trade["outcome"] == "STOP" for trade in completed_trades)
    return {
        "strategy": "ASHRAPH",
        "summary": {
            "one_hour_bullish_confirmations": sum(
                item["direction"] == "BULLISH" for item in confirmations
            ),
            "one_hour_bearish_confirmations": sum(
                item["direction"] == "BEARISH" for item in confirmations
            ),
            "liquidity_events": len(liquidity_events),
            "entries": len(entries),
            "completed_trades": len(completed_trades),
            "wins": wins,
            "losses": losses,
            "ambiguous_trades": len(ambiguous_trades),
            "unresolved_trades": len(unresolved_trades),
            "rejected_setups": len(rejected_setups),
        },
        "confirmations": confirmations,
        "liquidity_events": liquidity_events,
        "entries": entries,
        "completed_trades": completed_trades,
        "ambiguous_trades": ambiguous_trades,
        "unresolved_trades": unresolved_trades,
        "rejected_setups": rejected_setups,
        "data_quality": {
            "missing_1h_candle_count": missing_1h_count,
            "missing_1h_intervals": missing_1h_gaps,
            "missing_1m_candle_count": missing_1m_count,
            "missing_1m_intervals": missing_1m_gaps,
            "incomplete_1h_candle_count": incomplete_1h_count,
            "incomplete_1h_timestamps": incomplete_1h_timestamps,
            "incomplete_1m_candle_count": incomplete_1m_count,
            "incomplete_1m_timestamps": incomplete_1m_timestamps,
        },
    }
