from __future__ import annotations

from typing import Sequence

from meal_combo_feats.menu_schema_catalog.contracts import MenuSchemaEdition
from meal_combo_feats.order_watermark_guard.contracts import WatermarkClickEvent
from .contracts import ComboSequenceFeatures
from .sequence_encoder import encode_combo_sequence


class ComboSeqEncoderService:
    """Encodes combo click sequences with schema_digest-keyed projection cache."""

    def __init__(self, welford_eps: float = 1e-8, max_seq_len: int = 16) -> None:
        self.welford_eps = float(welford_eps)
        self.max_seq_len = int(max_seq_len)
        self._active_digest: str | None = None
        self._cache_epoch: int = 0
        self._encoded_cache: dict[tuple[str, str], ComboSequenceFeatures] = {}

    @property
    def cache_epoch(self) -> int:
        return self._cache_epoch

    def invalidate_on_digest(self, schema_digest: str) -> bool:
        """Clear encoder cache whenever upstream menu schema_digest changes."""
        if self._active_digest != schema_digest:
            self._encoded_cache.clear()
            self._active_digest = schema_digest
            self._cache_epoch += 1
            return True
        return False

    def encode_sequence(
        self,
        request_id: str,
        events: Sequence[WatermarkClickEvent],
        edition: MenuSchemaEdition,
        order_cutoff_ts: int,
    ) -> ComboSequenceFeatures:
        self.invalidate_on_digest(edition.schema_digest)
        sig = "|".join(f"{e.dish_id}:{e.event_ts}:{e.combo_price_cents}" for e in events)
        cache_key = (edition.schema_digest, f"{request_id}:{sig}")
        cached = self._encoded_cache.get(cache_key)
        if cached is not None:
            return ComboSequenceFeatures(
                request_id=cached.request_id,
                edition_id=cached.edition_id,
                schema_digest=cached.schema_digest,
                step_vectors=cached.step_vectors,
                summary_vector=cached.summary_vector,
                seq_len=cached.seq_len,
                cache_hit=True,
                cache_epoch=self._cache_epoch,
                notes=list(cached.notes) + ["CACHE_HIT"],
            )

        encoded = encode_combo_sequence(
            request_id=request_id,
            events=events,
            edition=edition,
            order_cutoff_ts=order_cutoff_ts,
            welford_eps=self.welford_eps,
            max_seq_len=self.max_seq_len,
            cache_hit=False,
            cache_epoch=self._cache_epoch,
        )
        self._encoded_cache[cache_key] = encoded
        return encoded
