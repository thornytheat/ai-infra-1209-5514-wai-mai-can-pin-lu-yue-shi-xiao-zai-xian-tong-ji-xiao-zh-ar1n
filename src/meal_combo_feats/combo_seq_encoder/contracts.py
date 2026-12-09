from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EncodedDishStep:
    dish_id: str
    price_z: float
    calorie_z: float
    taste_index: int
    is_drink_flag: float
    recency_weight: float

    def as_vector(self) -> list[float]:
        return [
            self.price_z,
            self.calorie_z,
            float(self.taste_index),
            self.is_drink_flag,
            self.recency_weight,
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dish_id": self.dish_id,
            "price_z": self.price_z,
            "calorie_z": self.calorie_z,
            "taste_index": self.taste_index,
            "is_drink_flag": self.is_drink_flag,
            "recency_weight": self.recency_weight,
        }


@dataclass(frozen=True)
class ComboSequenceFeatures:
    request_id: str
    edition_id: str
    schema_digest: str
    step_vectors: list[EncodedDishStep]
    summary_vector: list[float]
    seq_len: int
    cache_hit: bool
    cache_epoch: int
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "edition_id": self.edition_id,
            "schema_digest": self.schema_digest,
            "step_vectors": [s.to_dict() for s in self.step_vectors],
            "summary_vector": list(self.summary_vector),
            "seq_len": self.seq_len,
            "cache_hit": self.cache_hit,
            "cache_epoch": self.cache_epoch,
            "notes": list(self.notes),
        }
