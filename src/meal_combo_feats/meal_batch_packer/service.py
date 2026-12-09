from __future__ import annotations

from typing import Sequence

from meal_combo_feats.combo_seq_encoder.contracts import ComboSequenceFeatures
from meal_combo_feats.menu_schema_catalog.contracts import MenuSchemaEdition
from meal_combo_feats.rush_timeout_fallback.contracts import FallbackDecision
from .batch_tensor_ops import assemble_packed_batch, verify_batch1_vs_batch8_parity
from .contracts import BatchParityCheck, PackedMealBatch


class MealBatchPackerService:
    """Packs single or multi-order features with schema_digest-bound slot layout cache."""

    def __init__(self, max_steps: int = 8) -> None:
        self.max_steps = int(max_steps)
        self._active_digest: str | None = None
        self._cache_epoch: int = 0
        self._slot_weights_cache: dict[str, list[float]] = {}

    @property
    def cache_epoch(self) -> int:
        return self._cache_epoch

    def invalidate_on_digest(self, schema_digest: str) -> bool:
        if self._active_digest != schema_digest:
            self._slot_weights_cache.clear()
            self._active_digest = schema_digest
            self._cache_epoch += 1
            return True
        return False

    def _resolve_slot_weights(self, edition: MenuSchemaEdition) -> list[float]:
        self.invalidate_on_digest(edition.schema_digest)
        cached = self._slot_weights_cache.get(edition.schema_digest)
        if cached is not None:
            return cached
        spicy_share = float(edition.taste_histogram.get("spicy", 0.25))
        savory_share = float(edition.taste_histogram.get("savory", 0.35))
        weights = [
            1.15,
            1.05,
            round(0.90 + 0.40 * spicy_share, 6),
            round(0.95 + 0.30 * savory_share, 6),
            1.10,
        ]
        self._slot_weights_cache[edition.schema_digest] = weights
        return weights

    def pack_batch(
        self,
        batch_id: str,
        edition: MenuSchemaEdition,
        sequences: Sequence[ComboSequenceFeatures],
        fallbacks: Sequence[FallbackDecision],
        target_batch_size: int | None = None,
    ) -> PackedMealBatch:
        weights = self._resolve_slot_weights(edition)
        return assemble_packed_batch(
            batch_id=batch_id,
            edition_id=edition.edition_id,
            schema_digest=edition.schema_digest,
            sequences=sequences,
            fallbacks=fallbacks,
            slot_weights=weights,
            target_batch_size=target_batch_size,
            max_steps=self.max_steps,
            cache_epoch=self._cache_epoch,
        )

    def check_parity_batch1_vs_batch8(
        self,
        edition: MenuSchemaEdition,
        seq: ComboSequenceFeatures,
        fb: FallbackDecision,
    ) -> BatchParityCheck:
        b1 = self.pack_batch("parity_b1", edition, [seq], [fb], target_batch_size=1)
        b8 = self.pack_batch("parity_b8", edition, [seq], [fb], target_batch_size=8)
        return verify_batch1_vs_batch8_parity(b1, b8)
