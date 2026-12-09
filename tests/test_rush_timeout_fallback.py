from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from meal_combo_feats.menu_schema_catalog import MenuSchemaCatalogService
from meal_combo_feats.rush_timeout_fallback import (
    BIT_EMPTY_SEQ,
    BIT_PSI_DRIFT,
    BIT_RUSH_TIMEOUT,
    BIT_SCHEMA_BRIDGE,
    RushTimeoutFallbackService,
)
from meal_combo_feats.taste_psi_monitor.contracts import TastePsiReport


class TestRushTimeoutFallback(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.catalog = MenuSchemaCatalogService(Path(self._tmp.name) / "fb.db")
        self.edition = self.catalog.ensure_seeded()
        self.router = RushTimeoutFallbackService(default_deadline_ms=25.0)
        self.healthy_psi = TastePsiReport(
            schema_digest=self.edition.schema_digest,
            edition_id=self.edition.edition_id,
            psi_score=0.04,
            js_divergence=0.01,
            drift_alert=False,
            status="STABLE",
            zero_div_guarded=False,
            total_valid_samples=20,
            null_samples_skipped=0,
            cache_epoch=1,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_healthy_live_request_has_zero_degrade_mask(self) -> None:
        dec = self.router.resolve_fallback(
            request_id="req_ok",
            store_id="store_1",
            live_vector=[0.1, -0.2, 0.3, 0.9, 0.5],
            seq_len=3,
            elapsed_ms=10.5,
            psi_report=self.healthy_psi,
            edition=self.edition,
        )
        self.assertFalse(dec.is_degraded)
        self.assertEqual(dec.downgrade_mask, 0)
        self.assertEqual(dec.fallback_tier, "TIER_0_HEALTHY_LIVE")

    def test_rush_timeout_sets_bitmask_and_store_prior_trap_44(self) -> None:
        """TRAP-44: rush timeout must raise explicit BIT_RUSH_TIMEOUT flag and switch to deterministic prior."""
        dec = self.router.resolve_fallback(
            request_id="req_slow",
            store_id="store_cbd",
            live_vector=[0.8, 0.7, 0.6, 0.5, 0.4],
            seq_len=3,
            elapsed_ms=39.2,
            psi_report=self.healthy_psi,
            edition=self.edition,
        )
        self.assertTrue(dec.is_degraded)
        self.assertTrue(dec.downgrade_mask & BIT_RUSH_TIMEOUT)
        self.assertEqual(dec.fallback_tier, "TIER_3_TIMEOUT_STORE_PRIOR")
        self.assertEqual(len(dec.resolved_vector), 5)
        self.assertNotEqual(dec.resolved_vector, [0.8, 0.7, 0.6, 0.5, 0.4])

    def test_psi_drift_triggers_damped_blend_tier(self) -> None:
        drift_psi = TastePsiReport(
            schema_digest=self.edition.schema_digest,
            edition_id=self.edition.edition_id,
            psi_score=0.68,
            js_divergence=0.22,
            drift_alert=True,
            status="DRIFT_ALERT",
            zero_div_guarded=False,
            total_valid_samples=20,
            null_samples_skipped=0,
            cache_epoch=1,
        )
        dec = self.router.resolve_fallback(
            request_id="req_drift",
            store_id="store_cbd",
            live_vector=[1.0, 1.0, 1.0, 1.0, 1.0],
            seq_len=4,
            elapsed_ms=11.0,
            psi_report=drift_psi,
            edition=self.edition,
        )
        self.assertTrue(dec.is_degraded)
        self.assertTrue(dec.downgrade_mask & BIT_PSI_DRIFT)
        self.assertEqual(dec.fallback_tier, "TIER_1_DRIFT_DAMPED_BLEND")

    def test_empty_sequence_sets_empty_bitmask(self) -> None:
        dec = self.router.resolve_fallback(
            request_id="req_empty",
            store_id="store_new",
            live_vector=[0.0, 0.0, 0.0, 0.0, 0.0],
            seq_len=0,
            elapsed_ms=7.0,
            psi_report=self.healthy_psi,
            edition=self.edition,
        )
        self.assertTrue(dec.is_degraded)
        self.assertEqual(dec.downgrade_mask, BIT_EMPTY_SEQ)
        self.assertEqual(dec.fallback_tier, "TIER_2_COLD_START_STORE_PRIOR")

    def test_legacy_bridged_fields_sets_bridge_bit_without_degraded_flag(self) -> None:
        dec = self.router.resolve_fallback(
            request_id="req_legacy",
            store_id="store_old",
            live_vector=[0.2, 0.1, 0.4, 0.8, 0.3],
            seq_len=2,
            elapsed_ms=9.0,
            psi_report=self.healthy_psi,
            edition=self.edition,
            bridged_fields_count=3,
        )
        self.assertFalse(dec.is_degraded)
        self.assertEqual(dec.downgrade_mask, BIT_SCHEMA_BRIDGE)
        self.assertEqual(dec.fallback_tier, "TIER_0_BRIDGED_LIVE")

    def test_registered_store_prior_overrides_timeout_vector(self) -> None:
        self.router.register_store_prior("store_vip", [0.11, 0.22, 0.33, 0.44, 0.55])
        dec = self.router.resolve_fallback(
            request_id="req_vip",
            store_id="store_vip",
            live_vector=[0.9, 0.9, 0.9, 0.9, 0.9],
            seq_len=2,
            elapsed_ms=50.0,
            psi_report=self.healthy_psi,
            edition=self.edition,
        )
        self.assertEqual(dec.fallback_tier, "TIER_3_REGISTERED_STORE_PRIOR")
        self.assertEqual(dec.resolved_vector, [0.11, 0.22, 0.33, 0.44, 0.55])


if __name__ == "__main__":
    unittest.main()
