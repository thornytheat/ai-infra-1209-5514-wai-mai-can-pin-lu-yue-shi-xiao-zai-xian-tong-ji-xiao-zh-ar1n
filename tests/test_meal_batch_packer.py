from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from meal_combo_feats.combo_seq_encoder.contracts import ComboSequenceFeatures, EncodedDishStep
from meal_combo_feats.meal_batch_packer import MealBatchPackerService
from meal_combo_feats.menu_schema_catalog import MenuSchemaCatalogService
from meal_combo_feats.rush_timeout_fallback.contracts import FallbackDecision


class TestMealBatchPacker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.catalog = MenuSchemaCatalogService(Path(self._tmp.name) / "pack.db")
        self.edition = self.catalog.ensure_seeded()
        self.packer = MealBatchPackerService(max_steps=8)
        self.sample_seq = ComboSequenceFeatures(
            request_id="req_b1",
            edition_id=self.edition.edition_id,
            schema_digest=self.edition.schema_digest,
            step_vectors=[
                EncodedDishStep("d1", -0.4, 0.2, 1, 0.0, 0.92),
                EncodedDishStep("d2", 0.5, -0.3, 3, 1.0, 0.98),
            ],
            summary_vector=[0.12, -0.08, 0.5, 0.69, 0.5],
            seq_len=2,
            cache_hit=False,
            cache_epoch=1,
        )
        self.sample_fb = FallbackDecision(
            request_id="req_b1",
            store_id="store_a",
            schema_digest=self.edition.schema_digest,
            downgrade_mask=0,
            is_degraded=False,
            fallback_tier="TIER_0_HEALTHY_LIVE",
            resolved_vector=[0.12, -0.08, 0.5, 0.69, 0.5],
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_batch1_vs_padded_batch8_feature_invariance_trap_53(self) -> None:
        """TRAP-53: batch=1 feature vector matches padded batch=8 row-0 within 1e-9."""
        parity = self.packer.check_parity_batch1_vs_batch8(self.edition, self.sample_seq, self.sample_fb)
        self.assertTrue(parity.within_tolerance)
        self.assertLessEqual(parity.max_abs_diff, 1e-9)
        self.assertEqual(parity.batch1_vector, parity.batch8_row0_vector)

    def test_padded_rows_have_zero_masks_and_zero_vectors(self) -> None:
        batch = self.packer.pack_batch("b8", self.edition, [self.sample_seq], [self.sample_fb], target_batch_size=8)
        self.assertEqual(batch.batch_size, 8)
        self.assertEqual(batch.valid_count, 1)
        self.assertTrue(batch.rows[0].valid_row)
        for row in batch.rows[1:]:
            self.assertFalse(row.valid_row)
            self.assertEqual(row.feature_vector, [0.0, 0.0, 0.0, 0.0, 0.0])
            self.assertEqual(row.step_mask, [0] * 8)

    def test_step_mask_matches_sequence_length(self) -> None:
        batch = self.packer.pack_batch("b_mask", self.edition, [self.sample_seq], [self.sample_fb], target_batch_size=1)
        self.assertEqual(batch.rows[0].step_mask, [1, 1, 0, 0, 0, 0, 0, 0])

    def test_empty_sequence_step_mean_is_zero(self) -> None:
        empty_seq = ComboSequenceFeatures(
            request_id="req_empty",
            edition_id=self.edition.edition_id,
            schema_digest=self.edition.schema_digest,
            step_vectors=[],
            summary_vector=[0.0, 0.0, 0.0, 0.0, 0.0],
            seq_len=0,
            cache_hit=False,
            cache_epoch=1,
        )
        batch = self.packer.pack_batch("b_empty", self.edition, [empty_seq], [self.sample_fb], target_batch_size=1)
        self.assertEqual(batch.rows[0].masked_step_mean, [0.0, 0.0, 0.0, 0.0, 0.0])
        self.assertEqual(batch.rows[0].step_mask, [0] * 8)

    def test_digest_change_invalidates_packer_slot_cache(self) -> None:
        self.packer.pack_batch("b_init", self.edition, [self.sample_seq], [self.sample_fb])
        ep1 = self.packer.cache_epoch
        changed = self.packer.invalidate_on_digest("another_digest_xyz")
        self.assertTrue(changed)
        self.assertGreater(self.packer.cache_epoch, ep1)

    def test_multi_row_batch_preserves_independent_row_norms(self) -> None:
        seq2 = ComboSequenceFeatures(
            request_id="req_b2",
            edition_id=self.edition.edition_id,
            schema_digest=self.edition.schema_digest,
            step_vectors=[EncodedDishStep("d9", 1.2, 0.8, 2, 0.0, 1.0)],
            summary_vector=[0.9, 0.7, 0.0, 0.0, 0.0],
            seq_len=1,
            cache_hit=False,
            cache_epoch=1,
        )
        fb2 = FallbackDecision(
            request_id="req_b2",
            store_id="store_b",
            schema_digest=self.edition.schema_digest,
            downgrade_mask=0,
            is_degraded=False,
            fallback_tier="TIER_0_HEALTHY_LIVE",
            resolved_vector=[0.9, 0.7, 0.0, 0.0, 0.0],
        )
        b_single = self.packer.pack_batch("s1", self.edition, [self.sample_seq], [self.sample_fb])
        b_pair = self.packer.pack_batch("s2", self.edition, [self.sample_seq, seq2], [self.sample_fb, fb2])
        self.assertEqual(b_single.rows[0].feature_vector, b_pair.rows[0].feature_vector)


if __name__ == "__main__":
    unittest.main()
