from __future__ import annotations

from pathlib import Path
from typing import Any

from meal_combo_feats.core import LunchLedgerError, open_meal_store
from .contracts import MenuSchemaEdition, SchemaPublishResult
from .edition_store import (
    normalize_click_fields,
    row_to_edition,
    upsert_edition_optimistic,
)


DEFAULT_SEED_EDITIONS: tuple[dict[str, Any], ...] = (
    {
        "edition_id": "menu_v1",
        "effective_start_ts": 1700000000000,
        "effective_end_ts": 1730000000000,
        "slot_aliases": {
            "dish_price_fen": "combo_price_cents",
            "kcal": "combo_energy_kcal",
            "flavor": "primary_taste",
        },
        "taste_histogram": {"spicy": 0.30, "savory": 0.35, "light": 0.20, "sweet": 0.10, "sour": 0.05},
        "price_scale": {"mean": 3150.0, "std": 950.0},
        "calorie_scale": {"mean": 680.0, "std": 180.0},
    },
    {
        "edition_id": "menu_v2",
        "effective_start_ts": 1730000000000,
        "effective_end_ts": 1890000000000,
        "slot_aliases": {
            "dish_price_fen": "combo_price_cents",
            "unit_price_cents": "combo_price_cents",
            "kcal": "combo_energy_kcal",
            "energy_kcal": "combo_energy_kcal",
            "flavor": "primary_taste",
            "taste_code": "primary_taste",
        },
        "taste_histogram": {"spicy": 0.28, "savory": 0.34, "light": 0.22, "sweet": 0.09, "sour": 0.07},
        "price_scale": {"mean": 3420.0, "std": 1080.0},
        "calorie_scale": {"mean": 710.0, "std": 195.0},
    },
)


class MenuSchemaCatalogService:
    """Manages versioned meal combo menu schemas in SQLite WAL with alias bridging."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def ensure_seeded(self, editions: list[dict[str, Any]] | None = None) -> MenuSchemaEdition:
        with open_meal_store(self.db_path) as conn:
            cnt = conn.execute("SELECT COUNT(*) AS cnt FROM menu_schema_editions").fetchone()
            has_rows = int(cnt["cnt"]) > 0 if cnt else False
        if not has_rows:
            seed_items = editions if editions is not None else list(DEFAULT_SEED_EDITIONS)
            for idx, item in enumerate(seed_items):
                activate = idx == len(seed_items) - 1
                upsert_edition_optimistic(self.db_path, item, expected_revision=0, activate=activate)
        return self.get_active_edition()

    def publish_edition(
        self,
        edition_payload: dict[str, Any],
        expected_revision: int | None,
        activate: bool = True,
    ) -> SchemaPublishResult:
        edition, prev_digest = upsert_edition_optimistic(
            self.db_path,
            edition_payload,
            expected_revision=expected_revision,
            activate=activate,
        )
        changed = prev_digest != edition.schema_digest
        notes = [f"edition={edition.edition_id}", f"rev={edition.revision}", f"active={edition.is_active}"]
        return SchemaPublishResult(
            edition=edition,
            previous_digest=prev_digest,
            changed=changed,
            notes=notes,
        )

    def get_active_edition(self) -> MenuSchemaEdition:
        with open_meal_store(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM menu_schema_editions WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT * FROM menu_schema_editions ORDER BY updated_at_ms DESC LIMIT 1"
                ).fetchone()
            if row is None:
                raise LunchLedgerError("No menu schema edition registered")
            return row_to_edition(row)

    def get_edition(self, edition_id: str) -> MenuSchemaEdition:
        with open_meal_store(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM menu_schema_editions WHERE edition_id = ?",
                (edition_id,),
            ).fetchone()
            if row is None:
                raise LunchLedgerError(f"Unknown menu schema edition: {edition_id}")
            return row_to_edition(row)

    def list_editions(self) -> list[MenuSchemaEdition]:
        with open_meal_store(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM menu_schema_editions ORDER BY effective_start_ts ASC"
            ).fetchall()
            return [row_to_edition(r) for r in rows]

    def resolve_at_timestamp(self, event_ts: int) -> MenuSchemaEdition:
        with open_meal_store(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT * FROM menu_schema_editions
                WHERE effective_start_ts <= ? AND ? < effective_end_ts
                ORDER BY revision DESC LIMIT 1
                """,
                (event_ts, event_ts),
            ).fetchone()
            if row is not None:
                return row_to_edition(row)
        return self.get_active_edition()

    def bridge_clicks(
        self,
        raw_clicks: list[dict[str, Any]],
        edition: MenuSchemaEdition | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        active = edition or self.get_active_edition()
        bridged_list: list[dict[str, Any]] = []
        total_bridged = 0
        for item in raw_clicks:
            norm, count = normalize_click_fields(item, active.slot_aliases)
            bridged_list.append(norm)
            total_bridged += count
        return bridged_list, total_bridged
