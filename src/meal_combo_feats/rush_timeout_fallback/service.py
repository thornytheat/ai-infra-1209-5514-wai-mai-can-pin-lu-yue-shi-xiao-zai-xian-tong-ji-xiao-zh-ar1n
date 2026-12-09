from __future__ import annotations

from typing import Sequence

from meal_combo_feats.menu_schema_catalog.contracts import MenuSchemaEdition
from meal_combo_feats.taste_psi_monitor.contracts import TastePsiReport
from .contracts import FallbackDecision
from .fallback_router import evaluate_rush_fallback


class RushTimeoutFallbackService:
    """Routes lunch-rush requests into healthy or explicitly flagged fallback tiers."""

    def __init__(self, default_deadline_ms: float = 25.0) -> None:
        self.default_deadline_ms = float(default_deadline_ms)
        self._store_overrides: dict[str, list[float]] = {}

    def register_store_prior(self, store_id: str, prior_vector: Sequence[float]) -> None:
        vec = [float(x) for x in prior_vector[:5]]
        while len(vec) < 5:
            vec.append(0.0)
        self._store_overrides[store_id] = vec

    def resolve_fallback(
        self,
        request_id: str,
        store_id: str,
        live_vector: Sequence[float],
        seq_len: int,
        elapsed_ms: float,
        psi_report: TastePsiReport,
        edition: MenuSchemaEdition,
        deadline_ms: float | None = None,
        bridged_fields_count: int = 0,
    ) -> FallbackDecision:
        budget = self.default_deadline_ms if deadline_ms is None else float(deadline_ms)
        decision = evaluate_rush_fallback(
            request_id=request_id,
            store_id=store_id,
            live_vector=live_vector,
            seq_len=seq_len,
            elapsed_ms=elapsed_ms,
            deadline_ms=budget,
            psi_report=psi_report,
            edition=edition,
            bridged_fields_count=bridged_fields_count,
        )
        if decision.is_degraded and store_id in self._store_overrides and decision.fallback_tier.startswith("TIER_3"):
            return FallbackDecision(
                request_id=decision.request_id,
                store_id=decision.store_id,
                schema_digest=decision.schema_digest,
                downgrade_mask=decision.downgrade_mask,
                is_degraded=decision.is_degraded,
                fallback_tier="TIER_3_REGISTERED_STORE_PRIOR",
                resolved_vector=list(self._store_overrides[store_id]),
                reasons=list(decision.reasons) + ["CUSTOM_STORE_PRIOR_APPLIED"],
                elapsed_ms=decision.elapsed_ms,
                deadline_ms=decision.deadline_ms,
            )
        return decision
