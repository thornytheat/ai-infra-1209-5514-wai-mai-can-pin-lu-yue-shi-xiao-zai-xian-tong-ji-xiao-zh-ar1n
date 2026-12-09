from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from meal_combo_feats.combo_feat_receipt import ComboFeatReceiptService
from meal_combo_feats.meal_batch_packer.contracts import PackedMealBatch, PackedMealRow
from meal_combo_feats.menu_schema_catalog import MenuSchemaCatalogService
from meal_combo_feats.rush_timeout_fallback.contracts import FallbackDecision


class TestComboFeatReceipt(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "receipts.db"
        self.catalog = MenuSchemaCatalogService(self.db_path)
        self.edition = self.catalog.ensure_seeded()
        self.svc = ComboFeatReceiptService(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _sample_batch_and_fb(self, req_id: str, mask: int, tier: str) -> tuple[PackedMealBatch, FallbackDecision]:
        batch = PackedMealBatch(
            batch_id=f"batch_{req_id}",
            edition_id=self.edition.edition_id,
            schema_digest=self.edition.schema_digest,
            batch_size=1,
            valid_count=1,
            cache_epoch=1,
            rows=[
                PackedMealRow(
                    request_id=req_id,
                    valid_row=True,
                    downgrade_mask=mask,
                    feature_vector=[0.1, 0.2, -0.3, 0.4, -0.4],
                    masked_step_mean=[0.1, 0.2, 1.0, 0.0, 0.9],
                    step_mask=[1, 0, 0, 0, 0, 0, 0, 0],
                )
            ],
        )
        fb = FallbackDecision(
            request_id=req_id,
            store_id="store_test",
            schema_digest=self.edition.schema_digest,
            downgrade_mask=mask,
            is_degraded=bool(mask & 7),
            fallback_tier=tier,
            resolved_vector=[0.1, 0.2, -0.3, 0.4, -0.4],
        )
        return batch, fb

    def test_record_and_query_receipt_persists_in_sqlite_wal(self) -> None:
        batch, fb = self._sample_batch_and_fb("r_1", 0, "TIER_0_HEALTHY_LIVE")
        rec = self.svc.record_issuance(self.edition, batch, fb, leakage_dropped=0, psi_score=0.02, cache_epoch=1)
        self.assertGreater(rec.event_seq, 0)
        rows = self.svc.list_receipts(limit=10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].request_id, "r_1")

    def test_summarize_counts_degraded_and_leakage(self) -> None:
        b1, fb1 = self._sample_batch_and_fb("r_ok", 0, "TIER_0_HEALTHY_LIVE")
        b2, fb2 = self._sample_batch_and_fb("r_deg", 1, "TIER_3_TIMEOUT_STORE_PRIOR")
        self.svc.record_issuance(self.edition, b1, fb1, leakage_dropped=1, psi_score=0.05, cache_epoch=1)
        self.svc.record_issuance(self.edition, b2, fb2, leakage_dropped=2, psi_score=0.41, cache_epoch=1)
        stats = self.svc.summarize()
        self.assertEqual(stats.total_events, 2)
        self.assertEqual(stats.degraded_events, 1)
        self.assertEqual(stats.total_leakage_dropped, 3)

    def test_export_snapshot_writes_atomic_json(self) -> None:
        b1, fb1 = self._sample_batch_and_fb("r_exp", 4, "TIER_2_COLD_START_STORE_PRIOR")
        self.svc.record_issuance(self.edition, b1, fb1, leakage_dropped=0, psi_score=0.0, cache_epoch=2)
        out_file = Path(self._tmp.name) / "export" / "receipts.json"
        bundle = self.svc.export_snapshot(out_file)
        self.assertTrue(out_file.is_file())
        parsed = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(parsed["summary"]["total_events"], 1)
        self.assertEqual(bundle["receipts"][0]["request_id"], "r_exp")

    def test_limit_caps_returned_receipts(self) -> None:
        for idx in range(5):
            b, fb = self._sample_batch_and_fb(f"r_{idx}", 0, "TIER_0_HEALTHY_LIVE")
            self.svc.record_issuance(self.edition, b, fb, leakage_dropped=0, psi_score=0.01, cache_epoch=1)
        rows = self.svc.list_receipts(limit=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0].request_id, "r_4")

    def test_distinct_digests_tracked_across_upgrades(self) -> None:
        b1, fb1 = self._sample_batch_and_fb("r_d1", 0, "TIER_0_HEALTHY_LIVE")
        self.svc.record_issuance(self.edition, b1, fb1, leakage_dropped=0, psi_score=0.01, cache_epoch=1)
        ed2 = self.catalog.publish_edition(
            {
                "edition_id": "menu_v3",
                "effective_start_ts": 1890000000000,
                "effective_end_ts": 1950000000000,
                "slot_aliases": {},
                "taste_histogram": {"spicy": 0.5, "savory": 0.5},
                "price_scale": {"mean": 3000.0, "std": 900.0},
                "calorie_scale": {"mean": 600.0, "std": 150.0},
            },
            expected_revision=0,
            activate=True,
        ).edition
        b2, fb2 = self._sample_batch_and_fb("r_d2", 0, "TIER_0_HEALTHY_LIVE")
        self.svc.record_issuance(ed2, b2, fb2, leakage_dropped=0, psi_score=0.02, cache_epoch=2)
        stats = self.svc.summarize()
        self.assertEqual(len(stats.distinct_digests), 2)

    def test_empty_receipt_table_summarizes_cleanly(self) -> None:
        stats = self.svc.summarize()
        self.assertEqual(stats.total_events, 0)
        self.assertEqual(stats.degraded_events, 0)
        self.assertEqual(stats.distinct_digests, [])


if __name__ == "__main__":
    unittest.main()
