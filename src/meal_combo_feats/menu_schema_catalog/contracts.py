from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ScaleSpec:
    mean: float
    std: float

    def to_dict(self) -> dict[str, float]:
        return {"mean": float(self.mean), "std": float(self.std)}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ScaleSpec":
        return cls(
            mean=float(raw.get("mean", 0.0)),
            std=max(float(raw.get("std", 1.0)), 1e-6),
        )


@dataclass(frozen=True)
class MenuSchemaEdition:
    edition_id: str
    revision: int
    effective_start_ts: int
    effective_end_ts: int
    slot_aliases: dict[str, str]
    taste_histogram: dict[str, float]
    price_scale: ScaleSpec
    calorie_scale: ScaleSpec
    schema_digest: str
    is_active: bool = False
    updated_at_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "edition_id": self.edition_id,
            "revision": self.revision,
            "effective_start_ts": self.effective_start_ts,
            "effective_end_ts": self.effective_end_ts,
            "slot_aliases": dict(self.slot_aliases),
            "taste_histogram": dict(self.taste_histogram),
            "price_scale": self.price_scale.to_dict(),
            "calorie_scale": self.calorie_scale.to_dict(),
            "schema_digest": self.schema_digest,
            "is_active": self.is_active,
            "updated_at_ms": self.updated_at_ms,
        }


@dataclass(frozen=True)
class SchemaPublishResult:
    edition: MenuSchemaEdition
    previous_digest: str | None
    changed: bool
    bridged_fields_count: int = 0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "edition": self.edition.to_dict(),
            "previous_digest": self.previous_digest,
            "changed": self.changed,
            "bridged_fields_count": self.bridged_fields_count,
            "notes": list(self.notes),
        }
