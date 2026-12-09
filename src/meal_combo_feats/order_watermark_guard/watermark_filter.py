from __future__ import annotations

from typing import Any

from .contracts import WatermarkAuditReport, WatermarkClickEvent, WatermarkViolation


def parse_safe_float(raw: Any, default: float = 0.0) -> float:
    if raw is None:
        return default
    try:
        val = float(raw)
        if val != val:
            return default
        return val
    except (TypeError, ValueError):
        return default


def parse_safe_int(raw: Any, default: int = -1) -> int:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def enforce_order_watermark(
    request_id: str,
    raw_clicks: list[dict[str, Any]],
    order_cutoff_ts: int,
    skew_guard_ms: int = 500,
    lookback_window_ms: int = 86_400_000,
) -> WatermarkAuditReport:
    """Filter click stream strictly before effective watermark (cutoff - skew_guard_ms)."""
    effective_wm = int(order_cutoff_ts) - max(0, int(skew_guard_ms))
    earliest_allowed = int(order_cutoff_ts) - max(1, int(lookback_window_ms))

    candidates: list[WatermarkClickEvent] = []
    violations: list[WatermarkViolation] = []
    leakage_count = 0
    invalid_count = 0
    dedup_count = 0

    for item in raw_clicks:
        dish_id = str(item.get("dish_id") or "").strip()
        event_ts = parse_safe_int(item.get("event_ts"), default=-1)
        if not dish_id or event_ts <= 0:
            invalid_count += 1
            violations.append(
                WatermarkViolation(
                    dish_id=dish_id or "<missing>",
                    event_ts=event_ts,
                    reason="INVALID_EVENT_TIMESTAMP",
                    delta_ms=0,
                )
            )
            continue

        if event_ts > effective_wm:
            leakage_count += 1
            violations.append(
                WatermarkViolation(
                    dish_id=dish_id,
                    event_ts=event_ts,
                    reason="POST_ORDER_LEAKAGE" if event_ts >= order_cutoff_ts else "WITHIN_SKEW_GUARD_WINDOW",
                    delta_ms=event_ts - effective_wm,
                )
            )
            continue

        if event_ts < earliest_allowed:
            invalid_count += 1
            violations.append(
                WatermarkViolation(
                    dish_id=dish_id,
                    event_ts=event_ts,
                    reason="STALE_BEYOND_LOOKBACK",
                    delta_ms=event_ts - earliest_allowed,
                )
            )
            continue

        price_val = parse_safe_float(item.get("combo_price_cents"), default=0.0)
        kcal_val = parse_safe_float(item.get("combo_energy_kcal"), default=0.0)
        taste = str(item.get("primary_taste") or "unknown").strip().lower() or "unknown"
        is_drink = bool(item.get("is_drink", False))
        dwell_ms = max(0.0, parse_safe_float(item.get("dwell_ms"), default=0.0))

        candidates.append(
            WatermarkClickEvent(
                dish_id=dish_id,
                event_ts=event_ts,
                combo_price_cents=price_val,
                combo_energy_kcal=kcal_val,
                primary_taste=taste,
                is_drink=is_drink,
                dwell_ms=dwell_ms,
            )
        )

    candidates.sort(key=lambda ev: (ev.event_ts, ev.dish_id))
    seen_keys: set[tuple[str, int]] = set()
    accepted: list[WatermarkClickEvent] = []
    for ev in candidates:
        key = (ev.dish_id, ev.event_ts)
        if key in seen_keys:
            dedup_count += 1
            continue
        seen_keys.add(key)
        accepted.append(ev)

    return WatermarkAuditReport(
        request_id=request_id,
        order_cutoff_ts=int(order_cutoff_ts),
        effective_watermark_ts=effective_wm,
        accepted_events=accepted,
        rejected_violations=violations,
        leakage_dropped_count=leakage_count,
        invalid_ts_count=invalid_count,
        dedup_dropped_count=dedup_count,
    )
