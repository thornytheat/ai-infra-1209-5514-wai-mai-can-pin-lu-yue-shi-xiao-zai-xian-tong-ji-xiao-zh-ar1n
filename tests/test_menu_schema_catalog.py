from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from meal_combo_feats.core import SchemaIntervalOverlapError, StaleMenuRevisionError
from meal_combo_feats.menu_schema_catalog import MenuSchemaCatalogService


class TestMenuSchemaCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "menu.db"
        self.svc = MenuSchemaCatalogService(self.db_path)
        self.svc.ensure_seeded()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_seed_populates_v1_and_v2_with_active_v2(self) -> None:
        editions = self.svc.list_editions()
        self.assertEqual([e.edition_id for e in editions], ["menu_v1", "menu_v2"])
        active = self.svc.get_active_edition()
        self.assertEqual(active.edition_id, "menu_v2")
        self.assertEqual(len(active.schema_digest), 64)

    def test_interval_overlap_rejected_half_open_trap_25(self) -> None:
        """TRAP-25: overlapping effective window [start, end) must raise SchemaIntervalOverlapError."""
        overlapping = {
            "edition_id": "menu_v3_overlap",
            "effective_start_ts": 1880000000000,
            "effective_end_ts": 1950000000000,
            "slot_aliases": {},
            "taste_histogram": {"spicy": 0.5, "savory": 0.5},
            "price_scale": {"mean": 3200.0, "std": 900.0},
            "calorie_scale": {"mean": 700.0, "std": 180.0},
        }
        with self.assertRaises(SchemaIntervalOverlapError):
            self.svc.publish_edition(overlapping, expected_revision=0, activate=True)

    def test_adjacent_half_open_boundary_allowed_trap_25(self) -> None:
        """TRAP-25: adjacent half-open interval [1890B, 1950B) touching menu_v2 end=1890B succeeds."""
        adjacent = {
            "edition_id": "menu_v3_adj",
            "effective_start_ts": 1890000000000,
            "effective_end_ts": 1950000000000,
            "slot_aliases": {"dish_price_fen": "combo_price_cents"},
            "taste_histogram": {"spicy": 0.4, "savory": 0.6},
            "price_scale": {"mean": 3500.0, "std": 1000.0},
            "calorie_scale": {"mean": 720.0, "std": 190.0},
        }
        res = self.svc.publish_edition(adjacent, expected_revision=0, activate=True)
        self.assertEqual(res.edition.edition_id, "menu_v3_adj")
        self.assertEqual(res.edition.revision, 1)
        self.assertTrue(res.changed)

    def test_optimistic_lock_rejects_stale_revision_trap_26(self) -> None:
        """TRAP-26: stale expected_revision raises StaleMenuRevisionError without mutating WAL."""
        before = self.svc.get_edition("menu_v2")
        update_payload = {
            "edition_id": "menu_v2",
            "effective_start_ts": before.effective_start_ts,
            "effective_end_ts": before.effective_end_ts,
            "slot_aliases": before.slot_aliases,
            "taste_histogram": {"spicy": 0.5, "savory": 0.5},
            "price_scale": {"mean": 3800.0, "std": 1050.0},
            "calorie_scale": {"mean": 750.0, "std": 210.0},
        }
        with self.assertRaises(StaleMenuRevisionError):
            self.svc.publish_edition(update_payload, expected_revision=before.revision + 5, activate=True)
        after = self.svc.get_edition("menu_v2")
        self.assertEqual(after.schema_digest, before.schema_digest)

    def test_legacy_operator_slot_bridging(self) -> None:
        raw = [{"dish_id": "d1", "dish_price_fen": 2500, "kcal": 610, "flavor": "spicy"}]
        bridged, count = self.svc.bridge_clicks(raw)
        self.assertEqual(count, 3)
        self.assertEqual(bridged[0]["combo_price_cents"], 2500)
        self.assertEqual(bridged[0]["combo_energy_kcal"], 610)
        self.assertEqual(bridged[0]["primary_taste"], "spicy")

    def test_resolve_at_timestamp_selects_historical_edition(self) -> None:
        ed_v1 = self.svc.resolve_at_timestamp(1710000000000)
        ed_v2 = self.svc.resolve_at_timestamp(1750000000000)
        self.assertEqual(ed_v1.edition_id, "menu_v1")
        self.assertEqual(ed_v2.edition_id, "menu_v2")


if __name__ == "__main__":
    unittest.main()
