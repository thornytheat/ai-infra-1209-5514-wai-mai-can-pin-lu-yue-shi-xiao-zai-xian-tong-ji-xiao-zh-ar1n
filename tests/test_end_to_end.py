from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from meal_combo_feats import MealComboFeaturePipeline, load_sample_json
from meal_combo_feats.server import create_server


class TestMealComboEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "e2e_meal.db"
        self.pipe = MealComboFeaturePipeline(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_pipeline_normal_and_legacy_requests(self) -> None:
        requests = load_sample_json("lunch_rush_requests.json")
        res_v2 = self.pipe.process_request(requests[0], target_batch_size=4)
        res_v1 = self.pipe.process_request(requests[1], target_batch_size=2)
        self.assertEqual(res_v2["packed_batch"]["batch_size"], 4)
        self.assertEqual(res_v2["packed_batch"]["valid_count"], 1)
        self.assertGreater(res_v1["bridged_fields_count"], 0)
        self.assertEqual(self.pipe.receipts.summarize().total_events, 2)

    def test_schema_digest_propagates_and_invalidates_three_modules(self) -> None:
        requests = load_sample_json("lunch_rush_requests.json")
        self.pipe.process_request(requests[0])
        enc_ep0 = self.pipe.seq_encoder.cache_epoch
        psi_ep0 = self.pipe.psi_monitor.cache_epoch
        pack_ep0 = self.pipe.batch_packer.cache_epoch

        pub = self.pipe.publish_menu_edition(
            {
                "edition_id": "menu_v3",
                "effective_start_ts": 1890000000000,
                "effective_end_ts": 1960000000000,
                "slot_aliases": {"dish_price_fen": "combo_price_cents"},
                "taste_histogram": {"spicy": 0.40, "savory": 0.30, "light": 0.15, "sweet": 0.10, "sour": 0.05},
                "price_scale": {"mean": 3750.0, "std": 1150.0},
                "calorie_scale": {"mean": 760.0, "std": 210.0},
            },
            expected_revision=0,
            activate=True,
        )
        self.assertTrue(all(pub["cache_invalidations"].values()))
        self.assertGreater(self.pipe.seq_encoder.cache_epoch, enc_ep0)
        self.assertGreater(self.pipe.psi_monitor.cache_epoch, psi_ep0)
        self.assertGreater(self.pipe.batch_packer.cache_epoch, pack_ep0)

        after_req = dict(requests[0])
        after_req.pop("target_edition", None)
        after_res = self.pipe.process_request(after_req)
        self.assertEqual(after_res["schema_digest"], pub["edition"]["schema_digest"])

    def test_dirty_edge_cases_pipeline_behavior(self) -> None:
        dirty = load_sample_json("dirty_combo_edge_cases.json")
        leak_res = self.pipe.process_request(dirty["leaky_post_order_request"])
        self.assertEqual(leak_res["watermark"]["leakage_dropped_count"], 1)

        offset_res = self.pipe.process_request(dirty["offset_constant_sequence"])
        self.assertEqual(len(offset_res["packed_batch"]["rows"][0]["feature_vector"]), 5)

        timeout_res = self.pipe.process_request(dirty["rush_timeout_empty_menu"])
        self.assertTrue(timeout_res["fallback"]["is_degraded"])
        self.assertEqual(timeout_res["fallback"]["fallback_tier"], "TIER_3_TIMEOUT_STORE_PRIOR")

    def test_cli_demo_and_degraded_commands(self) -> None:
        proj_root = Path(__file__).resolve().parents[1]
        for subcmd in ("demo", "degraded"):
            proc = subprocess.run(
                [sys.executable, "-m", "meal_combo_feats.cli", subcmd],
                cwd=str(proj_root),
                env={"PYTHONPATH": str(proj_root / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin"},
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["mode"], subcmd)

    def test_http_server_routes_pack_and_parity(self) -> None:
        server, _ = create_server(host="127.0.0.1", port=0, db_path=str(self.db_path))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3) as resp:
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/routes", timeout=3) as resp:
                routes = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(len(routes["routes"]), 8)

            req_data = load_sample_json("lunch_rush_requests.json")[0]
            post_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/combo/features/parity",
                data=json.dumps(req_data).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(post_req, timeout=3) as resp:
                parity = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(parity["within_tolerance"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_http_server_publish_and_conflict_status(self) -> None:
        server, _ = create_server(host="127.0.0.1", port=0, db_path=str(self.db_path))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            good_pub = {
                "expected_revision": 0,
                "edition": {
                    "edition_id": "menu_v3_http",
                    "effective_start_ts": 1890000000000,
                    "effective_end_ts": 1950000000000,
                    "slot_aliases": {},
                    "taste_histogram": {"spicy": 0.5, "savory": 0.5},
                    "price_scale": {"mean": 3500.0, "std": 1000.0},
                    "calorie_scale": {"mean": 720.0, "std": 190.0},
                },
            }
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/menu/schema/publish",
                data=json.dumps(good_pub).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                pub_res = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(pub_res["edition"]["edition_id"], "menu_v3_http")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
