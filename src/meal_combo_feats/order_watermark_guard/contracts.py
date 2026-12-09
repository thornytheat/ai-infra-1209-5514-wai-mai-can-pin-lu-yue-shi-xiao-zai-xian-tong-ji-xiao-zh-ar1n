from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class WatermarkClickEvent:
    dish_id: str
    event_ts: int
    combo_price_cents: float
    combo_energy_kcal: float
    primary_taste: str
    is_drink: bool
    dwell_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "dish_id": self.dish_id,
            "event_ts": self.event_ts,
            "combo_price_cents": self.combo_price_cents,
            "combo_energy_kcal": self.combo_energy_kcal,
            "primary_taste": self.primary_taste,
            "is_drink": self.is_drink,
            "dwell_ms": self.dwell_ms,
        }


@dataclass(frozen=True)
class WatermarkViolation:
    dish_id: str
    event_ts: int
    reason: str
    delta_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "dish_id": self.dish_id,
            "event_ts": self.event_ts,
            "reason": self.reason,
            "delta_ms": self.delta_ms,
        }


@dataclass(frozen=True)
class WatermarkAuditReport:
    request_id: str
    order_cutoff_ts: int
    effective_watermark_ts: int
    accepted_events: list[WatermarkClickEvent]
    rejected_violations: list[WatermarkViolation] = field(default_factory=list)
    leakage_dropped_count: int = 0
    invalid_ts_count: int = 0
    dedup_dropped_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "order_cutoff_ts": self.order_cutoff_ts,
            "effective_watermark_ts": self.effective_watermark_ts,
            "accepted_events": [ev.to_dict() for ev in self.accepted_events],
            "rejected_violations": [v.to_dict() for v in self.rejected_violations],
            "leakage_dropped_count": self.leakage_dropped_count,
            "invalid_ts_count": self.invalid_ts_count,
            "dedup_dropped_count": self.dedup_dropped_count,
        }
