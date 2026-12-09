from __future__ import annotations

from typing import Any, Sequence

from meal_combo_feats.menu_schema_catalog.contracts import MenuSchemaEdition
from .contracts import TastePsiReport
from .psi_calculator import compute_taste_psi, normalize_taste_shares


class TastePsiMonitorService:
    """Monitors lunch-rush taste distribution drift against active schema baseline."""

    def __init__(self, psi_threshold: float = 0.25, psi_epsilon: float = 1e-6) -> None:
        self.psi_threshold = float(psi_threshold)
        self.psi_epsilon = float(psi_epsilon)
        self._active_digest: str | None = None
        self._cache_epoch: int = 0
        self._baseline_cache: dict[str, dict[str, float]] = {}
        self._recent_psi_history: list[TastePsiReport] = []

    @property
    def cache_epoch(self) -> int:
        return self._cache_epoch

    def invalidate_on_digest(self, schema_digest: str) -> bool:
        if self._active_digest != schema_digest:
            self._baseline_cache.clear()
            self._recent_psi_history.clear()
            self._active_digest = schema_digest
            self._cache_epoch += 1
            return True
        return False

    def _get_baseline(self, edition: MenuSchemaEdition) -> dict[str, float]:
        self.invalidate_on_digest(edition.schema_digest)
        cached = self._baseline_cache.get(edition.schema_digest)
        if cached is not None:
            return cached
        norm, is_empty = normalize_taste_shares(edition.taste_histogram, epsilon=self.psi_epsilon)
        if is_empty:
            self._baseline_cache[edition.schema_digest] = {}
            return {}
        self._baseline_cache[edition.schema_digest] = norm
        return norm

    def evaluate_window(
        self,
        edition: MenuSchemaEdition,
        observed_items: Sequence[dict[str, Any]],
        threshold_override: float | None = None,
    ) -> TastePsiReport:
        baseline = self._get_baseline(edition)
        threshold = self.psi_threshold if threshold_override is None else float(threshold_override)
        report = compute_taste_psi(
            schema_digest=edition.schema_digest,
            edition_id=edition.edition_id,
            baseline_shares=baseline,
            observed_items=observed_items,
            psi_threshold=threshold,
            epsilon=self.psi_epsilon,
            cache_epoch=self._cache_epoch,
        )
        self._recent_psi_history.append(report)
        if len(self._recent_psi_history) > 64:
            self._recent_psi_history = self._recent_psi_history[-64:]
        return report

    def latest_summary(self) -> dict[str, Any]:
        if not self._recent_psi_history:
            return {"count": 0, "cache_epoch": self._cache_epoch, "latest": None}
        latest = self._recent_psi_history[-1]
        return {
            "count": len(self._recent_psi_history),
            "cache_epoch": self._cache_epoch,
            "active_digest": self._active_digest,
            "latest": latest.to_dict(),
        }
