from __future__ import annotations

from typing import Any

from .contracts import WatermarkAuditReport
from .watermark_filter import enforce_order_watermark


class OrderWatermarkGuardService:
    """Enforces point-in-time causality on lunch-rush user click sequences."""

    def __init__(self, skew_guard_ms: int = 500, lookback_window_ms: int = 86_400_000) -> None:
        self.skew_guard_ms = max(0, int(skew_guard_ms))
        self.lookback_window_ms = max(1, int(lookback_window_ms))

    def filter_request_clicks(
        self,
        request_id: str,
        raw_clicks: list[dict[str, Any]],
        order_cutoff_ts: int,
        skew_guard_override_ms: int | None = None,
    ) -> WatermarkAuditReport:
        guard_ms = self.skew_guard_ms if skew_guard_override_ms is None else max(0, int(skew_guard_override_ms))
        return enforce_order_watermark(
            request_id=request_id,
            raw_clicks=raw_clicks,
            order_cutoff_ts=order_cutoff_ts,
            skew_guard_ms=guard_ms,
            lookback_window_ms=self.lookback_window_ms,
        )

    def summarize_leakage_rate(self, reports: list[WatermarkAuditReport]) -> dict[str, Any]:
        total_kept = sum(len(r.accepted_events) for r in reports)
        total_leaked = sum(r.leakage_dropped_count for r in reports)
        total_invalid = sum(r.invalid_ts_count for r in reports)
        denom = total_kept + total_leaked + total_invalid
        leak_ratio = (total_leaked / denom) if denom > 0 else 0.0
        return {
            "requests_checked": len(reports),
            "kept_events": total_kept,
            "leakage_dropped": total_leaked,
            "invalid_dropped": total_invalid,
            "leakage_ratio": round(leak_ratio, 6),
        }
