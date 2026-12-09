from __future__ import annotations

import math
from typing import Sequence

from meal_combo_feats.menu_schema_catalog.contracts import MenuSchemaEdition
from meal_combo_feats.order_watermark_guard.contracts import WatermarkClickEvent
from .contracts import ComboSequenceFeatures, EncodedDishStep

TASTE_VOCAB: dict[str, int] = {
    "spicy": 1,
    "savory": 2,
    "light": 3,
    "sweet": 4,
    "sour": 5,
    "unknown": 0,
}


def welford_mean_std(values: Sequence[float], eps: float = 1e-8) -> tuple[float, float, bool]:
    """Single-pass Welford statistics immune to 1e5 offset cancellation and zero variance."""
    n = 0
    mean = 0.0
    m2 = 0.0
    for raw in values:
        x = float(raw)
        n += 1
        delta = x - mean
        mean += delta / n
        delta2 = x - mean
        m2 += delta * delta2
    if n <= 1:
        return mean, 0.0, True
    variance = max(0.0, m2 / n)
    is_constant = variance <= 1e-12
    std = 0.0 if is_constant else math.sqrt(variance + eps)
    return mean, std, is_constant


def welford_zscore_series(values: Sequence[float], eps: float = 1e-8) -> list[float]:
    """Normalize a sequence via Welford moments; constant sequences map cleanly to 0.0."""
    if not values:
        return []
    mean, std, is_constant = welford_mean_std(values, eps=eps)
    if is_constant or std <= 0.0:
        return [0.0 for _ in values]
    return [(float(v) - mean) / std for v in values]


def compute_taste_entropy(events: Sequence[WatermarkClickEvent]) -> float:
    if not events:
        return 0.0
    counts: dict[str, int] = {}
    for ev in events:
        counts[ev.primary_taste] = counts.get(ev.primary_taste, 0) + 1
    total = len(events)
    entropy = 0.0
    for cnt in counts.values():
        prob = cnt / total
        if prob > 0.0:
            entropy -= prob * math.log(prob)
    return entropy


def encode_combo_sequence(
    request_id: str,
    events: Sequence[WatermarkClickEvent],
    edition: MenuSchemaEdition,
    order_cutoff_ts: int,
    welford_eps: float = 1e-8,
    max_seq_len: int = 16,
    cache_hit: bool = False,
    cache_epoch: int = 1,
) -> ComboSequenceFeatures:
    """Encode clean causal click sequence into step vectors and 5-D summary vector."""
    clipped = list(events[-max_seq_len:]) if max_seq_len > 0 else list(events)
    if not clipped:
        return ComboSequenceFeatures(
            request_id=request_id,
            edition_id=edition.edition_id,
            schema_digest=edition.schema_digest,
            step_vectors=[],
            summary_vector=[0.0, 0.0, 0.0, 0.0, 0.0],
            seq_len=0,
            cache_hit=cache_hit,
            cache_epoch=cache_epoch,
            notes=["EMPTY_CLEAN_SEQUENCE"],
        )

    prices = [ev.combo_price_cents for ev in clipped]
    kcals = [ev.combo_energy_kcal for ev in clipped]

    seq_price_z = welford_zscore_series(prices, eps=welford_eps)
    seq_kcal_z = welford_zscore_series(kcals, eps=welford_eps)

    edition_price_mean = edition.price_scale.mean
    edition_price_std = max(edition.price_scale.std, math.sqrt(welford_eps))
    edition_kcal_mean = edition.calorie_scale.mean
    edition_kcal_std = max(edition.calorie_scale.std, math.sqrt(welford_eps))

    steps: list[EncodedDishStep] = []
    drink_hits = 0
    spicy_hits = 0
    weight_sum = 0.0
    weighted_price_z = 0.0
    weighted_kcal_z = 0.0

    for idx, ev in enumerate(clipped):
        age_sec = max(0.0, (order_cutoff_ts - ev.event_ts) / 1000.0)
        recency_w = math.exp(-age_sec / 300.0)
        global_pz = (ev.combo_price_cents - edition_price_mean) / edition_price_std
        global_kz = (ev.combo_energy_kcal - edition_kcal_mean) / edition_kcal_std
        blended_pz = 0.5 * seq_price_z[idx] + 0.5 * max(-8.0, min(8.0, global_pz))
        blended_kz = 0.5 * seq_kcal_z[idx] + 0.5 * max(-8.0, min(8.0, global_kz))
        taste_idx = TASTE_VOCAB.get(ev.primary_taste, 0)
        drink_flag = 1.0 if ev.is_drink else 0.0
        if ev.is_drink:
            drink_hits += 1
        if ev.primary_taste == "spicy":
            spicy_hits += 1
        weight_sum += recency_w
        weighted_price_z += recency_w * blended_pz
        weighted_kcal_z += recency_w * blended_kz

        steps.append(
            EncodedDishStep(
                dish_id=ev.dish_id,
                price_z=round(blended_pz, 8),
                calorie_z=round(blended_kz, 8),
                taste_index=taste_idx,
                is_drink_flag=drink_flag,
                recency_weight=round(recency_w, 8),
            )
        )

    denom = weight_sum if weight_sum > 0.0 else float(len(clipped))
    summary = [
        round(weighted_price_z / denom, 8),
        round(weighted_kcal_z / denom, 8),
        round(spicy_hits / len(clipped), 8),
        round(compute_taste_entropy(clipped), 8),
        round(drink_hits / len(clipped), 8),
    ]

    return ComboSequenceFeatures(
        request_id=request_id,
        edition_id=edition.edition_id,
        schema_digest=edition.schema_digest,
        step_vectors=steps,
        summary_vector=summary,
        seq_len=len(steps),
        cache_hit=cache_hit,
        cache_epoch=cache_epoch,
        notes=[f"edition_rev={edition.revision}"],
    )
