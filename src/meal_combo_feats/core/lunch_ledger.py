from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class LunchLedgerError(RuntimeError):
    """Base error for meal combo feature persistence and schema governance."""


class SchemaIntervalOverlapError(LunchLedgerError):
    """Raised when a menu schema effective window overlaps an active edition."""


class StaleMenuRevisionError(LunchLedgerError):
    """Raised when optimistic locking detects a stale expected_revision."""


_DDL_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS menu_schema_editions (
        edition_id TEXT PRIMARY KEY,
        revision INTEGER NOT NULL,
        effective_start_ts INTEGER NOT NULL,
        effective_end_ts INTEGER NOT NULL,
        schema_digest TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 0,
        updated_at_ms INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS combo_feat_snapshots (
        snapshot_id TEXT PRIMARY KEY,
        edition_id TEXT NOT NULL,
        schema_digest TEXT NOT NULL,
        downgrade_mask INTEGER NOT NULL,
        batch_rows INTEGER NOT NULL,
        snapshot_json TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS meal_audit_events (
        event_seq INTEGER PRIMARY KEY AUTOINCREMENT,
        request_id TEXT NOT NULL,
        store_id TEXT NOT NULL,
        edition_id TEXT NOT NULL,
        schema_digest TEXT NOT NULL,
        downgrade_mask INTEGER NOT NULL,
        leakage_dropped INTEGER NOT NULL,
        psi_score REAL NOT NULL,
        cache_epoch INTEGER NOT NULL,
        detail_json TEXT NOT NULL,
        recorded_at_ms INTEGER NOT NULL
    )
    """,
)


@contextmanager
def open_meal_store(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open SQLite connection configured in WAL mode with schema bootstrap."""
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        for stmt in _DDL_STATEMENTS:
            conn.execute(stmt)
        yield conn
    finally:
        conn.close()


def commit_json_frame(dest_path: str | Path, payload: dict[str, Any] | list[Any]) -> Path:
    """Atomically write JSON payload using a temporary file and os.replace."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.stem}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, dest)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return dest


def load_meal_defaults(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load default configuration JSON from disk or package-relative fallback."""
    candidates = []
    if config_path is not None:
        candidates.append(Path(config_path))
    env_path = os.environ.get("MEAL_CONFIG_PATH")
    if env_path:
        candidates.append(Path(env_path))
    pkg_root = Path(__file__).resolve().parents[3]
    candidates.append(pkg_root / "configs" / "meal_combo_defaults.json")
    for cand in candidates:
        if cand.is_file():
            return json.loads(cand.read_text(encoding="utf-8"))
    return {
        "service": "meal_combo_feats",
        "default_schema_edition": "menu_v2",
        "psi_alert_threshold": 0.25,
        "psi_epsilon": 1e-6,
        "rush_deadline_ms": 25.0,
        "skew_guard_ms": 500,
        "welford_eps": 1e-8,
        "max_seq_len": 16,
    }
