from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from meal_combo_feats import MealComboFeaturePipeline, load_sample_json


def _run_demo(db_path: str | None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmpdir:
        target_db = Path(db_path) if db_path else Path(tmpdir) / "demo_meal.db"
        pipe = MealComboFeaturePipeline(target_db)
        requests = load_sample_json("lunch_rush_requests.json")
        results = [pipe.process_request(req, target_batch_size=4) for req in requests]
        parity = pipe.check_parity(requests[0])

        new_edition = {
            "edition_id": "menu_v3",
            "effective_start_ts": 1890000000000,
            "effective_end_ts": 1950000000000,
            "slot_aliases": {"dish_price_fen": "combo_price_cents", "kcal": "combo_energy_kcal", "flavor": "primary_taste"},
            "taste_histogram": {"spicy": 0.32, "savory": 0.31, "light": 0.21, "sweet": 0.09, "sour": 0.07},
            "price_scale": {"mean": 3600.0, "std": 1120.0},
            "calorie_scale": {"mean": 730.0, "std": 200.0},
        }
        evolved = pipe.publish_menu_edition(new_edition, expected_revision=0, activate=True)
        post_req = dict(requests[0])
        post_req.pop("target_edition", None)
        post_evolve = pipe.process_request(post_req, target_batch_size=1)
        summary = pipe.receipts.summarize().to_dict()
        return {
            "mode": "demo",
            "initial_requests": results,
            "batch1_vs_batch8_parity": parity,
            "schema_evolution": evolved,
            "post_evolution_request": post_evolve,
            "receipt_summary": summary,
        }


def _run_degraded(db_path: str | None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmpdir:
        target_db = Path(db_path) if db_path else Path(tmpdir) / "degraded_meal.db"
        pipe = MealComboFeaturePipeline(target_db)
        dirty = load_sample_json("dirty_combo_edge_cases.json")
        leak_res = pipe.process_request(dirty["leaky_post_order_request"])
        offset_res = pipe.process_request(dirty["offset_constant_sequence"])
        timeout_res = pipe.process_request(dirty["rush_timeout_empty_menu"])
        return {
            "mode": "degraded",
            "leaky_post_order": leak_res,
            "offset_constant_sequence": offset_res,
            "rush_timeout_empty_menu": timeout_res,
            "receipt_summary": pipe.receipts.summarize().to_dict(),
        }


def _cmd_pack_combo(args: argparse.Namespace) -> dict[str, Any]:
    payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
    pipe = MealComboFeaturePipeline(args.db_path)
    return pipe.process_request(payload, target_batch_size=args.batch_size)


def _cmd_evolve_menu(args: argparse.Namespace) -> dict[str, Any]:
    payload = json.loads(Path(args.edition_json).read_text(encoding="utf-8"))
    pipe = MealComboFeaturePipeline(args.db_path)
    return pipe.publish_menu_edition(payload, expected_revision=args.expected_revision, activate=not args.no_activate)


def _cmd_inspect_audit(args: argparse.Namespace) -> dict[str, Any]:
    pipe = MealComboFeaturePipeline(args.db_path)
    return {
        "active_edition": pipe.catalog.get_active_edition().to_dict(),
        "summary": pipe.receipts.summarize(limit=args.limit).to_dict(),
        "receipts": [r.to_dict() for r in pipe.receipts.list_receipts(limit=args.limit)],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="meal-combo-feats", description="Meal combo feature version & fallback CLI")
    parser.add_argument("--db-path", default=None, help="SQLite WAL ledger path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("demo", help="Run normal lunch-rush feature packing and schema evolution demo")
    sub.add_parser("degraded", help="Run dirty-data leakage, 1e5 constant offset, and rush timeout degraded demo")

    pack_p = sub.add_parser("pack-combo", help="Pack combo feature batch from a request JSON file")
    pack_p.add_argument("--input-json", required=True)
    pack_p.add_argument("--batch-size", type=int, default=1)
    pack_p.add_argument("--db-path", default="./meal_combo.db")

    evolve_p = sub.add_parser("evolve-menu", help="Publish a menu schema edition with optimistic lock")
    evolve_p.add_argument("--edition-json", required=True)
    evolve_p.add_argument("--expected-revision", type=int, default=None)
    evolve_p.add_argument("--no-activate", action="store_true")
    evolve_p.add_argument("--db-path", default="./meal_combo.db")

    audit_p = sub.add_parser("inspect-audit", help="Inspect SQLite WAL audit receipts")
    audit_p.add_argument("--limit", type=int, default=20)
    audit_p.add_argument("--db-path", default="./meal_combo.db")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "demo":
        out = _run_demo(args.db_path)
    elif args.command == "degraded":
        out = _run_degraded(args.db_path)
    elif args.command == "pack-combo":
        out = _cmd_pack_combo(args)
    elif args.command == "evolve-menu":
        out = _cmd_evolve_menu(args)
    elif args.command == "inspect-audit":
        out = _cmd_inspect_audit(args)
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
