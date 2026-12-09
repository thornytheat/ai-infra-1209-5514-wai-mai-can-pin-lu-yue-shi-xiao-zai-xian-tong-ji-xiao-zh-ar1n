from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PackedMealRow:
    request_id: str
    valid_row: bool
    downgrade_mask: int
    feature_vector: list[float]
    masked_step_mean: list[float]
    step_mask: list[int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "valid_row": self.valid_row,
            "downgrade_mask": self.downgrade_mask,
            "feature_vector": list(self.feature_vector),
            "masked_step_mean": list(self.masked_step_mean),
            "step_mask": list(self.step_mask),
        }


@dataclass(frozen=True)
class PackedMealBatch:
    batch_id: str
    edition_id: str
    schema_digest: str
    batch_size: int
    valid_count: int
    cache_epoch: int
    rows: list[PackedMealRow] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "edition_id": self.edition_id,
            "schema_digest": self.schema_digest,
            "batch_size": self.batch_size,
            "valid_count": self.valid_count,
            "cache_epoch": self.cache_epoch,
            "rows": [r.to_dict() for r in self.rows],
        }


@dataclass(frozen=True)
class BatchParityCheck:
    max_abs_diff: float
    within_tolerance: bool
    batch1_vector: list[float]
    batch8_row0_vector: list[float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_abs_diff": self.max_abs_diff,
            "within_tolerance": self.within_tolerance,
            "batch1_vector": list(self.batch1_vector),
            "batch8_row0_vector": list(self.batch8_row0_vector),
        }
