from __future__ import annotations

import unittest

from meal_combo_feats.order_watermark_guard import OrderWatermarkGuardService


class TestOrderWatermarkGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = OrderWatermarkGuardService(skew_guard_ms=500, lookback_window_ms=86_400_000)
        self.cutoff = 1733371200000

    def test_rejects_post_order_leakage_clicks_trap_42(self) -> None:
        """TRAP-42: clicks after order_cutoff_ts or inside skew guard window are dropped."""
        clicks = [
            {"dish_id": "d_valid", "event_ts": self.cutoff - 2000, "combo_price_cents": 2200, "combo_energy_kcal": 550, "primary_taste": "savory"},
            {"dish_id": "d_skew_leak", "event_ts": self.cutoff - 200, "combo_price_cents": 3000, "combo_energy_kcal": 650, "primary_taste": "spicy"},
            {"dish_id": "d_future_leak", "event_ts": self.cutoff + 5000, "combo_price_cents": 5900, "combo_energy_kcal": 980, "primary_taste": "spicy"},
        ]
        report = self.guard.filter_request_clicks("req_1", clicks, order_cutoff_ts=self.cutoff)
        self.assertEqual([e.dish_id for e in report.accepted_events], ["d_valid"])
        self.assertEqual(report.leakage_dropped_count, 2)
        reasons = {v.dish_id: v.reason for v in report.rejected_violations}
        self.assertEqual(reasons["d_skew_leak"], "WITHIN_SKEW_GUARD_WINDOW")
        self.assertEqual(reasons["d_future_leak"], "POST_ORDER_LEAKAGE")

    def test_exact_watermark_boundary_inclusive_clean(self) -> None:
        clicks = [
            {"dish_id": "d_exact", "event_ts": self.cutoff - 500, "combo_price_cents": 1800, "combo_energy_kcal": 400, "primary_taste": "light"},
        ]
        report = self.guard.filter_request_clicks("req_exact", clicks, order_cutoff_ts=self.cutoff)
        self.assertEqual(len(report.accepted_events), 1)
        self.assertEqual(report.leakage_dropped_count, 0)

    def test_rejects_invalid_and_stale_timestamps(self) -> None:
        clicks = [
            {"dish_id": "d_bad_ts", "event_ts": -10, "combo_price_cents": 1000, "combo_energy_kcal": 300, "primary_taste": "sweet"},
            {"dish_id": "d_stale", "event_ts": self.cutoff - 90_000_000, "combo_price_cents": 1000, "combo_energy_kcal": 300, "primary_taste": "sweet"},
        ]
        report = self.guard.filter_request_clicks("req_bad", clicks, order_cutoff_ts=self.cutoff)
        self.assertEqual(len(report.accepted_events), 0)
        self.assertEqual(report.invalid_ts_count, 2)

    def test_deduplicates_identical_dish_and_timestamp(self) -> None:
        clicks = [
            {"dish_id": "d_dup", "event_ts": self.cutoff - 5000, "combo_price_cents": 2400, "combo_energy_kcal": 500, "primary_taste": "savory"},
            {"dish_id": "d_dup", "event_ts": self.cutoff - 5000, "combo_price_cents": 2400, "combo_energy_kcal": 500, "primary_taste": "savory"},
        ]
        report = self.guard.filter_request_clicks("req_dup", clicks, order_cutoff_ts=self.cutoff)
        self.assertEqual(len(report.accepted_events), 1)
        self.assertEqual(report.dedup_dropped_count, 1)

    def test_deterministic_chronological_sort(self) -> None:
        clicks = [
            {"dish_id": "d_late", "event_ts": self.cutoff - 1000, "combo_price_cents": 2000, "combo_energy_kcal": 400, "primary_taste": "light"},
            {"dish_id": "d_early", "event_ts": self.cutoff - 9000, "combo_price_cents": 2000, "combo_energy_kcal": 400, "primary_taste": "light"},
        ]
        report = self.guard.filter_request_clicks("req_sort", clicks, order_cutoff_ts=self.cutoff)
        self.assertEqual([e.dish_id for e in report.accepted_events], ["d_early", "d_late"])

    def test_summarize_leakage_rate_metrics(self) -> None:
        r1 = self.guard.filter_request_clicks(
            "r1",
            [
                {"dish_id": "a", "event_ts": self.cutoff - 2000, "combo_price_cents": 1500, "combo_energy_kcal": 300, "primary_taste": "light"},
                {"dish_id": "b", "event_ts": self.cutoff + 1000, "combo_price_cents": 1500, "combo_energy_kcal": 300, "primary_taste": "light"},
            ],
            order_cutoff_ts=self.cutoff,
        )
        summary = self.guard.summarize_leakage_rate([r1])
        self.assertEqual(summary["kept_events"], 1)
        self.assertEqual(summary["leakage_dropped"], 1)
        self.assertAlmostEqual(summary["leakage_ratio"], 0.5, places=6)


if __name__ == "__main__":
    unittest.main()
