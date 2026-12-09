from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from meal_combo_feats.combo_seq_encoder import ComboSeqEncoderService
from meal_combo_feats.combo_seq_encoder.sequence_encoder import welford_mean_std, welford_zscore_series
from meal_combo_feats.menu_schema_catalog import MenuSchemaCatalogService
from meal_combo_feats.order_watermark_guard.contracts import WatermarkClickEvent


class TestComboSeqEncoder(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.catalog = MenuSchemaCatalogService(Path(self._tmp.name) / "enc.db")
        self.edition = self.catalog.ensure_seeded()
        self.encoder = ComboSeqEncoderService(welford_eps=1e-8, max_seq_len=16)
        self.cutoff = 1733371200000

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_welford_large_offset_stability_and_constant_sequence_trap_32(self) -> None:
        """TRAP-32: 1e5 + delta avoids catastrophic cancellation and constant arrays yield 0.0."""
        shifted = [100000.0 + 1.0, 100000.0 + 2.0, 100000.0 + 3.0, 100000.0 + 4.0]
        mean, std, is_const = welford_mean_std(shifted, eps=1e-8)
        self.assertFalse(is_const)
        self.assertAlmostEqual(mean, 100002.5, places=6)
        self.assertAlmostEqual(std, math.sqrt(1.25 + 1e-8), places=6)

        const_vals = [100000.0, 100000.0, 100000.0]
        c_mean, c_std, c_flag = welford_mean_std(const_vals, eps=1e-8)
        self.assertTrue(c_flag)
        self.assertEqual(c_std, 0.0)
        self.assertAlmostEqual(c_mean, 100000.0, places=6)
        self.assertEqual(welford_zscore_series(const_vals), [0.0, 0.0, 0.0])

    def test_cache_invalidation_on_schema_digest_change_trap_54(self) -> None:
        """TRAP-54: changing upstream schema_digest invalidates encoder cache and bumps cache_epoch."""
        ev = [
            WatermarkClickEvent("d1", self.cutoff - 5000, 2800.0, 620.0, "spicy", False),
            WatermarkClickEvent("d2", self.cutoff - 2000, 1200.0, 180.0, "light", True),
        ]
        first = self.encoder.encode_sequence("r1", ev, self.edition, self.cutoff)
        second = self.encoder.encode_sequence("r1", ev, self.edition, self.cutoff)
        self.assertFalse(first.cache_hit)
        self.assertTrue(second.cache_hit)
        epoch_before = self.encoder.cache_epoch

        upgraded = self.catalog.publish_edition(
            {
                "edition_id": "menu_v3",
                "effective_start_ts": 1890000000000,
                "effective_end_ts": 1950000000000,
                "slot_aliases": {},
                "taste_histogram": {"spicy": 0.4, "savory": 0.6},
                "price_scale": {"mean": 3900.0, "std": 1100.0},
                "calorie_scale": {"mean": 750.0, "std": 200.0},
            },
            expected_revision=0,
            activate=True,
        ).edition
        third = self.encoder.encode_sequence("r1", ev, upgraded, self.cutoff)
        self.assertFalse(third.cache_hit)
        self.assertGreater(self.encoder.cache_epoch, epoch_before)
        self.assertNotEqual(third.summary_vector, first.summary_vector)

    def test_empty_sequence_returns_zero_summary_vector(self) -> None:
        feats = self.encoder.encode_sequence("r_empty", [], self.edition, self.cutoff)
        self.assertEqual(feats.seq_len, 0)
        self.assertEqual(feats.summary_vector, [0.0, 0.0, 0.0, 0.0, 0.0])
        self.assertIn("EMPTY_CLEAN_SEQUENCE", feats.notes)

    def test_single_item_sequence_no_nan(self) -> None:
        ev = [WatermarkClickEvent("d_one", self.cutoff - 1000, 3420.0, 710.0, "savory", False)]
        feats = self.encoder.encode_sequence("r_one", ev, self.edition, self.cutoff)
        self.assertEqual(feats.seq_len, 1)
        self.assertTrue(all(math.isfinite(x) for x in feats.summary_vector))

    def test_max_seq_len_truncates_oldest_clicks(self) -> None:
        short_enc = ComboSeqEncoderService(max_seq_len=2)
        evs = [
            WatermarkClickEvent("d1", self.cutoff - 9000, 2000.0, 400.0, "light", False),
            WatermarkClickEvent("d2", self.cutoff - 6000, 3000.0, 600.0, "spicy", False),
            WatermarkClickEvent("d3", self.cutoff - 3000, 4000.0, 800.0, "savory", True),
        ]
        feats = short_enc.encode_sequence("r_trunc", evs, self.edition, self.cutoff)
        self.assertEqual([s.dish_id for s in feats.step_vectors], ["d2", "d3"])

    def test_recency_weights_monotonic_and_drink_ratio(self) -> None:
        evs = [
            WatermarkClickEvent("d_old", self.cutoff - 120000, 2000.0, 400.0, "spicy", False),
            WatermarkClickEvent("d_new", self.cutoff - 1000, 3000.0, 500.0, "sweet", True),
        ]
        feats = self.encoder.encode_sequence("r_rec", evs, self.edition, self.cutoff)
        self.assertGreater(feats.step_vectors[1].recency_weight, feats.step_vectors[0].recency_weight)
        self.assertAlmostEqual(feats.summary_vector[4], 0.5, places=6)


if __name__ == "__main__":
    unittest.main()
