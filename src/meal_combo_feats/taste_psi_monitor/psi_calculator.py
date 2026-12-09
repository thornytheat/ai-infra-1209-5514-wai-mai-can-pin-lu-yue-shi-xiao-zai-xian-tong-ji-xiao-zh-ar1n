from __future__ import annotations

import math
from typing import Any, Sequence

from .contracts import BucketDriftEntry, TastePsiReport


def normalize_taste_shares(
    raw_hist: dict[str, float],
    epsilon: float = 1e-6,
) -> tuple[dict[str, float], bool]:
    """Normalize baseline histogram into a strictly positive simplex; flags empty inputs."""
    cleaned: dict[str, float] = {}
    total = 0.0
    for key, val in sorted(raw_hist.items()):
        if val is None:
            continue
        fval = float(val)
        if fval != fval or fval <= 0.0:
            continue
        cleaned[str(key)] = fval
        total += fval
    if total <= 0.0 or not cleaned:
        return {}, True
    smoothed = {k: max(epsilon, v / total) for k, v in cleaned.items()}
    renorm_sum = math.fsum(smoothed.values())
    return {k: v / renorm_sum for k, v in smoothed.items()}, False


def extract_live_taste_counts(
    observed_items: Sequence[dict[str, Any]],
    allowed_buckets: set[str],
) -> tuple[dict[str, int], int, int]:
    """Count non-null taste tags across live clicks or menu items."""
    counts: dict[str, int] = {b: 0 for b in sorted(allowed_buckets)}
    valid_total = 0
    null_skipped = 0
    for item in observed_items:
        raw_taste = item.get("primary_taste")
        if raw_taste is None:
            raw_taste = item.get("flavor")
        if raw_taste is None:
            null_skipped += 1
            continue
        tag = str(raw_taste).strip().lower()
        if not tag or tag in {"null", "none", "nan", "unknown"}:
            null_skipped += 1
            continue
        if tag not in counts:
            counts[tag] = 0
        counts[tag] += 1
        valid_total += 1
    return counts, valid_total, null_skipped


def compute_taste_psi(
    schema_digest: str,
    edition_id: str,
    baseline_shares: dict[str, float],
    observed_items: Sequence[dict[str, Any]],
    psi_threshold: float = 0.25,
    epsilon: float = 1e-6,
    cache_epoch: int = 1,
) -> TastePsiReport:
    """Compute PSI and JS divergence with safe guard for empty or all-null menu buckets."""
    if not baseline_shares:
        return TastePsiReport(
            schema_digest=schema_digest,
            edition_id=edition_id,
            psi_score=0.0,
            js_divergence=0.0,
            drift_alert=False,
            status="EMPTY_BASELINE_BUCKET",
            zero_div_guarded=True,
            total_valid_samples=0,
            null_samples_skipped=len(observed_items),
            cache_epoch=cache_epoch,
            bucket_breakdown=[],
        )

    counts, valid_total, null_skipped = extract_live_taste_counts(
        observed_items,
        set(baseline_shares.keys()),
    )
    if valid_total == 0:
        return TastePsiReport(
            schema_digest=schema_digest,
            edition_id=edition_id,
            psi_score=0.0,
            js_divergence=0.0,
            drift_alert=False,
            status="EMPTY_MENU_BUCKET",
            zero_div_guarded=True,
            total_valid_samples=0,
            null_samples_skipped=null_skipped,
            cache_epoch=cache_epoch,
            bucket_breakdown=[],
        )

    all_keys = sorted(set(baseline_shares.keys()) | set(counts.keys()))
    raw_actual = {k: (counts.get(k, 0) / valid_total) for k in all_keys}
    actual_smoothed = {k: max(epsilon, raw_actual[k]) for k in all_keys}
    actual_norm = math.fsum(actual_smoothed.values())
    actual_shares = {k: actual_smoothed[k] / actual_norm for k in all_keys}

    expected_smoothed = {k: max(epsilon, baseline_shares.get(k, 0.0)) for k in all_keys}
    expected_norm = math.fsum(expected_smoothed.values())
    expected_shares = {k: expected_smoothed[k] / expected_norm for k in all_keys}

    psi_terms: list[float] = []
    js_terms: list[float] = []
    breakdown: list[BucketDriftEntry] = []

    for bucket in all_keys:
        p = expected_shares[bucket]
        q = actual_shares[bucket]
        term = (q - p) * math.log(q / p)
        psi_terms.append(term)
        m = 0.5 * (p + q)
        js_terms.append(0.5 * (p * math.log(p / m) + q * math.log(q / m)))
        breakdown.append(
            BucketDriftEntry(
                bucket_name=bucket,
                expected_share=round(p, 6),
                actual_share=round(q, 6),
                psi_component=round(term, 6),
            )
        )

    psi_total = max(0.0, math.fsum(psi_terms))
    js_total = max(0.0, math.fsum(js_terms))
    alert = psi_total >= psi_threshold
    status = "DRIFT_ALERT" if alert else "STABLE"

    return TastePsiReport(
        schema_digest=schema_digest,
        edition_id=edition_id,
        psi_score=round(psi_total, 6),
        js_divergence=round(js_total, 6),
        drift_alert=alert,
        status=status,
        zero_div_guarded=False,
        total_valid_samples=valid_total,
        null_samples_skipped=null_skipped,
        cache_epoch=cache_epoch,
        bucket_breakdown=breakdown,
    )
