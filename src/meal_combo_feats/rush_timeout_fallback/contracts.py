from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

BIT_RUSH_TIMEOUT = 1
BIT_PSI_DRIFT = 2
BIT_EMPTY_SEQ = 4
BIT_SCHEMA_BRIDGE = 8


@dataclass(frozen=True)
class FallbackDecision:
    request_id: str
    store_id: str
    schema_digest: str
    downgrade_mask: int
    is_degraded: bool
    fallback_tier: str
    resolved_vector: list[float]
    reasons: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0
    deadline_ms: float = 25.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "store_id": self.store_id,
            "schema_digest": self.schema_digest,
            "downgrade_mask": self.downgrade_mask,
            "is_degraded": self.is_degraded,
            "fallback_tier": self.fallback_tier,
            "resolved_vector": list(self.resolved_vector),
            "reasons": list(self.reasons),
            "elapsed_ms": self.elapsed_ms,
            "deadline_ms": self.deadline_ms,
        }
