from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class BucketDriftEntry:
    bucket_name: str
    expected_share: float
    actual_share: float
    psi_component: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "bucket_name": self.bucket_name,
            "expected_share": self.expected_share,
            "actual_share": self.actual_share,
            "psi_component": self.psi_component,
        }


@dataclass(frozen=True)
class TastePsiReport:
    schema_digest: str
    edition_id: str
    psi_score: float
    js_divergence: float
    drift_alert: bool
    status: str
    zero_div_guarded: bool
    total_valid_samples: int
    null_samples_skipped: int
    cache_epoch: int
    bucket_breakdown: list[BucketDriftEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_digest": self.schema_digest,
            "edition_id": self.edition_id,
            "psi_score": self.psi_score,
            "js_divergence": self.js_divergence,
            "drift_alert": self.drift_alert,
            "status": self.status,
            "zero_div_guarded": self.zero_div_guarded,
            "total_valid_samples": self.total_valid_samples,
            "null_samples_skipped": self.null_samples_skipped,
            "cache_epoch": self.cache_epoch,
            "bucket_breakdown": [b.to_dict() for b in self.bucket_breakdown],
        }
