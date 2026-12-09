from __future__ import annotations

import json
import os
import signal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from meal_combo_feats import MealComboFeaturePipeline
from meal_combo_feats.core import LunchLedgerError, SchemaIntervalOverlapError, StaleMenuRevisionError

ROUTE_SPECS: list[dict[str, str]] = [
    {"method": "GET", "path": "/healthz", "summary": "Service liveness and active schema digest"},
    {"method": "GET", "path": "/routes", "summary": "Registered HTTP API endpoints"},
    {"method": "GET", "path": "/v1/menu/schema", "summary": "Active menu schema edition and history"},
    {"method": "POST", "path": "/v1/menu/schema/publish", "summary": "Publish or upgrade menu schema with optimistic lock"},
    {"method": "POST", "path": "/v1/combo/features/pack", "summary": "Run watermark guard, encoder, PSI monitor, fallback, and batch pack"},
    {"method": "POST", "path": "/v1/combo/features/parity", "summary": "Verify batch=1 vs padded batch=8 feature invariance"},
    {"method": "GET", "path": "/v1/combo/receipts", "summary": "List persisted combo feature receipts and downgrade counters"},
    {"method": "GET", "path": "/v1/taste/psi", "summary": "Inspect latest taste PSI drift report and cache epoch"},
]


def _make_handler(pipeline: MealComboFeaturePipeline) -> type[BaseHTTPRequestHandler]:
    class MealComboRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON request body must be an object")
            return parsed

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            get_table: dict[str, Callable[[], tuple[int, dict[str, Any]]]] = {
                "/healthz": lambda: (
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": "meal_combo_feats",
                        "active_edition": pipeline.catalog.get_active_edition().edition_id,
                        "schema_digest": pipeline.catalog.get_active_edition().schema_digest,
                    },
                ),
                "/routes": lambda: (HTTPStatus.OK, {"routes": ROUTE_SPECS}),
                "/v1/menu/schema": lambda: (
                    HTTPStatus.OK,
                    {
                        "active": pipeline.catalog.get_active_edition().to_dict(),
                        "editions": [e.to_dict() for e in pipeline.catalog.list_editions()],
                    },
                ),
                "/v1/combo/receipts": lambda: (
                    HTTPStatus.OK,
                    {
                        "summary": pipeline.receipts.summarize().to_dict(),
                        "receipts": [
                            r.to_dict()
                            for r in pipeline.receipts.list_receipts(
                                limit=int((qs.get("limit") or ["50"])[0])
                            )
                        ],
                    },
                ),
                "/v1/taste/psi": lambda: (HTTPStatus.OK, pipeline.psi_monitor.latest_summary()),
            }

            handler = get_table.get(path)
            if handler is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND", "path": path})
                return
            try:
                status, payload = handler()
                self._send_json(status, payload)
            except LunchLedgerError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": type(exc).__name__, "message": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()
                if path == "/v1/menu/schema/publish":
                    edition_payload = body.get("edition", body)
                    expected_rev = body.get("expected_revision")
                    activate = bool(body.get("activate", True))
                    res = pipeline.publish_menu_edition(edition_payload, expected_revision=expected_rev, activate=activate)
                    self._send_json(HTTPStatus.OK, res)
                    return
                if path == "/v1/combo/features/pack":
                    batch_size = int(body.get("target_batch_size", 1))
                    res = pipeline.process_request(body, target_batch_size=batch_size)
                    self._send_json(HTTPStatus.OK, res)
                    return
                if path == "/v1/combo/features/parity":
                    res = pipeline.check_parity(body)
                    self._send_json(HTTPStatus.OK, res)
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND", "path": path})
            except (SchemaIntervalOverlapError, StaleMenuRevisionError) as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": type(exc).__name__, "message": str(exc)})
            except (LunchLedgerError, ValueError, KeyError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": type(exc).__name__, "message": str(exc)})

    return MealComboRequestHandler


def create_server(
    host: str = "0.0.0.0",
    port: int = 8000,
    db_path: str | None = None,
) -> tuple[ThreadingHTTPServer, MealComboFeaturePipeline]:
    resolved_db = db_path or os.environ.get("MEAL_DB_PATH") or "/tmp/meal_combo.db"
    pipeline = MealComboFeaturePipeline(resolved_db)
    server = ThreadingHTTPServer((host, port), _make_handler(pipeline))
    return server, pipeline


def main() -> int:
    host = os.environ.get("MEAL_HOST", "0.0.0.0")
    port = int(os.environ.get("MEAL_PORT", "8000"))
    server, _ = create_server(host=host, port=port)

    def _shutdown(_signum: int, _frame: Any) -> None:
        server.shutdown()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
