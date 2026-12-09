from __future__ import annotations

import math
from typing import Sequence

from meal_combo_feats.combo_seq_encoder.contracts import ComboSequenceFeatures
from meal_combo_feats.rush_timeout_fallback.contracts import FallbackDecision
from .contracts import BatchParityCheck, PackedMealBatch, PackedMealRow


def masked_step_pool(seq: ComboSequenceFeatures, max_steps: int) -> tuple[list[float], list[int]]:
    """Mean-pool encoded dish steps ignoring masked pad positions."""
    step_dim = 5
    accum = [0.0] * step_dim
    mask: list[int] = []
    valid_steps = 0

    for idx in range(max_steps):
        if idx < len(seq.step_vectors):
            vec = seq.step_vectors[idx].as_vector()
            for d in range(step_dim):
                accum[d] += float(vec[d])
            mask.append(1)
            valid_steps += 1
        else:
            mask.append(0)

    if valid_steps == 0:
        return [0.0] * step_dim, mask
    return [round(val / valid_steps, 8) for val in accum], mask


def masked_layer_norm(vec: Sequence[float], valid: bool, eps: float = 1e-8) -> list[float]:
    """Row-wise layer normalization applied exclusively per valid row (no cross-batch stats leak)."""
    if not valid:
        return [0.0 for _ in vec]
    vals = [float(x) for x in vec]
    n = len(vals)
    if n == 0:
        return []
    mean = math.fsum(vals) / n
    var = math.fsum((x - mean) ** 2 for x in vals) / n
    if var <= 1e-12:
        return [0.0 for _ in vals]
    denom = math.sqrt(var + eps)
    return [round((x - mean) / denom, 8) for x in vals]


def assemble_packed_batch(
    batch_id: str,
    edition_id: str,
    schema_digest: str,
    sequences: Sequence[ComboSequenceFeatures],
    fallbacks: Sequence[FallbackDecision],
    slot_weights: Sequence[float],
    target_batch_size: int | None = None,
    max_steps: int = 8,
    cache_epoch: int = 1,
) -> PackedMealBatch:
    """Pack sequence features & fallback vectors into padded batch preserving row independence."""
    rows: list[PackedMealRow] = []
    valid_count = 0

    for seq, fb in zip(sequences, fallbacks):
        step_mean, step_mask = masked_step_pool(seq, max_steps=max_steps)
        combined = []
        for idx, (lv, sm) in enumerate(zip(fb.resolved_vector, step_mean)):
            w = float(slot_weights[idx]) if idx < len(slot_weights) else 1.0
            combined.append(w * (0.7 * float(lv) + 0.3 * float(sm)))
        normed = masked_layer_norm(combined, valid=True)
        rows.append(
            PackedMealRow(
                request_id=fb.request_id,
                valid_row=True,
                downgrade_mask=fb.downgrade_mask,
                feature_vector=normed,
                masked_step_mean=step_mean,
                step_mask=step_mask,
            )
        )
        valid_count += 1

    pad_target = target_batch_size if target_batch_size is not None else len(rows)
    while len(rows) < pad_target:
        pad_idx = len(rows)
        rows.append(
            PackedMealRow(
                request_id=f"__pad_{pad_idx}",
                valid_row=False,
                downgrade_mask=0,
                feature_vector=[0.0, 0.0, 0.0, 0.0, 0.0],
                masked_step_mean=[0.0, 0.0, 0.0, 0.0, 0.0],
                step_mask=[0] * max_steps,
            )
        )

    return PackedMealBatch(
        batch_id=batch_id,
        edition_id=edition_id,
        schema_digest=schema_digest,
        batch_size=len(rows),
        valid_count=valid_count,
        cache_epoch=cache_epoch,
        rows=rows,
    )


def verify_batch1_vs_batch8_parity(
    batch1: PackedMealBatch,
    batch8: PackedMealBatch,
    tolerance: float = 1e-9,
) -> BatchParityCheck:
    """Verify single-sample batch=1 feature vector matches padded batch=8 row-0 exactly."""
    v1 = batch1.rows[0].feature_vector if batch1.rows else []
    v8 = batch8.rows[0].feature_vector if batch8.rows else []
    if len(v1) != len(v8) or not v1:
        return BatchParityCheck(
            max_abs_diff=float("inf"),
            within_tolerance=False,
            batch1_vector=list(v1),
            batch8_row0_vector=list(v8),
        )
    max_diff = max(abs(a - b) for a, b in zip(v1, v8))
    return BatchParityCheck(
        max_abs_diff=max_diff,
        within_tolerance=max_diff <= tolerance,
        batch1_vector=list(v1),
        batch8_row0_vector=list(v8),
    )
