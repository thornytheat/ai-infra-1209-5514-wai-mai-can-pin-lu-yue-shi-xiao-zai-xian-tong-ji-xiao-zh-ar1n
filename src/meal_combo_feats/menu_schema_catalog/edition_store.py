from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from meal_combo_feats.core import (
    LunchLedgerError,
    SchemaIntervalOverlapError,
    StaleMenuRevisionError,
    open_meal_store,
)
from .contracts import MenuSchemaEdition, ScaleSpec


def compute_schema_digest(payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 digest over edition schema definition."""
    canonical = {
        "edition_id": str(payload["edition_id"]),
        "revision": int(payload["revision"]),
        "effective_start_ts": int(payload["effective_start_ts"]),
        "effective_end_ts": int(payload["effective_end_ts"]),
        "slot_aliases": {str(k): str(v) for k, v in sorted((payload.get("slot_aliases") or {}).items())},
        "taste_histogram": {
            str(k): round(float(v), 8) for k, v in sorted((payload.get("taste_histogram") or {}).items())
        },
        "price_scale": {
            "mean": round(float(payload["price_scale"]["mean"]), 6),
            "std": round(float(payload["price_scale"]["std"]), 6),
        },
        "calorie_scale": {
            "mean": round(float(payload["calorie_scale"]["mean"]), 6),
            "std": round(float(payload["calorie_scale"]["std"]), 6),
        },
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def intervals_overlap_half_open(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    """Half-open interval [start, end) overlap predicate for TRAP-25."""
    if start_a >= end_a or start_b >= end_b:
        return True
    return start_a < end_b and start_b < end_a


def validate_window_against_existing(
    new_edition_id: str,
    start_ts: int,
    end_ts: int,
    existing_rows: list[dict[str, Any]],
) -> None:
    """Reject invalid or overlapping half-open effective windows across distinct editions."""
    if start_ts >= end_ts:
        raise SchemaIntervalOverlapError(
            f"Invalid window [{start_ts}, {end_ts}) for {new_edition_id}: start must be < end"
        )
    for row in existing_rows:
        other_id = str(row["edition_id"])
        if other_id == new_edition_id:
            continue
        other_start = int(row["effective_start_ts"])
        other_end = int(row["effective_end_ts"])
        if intervals_overlap_half_open(start_ts, end_ts, other_start, other_end):
            raise SchemaIntervalOverlapError(
                f"Window [{start_ts}, {end_ts}) for {new_edition_id} overlaps "
                f"{other_id} [{other_start}, {other_end})"
            )


def normalize_click_fields(raw_click: dict[str, Any], slot_aliases: dict[str, str]) -> tuple[dict[str, Any], int]:
    """Translate legacy operator slot names into current canonical field names."""
    normalized: dict[str, Any] = {}
    bridged_count = 0
    for key, val in raw_click.items():
        target_key = slot_aliases.get(key, key)
        if target_key != key:
            bridged_count += 1
        if target_key not in normalized or target_key == key:
            normalized[target_key] = val
    if "combo_price_cents" not in normalized and "unit_price_cents" in normalized:
        normalized["combo_price_cents"] = normalized["unit_price_cents"]
        bridged_count += 1
    if "combo_energy_kcal" not in normalized and "energy_kcal" in normalized:
        normalized["combo_energy_kcal"] = normalized["energy_kcal"]
        bridged_count += 1
    if "primary_taste" not in normalized and "taste_code" in normalized:
        normalized["primary_taste"] = normalized["taste_code"]
        bridged_count += 1
    return normalized, bridged_count


def row_to_edition(row: Any) -> MenuSchemaEdition:
    payload = json.loads(row["payload_json"])
    return MenuSchemaEdition(
        edition_id=str(row["edition_id"]),
        revision=int(row["revision"]),
        effective_start_ts=int(row["effective_start_ts"]),
        effective_end_ts=int(row["effective_end_ts"]),
        slot_aliases=dict(payload.get("slot_aliases") or {}),
        taste_histogram={str(k): float(v) for k, v in (payload.get("taste_histogram") or {}).items()},
        price_scale=ScaleSpec.from_dict(payload.get("price_scale") or {}),
        calorie_scale=ScaleSpec.from_dict(payload.get("calorie_scale") or {}),
        schema_digest=str(row["schema_digest"]),
        is_active=bool(row["is_active"]),
        updated_at_ms=int(row["updated_at_ms"]),
    )


def upsert_edition_optimistic(
    db_path: str | Path,
    edition_payload: dict[str, Any],
    expected_revision: int | None,
    activate: bool = True,
) -> tuple[MenuSchemaEdition, str | None]:
    """Persist menu edition inside SQLite WAL BEGIN IMMEDIATE with optimistic locking."""
    edition_id = str(edition_payload["edition_id"])
    start_ts = int(edition_payload["effective_start_ts"])
    end_ts = int(edition_payload["effective_end_ts"])
    now_ms = int(time.time() * 1000)

    with open_meal_store(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            active_row = conn.execute(
                "SELECT schema_digest FROM menu_schema_editions WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            previous_digest = str(active_row["schema_digest"]) if active_row else None

            existing = conn.execute(
                "SELECT edition_id, revision, effective_start_ts, effective_end_ts "
                "FROM menu_schema_editions"
            ).fetchall()
            existing_dicts = [dict(r) for r in existing]
            validate_window_against_existing(edition_id, start_ts, end_ts, existing_dicts)

            current_row = conn.execute(
                "SELECT revision FROM menu_schema_editions WHERE edition_id = ?",
                (edition_id,),
            ).fetchone()
            current_rev = int(current_row["revision"]) if current_row is not None else 0

            if expected_revision is not None and current_rev != expected_revision:
                raise StaleMenuRevisionError(
                    f"Optimistic lock failed for {edition_id}: expected revision "
                    f"{expected_revision}, actual {current_rev}"
                )

            next_rev = current_rev + 1
            enriched = dict(edition_payload)
            enriched["revision"] = next_rev
            digest = compute_schema_digest(enriched)
            payload_json = json.dumps(enriched, ensure_ascii=False, sort_keys=True)

            if activate:
                conn.execute("UPDATE menu_schema_editions SET is_active = 0 WHERE is_active = 1")

            if current_row is None:
                conn.execute(
                    """
                    INSERT INTO menu_schema_editions (
                        edition_id, revision, effective_start_ts, effective_end_ts,
                        schema_digest, payload_json, is_active, updated_at_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (edition_id, next_rev, start_ts, end_ts, digest, payload_json, 1 if activate else 0, now_ms),
                )
            else:
                conn.execute(
                    """
                    UPDATE menu_schema_editions
                    SET revision = ?, effective_start_ts = ?, effective_end_ts = ?,
                        schema_digest = ?, payload_json = ?, is_active = ?, updated_at_ms = ?
                    WHERE edition_id = ?
                    """,
                    (next_rev, start_ts, end_ts, digest, payload_json, 1 if activate else 0, now_ms, edition_id),
                )

            saved = conn.execute(
                "SELECT * FROM menu_schema_editions WHERE edition_id = ?",
                (edition_id,),
            ).fetchone()
            if saved is None:
                raise LunchLedgerError(f"Failed to read back edition {edition_id}")
            conn.execute("COMMIT")
            return row_to_edition(saved), previous_digest
        except Exception:
            conn.execute("ROLLBACK")
            raise
