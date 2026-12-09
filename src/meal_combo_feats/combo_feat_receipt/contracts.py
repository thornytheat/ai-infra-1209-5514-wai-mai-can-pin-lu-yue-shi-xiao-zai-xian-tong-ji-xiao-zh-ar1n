from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ComboReceiptRecord:
    event_seq: int
    request_id: str
    store_id: str
    edition_id: str
    schema_digest: str
    downgrade_mask: int
    leakage_dropped: int
    psi_score: float
    cache_epoch: int
    fallback_tier: str
    feature_vector: list[float]
    recorded_at_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_seq": self.event_seq,
            "request_id": self.request_id,
            "store_id": self.store_id,
            "edition_id": self.edition_id,
            "schema_digest": self.schema_digest,
            "downgrade_mask": self.downgrade_mask,
            "leakage_dropped": self.leakage_dropped,
            "psi_score": self.psi_score,
            "cache_epoch": self.cache_epoch,
            "fallback_tier": self.fallback_tier,
            "feature_vector": list(self.feature_vector),
            "recorded_at_ms": self.recorded_at_ms,
        }


@dataclass(frozen=True)
class ReceiptSummaryStats:
    total_events: int
    degraded_events: int
    total_leakage_dropped: int
    distinct_digests: list[str] = field(default_factory=list)
    tier_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_events": self.total_events,
            "degraded_events": self.degraded_events,
            "total_leakage_dropped": self.total_leakage_dropped,
            "distinct_digests": list(self.distinct_digests),
            "tier_counts": dict(self.tier_counts),
        }
