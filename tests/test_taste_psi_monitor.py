from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from meal_combo_feats.menu_schema_catalog import MenuSchemaCatalogService
from meal_combo_feats.taste_psi_monitor import TastePsiMonitorService


class TestTastePsiMonitor(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.catalog = MenuSchemaCatalogService(Path(self._tmp.name) / "psi.db")
        self.edition = self.catalog.ensure_seeded()
        self.monitor = TastePsiMonitorService(psi_threshold=0.25, psi_epsilon=1e-6)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_empty_and_all_null_menu_buckets_guarded_trap_43(self) -> None:
        """TRAP-43: empty clicks and all-null primary_taste buckets never raise ZeroDivisionError."""
        empty_report = self.monitor.evaluate_window(self.edition, [])
        self.assertTrue(empty_report.zero_div_guarded)
        self.assertEqual(empty_report.status, "EMPTY_MENU_BUCKET")
        self.assertEqual(empty_report.psi_score, 0.0)

        null_items = [
            {"dish_id": "n1", "primary_taste": None},
            {"dish_id": "n2", "primary_taste": "null"},
            {"dish_id": "n3", "primary_taste": "unknown"},
        ]
        null_report = self.monitor.evaluate_window(self.edition, null_items)
        self.assertTrue(null_report.zero_div_guarded)
        self.assertEqual(null_report.status, "EMPTY_MENU_BUCKET")
        self.assertEqual(null_report.null_samples_skipped, 3)

    def test_aligned_distribution_has_low_psi_no_alert(self) -> None:
        items = (
            [{"primary_taste": "spicy"}] * 28
            + [{"primary_taste": "savory"}] * 34
            + [{"primary_taste": "light"}] * 22
            + [{"primary_taste": "sweet"}] * 9
            + [{"primary_taste": "sour"}] * 7
        )
        rep = self.monitor.evaluate_window(self.edition, items)
        self.assertFalse(rep.zero_div_guarded)
        self.assertFalse(rep.drift_alert)
        self.assertEqual(rep.status, "STABLE")
        self.assertLess(rep.psi_score, 0.01)

    def test_severe_taste_shift_triggers_drift_alert(self) -> None:
        items = [{"primary_taste": "sweet"}] * 95 + [{"primary_taste": "spicy"}] * 5
        rep = self.monitor.evaluate_window(self.edition, items)
        self.assertTrue(rep.drift_alert)
        self.assertEqual(rep.status, "DRIFT_ALERT")
        self.assertGreater(rep.psi_score, 0.25)

    def test_unseen_taste_bucket_handled_cleanly(self) -> None:
        items = [{"primary_taste": "umami"}] * 10 + [{"primary_taste": "spicy"}] * 10
        rep = self.monitor.evaluate_window(self.edition, items)
        self.assertGreater(rep.psi_score, 0.0)
        names = {b.bucket_name for b in rep.bucket_breakdown}
        self.assertIn("umami", names)

    def test_cache_invalidation_clears_history_on_digest_change(self) -> None:
        self.monitor.evaluate_window(self.edition, [{"primary_taste": "spicy"}])
        self.assertEqual(self.monitor.latest_summary()["count"], 1)
        changed = self.monitor.invalidate_on_digest("new_digest_abc")
        self.assertTrue(changed)
        self.assertEqual(self.monitor.latest_summary()["count"], 0)

    def test_empty_baseline_histogram_returns_safe_guard(self) -> None:
        empty_base_edition = self.catalog.publish_edition(
            {
                "edition_id": "menu_empty_base",
                "effective_start_ts": 1890000000000,
                "effective_end_ts": 1950000000000,
                "slot_aliases": {},
                "taste_histogram": {},
                "price_scale": {"mean": 3000.0, "std": 900.0},
                "calorie_scale": {"mean": 600.0, "std": 150.0},
            },
            expected_revision=0,
            activate=False,
        ).edition
        rep = self.monitor.evaluate_window(empty_base_edition, [{"primary_taste": "spicy"}])
        self.assertTrue(rep.zero_div_guarded)
        self.assertEqual(rep.status, "EMPTY_BASELINE_BUCKET")


if __name__ == "__main__":
    unittest.main()
