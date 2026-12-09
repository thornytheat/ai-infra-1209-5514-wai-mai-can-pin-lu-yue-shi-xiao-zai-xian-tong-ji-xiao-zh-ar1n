from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from meal_combo_feats.core import commit_json_frame, open_meal_store
from meal_combo_feats.meal_batch_packer.contracts import PackedMealBatch
from meal_combo_feats.menu_schema_catalog.contracts import MenuSchemaEdition
from meal_combo_feats.rush_timeout_fallback.contracts import FallbackDecision
from .contracts import ComboReceiptRecord, ReceiptSummaryStats


def persist_combo_receipt(
    db_path: str | Path,
    edition: MenuSchemaEdition,
    batch: PackedMealBatch,
    fallback: FallbackDecision,
    leakage_dropped: int,
    psi_score: float,
    cache_epoch: int,
) -> ComboReceiptRecord:
    """Persist packed batch snapshot and feature audit receipt inside SQLite WAL."""
    now_ms = int(time.time() * 1000)
    first_vec = batch.rows[0].feature_vector if batch.rows else []
    detail = {
        "fallback_tier": fallback.fallback_tier,
        "reasons": list(fallback.reasons),
        "feature_vector": first_vec,
        "batch_id": batch.batch_id,
    }
    detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)
    snap_json = json.dumps(batch.to_dict(), ensure_ascii=False, sort_keys=True)

    with open_meal_store(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO combo_feat_snapshots (
                    snapshot_id, edition_id, schema_digest, downgrade_mask,
                    batch_rows, snapshot_json, created_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch.batch_id,
                    edition.edition_id,
                    edition.schema_digest,
                    fallback.downgrade_mask,
                    batch.batch_size,
                    snap_json,
                    now_ms,
                ),
            )
            cur = conn.execute(
                """
                INSERT INTO meal_audit_events (
                    request_id, store_id, edition_id, schema_digest,
                    downgrade_mask, leakage_dropped, psi_score,
                    cache_epoch, detail_json, recorded_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fallback.request_id,
                    fallback.store_id,
                    edition.edition_id,
                    edition.schema_digest,
                    fallback.downgrade_mask,
                    int(leakage_dropped),
                    float(psi_score),
                    int(cache_epoch),
                    detail_json,
                    now_ms,
                ),
            )
            seq_id = int(cur.lastrowid or 0)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    return ComboReceiptRecord(
        event_seq=seq_id,
        request_id=fallback.request_id,
        store_id=fallback.store_id,
        edition_id=edition.edition_id,
        schema_digest=edition.schema_digest,
        downgrade_mask=fallback.downgrade_mask,
        leakage_dropped=int(leakage_dropped),
        psi_score=float(psi_score),
        cache_epoch=int(cache_epoch),
        fallback_tier=fallback.fallback_tier,
        feature_vector=list(first_vec),
        recorded_at_ms=now_ms,
    )


def query_receipt_rows(db_path: str | Path, limit: int = 50) -> list[ComboReceiptRecord]:
    with open_meal_store(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM meal_audit_events
            ORDER BY event_seq DESC LIMIT ?
            """,
            (max(1, int(limit)),),
        ).fetchall()
    out: list[ComboReceiptRecord] = []
    for row in rows:
        detail = json.loads(row["detail_json"])
        out.append(
            ComboReceiptRecord(
                event_seq=int(row["event_seq"]),
                request_id=str(row["request_id"]),
                store_id=str(row["store_id"]),
                edition_id=str(row["edition_id"]),
                schema_digest=str(row["schema_digest"]),
                downgrade_mask=int(row["downgrade_mask"]),
                leakage_dropped=int(row["leakage_dropped"]),
                psi_score=float(row["psi_score"]),
                cache_epoch=int(row["cache_epoch"]),
                fallback_tier=str(detail.get("fallback_tier", "UNKNOWN")),
                feature_vector=[float(x) for x in detail.get("feature_vector", [])],
                recorded_at_ms=int(row["recorded_at_ms"]),
            )
        )
    return out


def compute_receipt_stats(records: list[ComboReceiptRecord]) -> ReceiptSummaryStats:
    degraded = 0
    leakage_sum = 0
    digests: list[str] = []
    seen_digests: set[str] = set()
    tier_counts: dict[str, int] = {}
    for rec in records:
        if rec.downgrade_mask & 7:
            degraded += 1
        leakage_sum += rec.leakage_dropped
        if rec.schema_digest not in seen_digests:
            seen_digests.add(rec.schema_digest)
            digests.append(rec.schema_digest)
        tier_counts[rec.fallback_tier] = tier_counts.get(rec.fallback_tier, 0) + 1
    return ReceiptSummaryStats(
        total_events=len(records),
        degraded_events=degraded,
        total_leakage_dropped=leakage_sum,
        distinct_digests=digests,
        tier_counts=tier_counts,
    )


def export_receipts_atomic(db_path: str | Path, output_path: str | Path, limit: int = 100) -> dict[str, Any]:
    records = query_receipt_rows(db_path, limit=limit)
    stats = compute_receipt_stats(records)
    bundle = {
        "summary": stats.to_dict(),
        "receipts": [r.to_dict() for r in records],
    }
    commit_json_frame(output_path, bundle)
    return bundle
