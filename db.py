"""SQLite database schema and connection helpers for the Japanese Vocab app."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def get_bundle_dir() -> Path:
    """Return directory containing bundled read-only assets (templates, static, seed db)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def get_data_dir() -> Path:
    """Return writable directory for user data (vocab.db, tts_cache)."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        try:
            probe = exe_dir / ".wagocho_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return exe_dir
        except OSError:
            local_app = Path(os.environ.get("LOCALAPPDATA") or Path.home())
            fallback = local_app / "WaGoCho"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback
    return Path(__file__).resolve().parent


BUNDLE_DIR = get_bundle_dir()
DATA_DIR = get_data_dir()
DB_PATH = DATA_DIR / "vocab.db"


def ensure_seed_db(db_path: Path = DB_PATH) -> None:
    """Copy bundled seed_vocab.db to db_path on first run if db_path does not exist."""
    if db_path.exists():
        return
    seed_path = BUNDLE_DIR / "seed_vocab.db"
    if seed_path.exists():
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(seed_path, db_path)

DEFAULT_SETTINGS: dict[str, str] = {
    "daily_new_limit": "20",
    "active_levels": json.dumps([5]),  # Start from N5 by default
    "desired_retention": "0.9",
    "show_furigana": "true",
    "auto_play_audio": "false",
    "llm_provider": "none",  # none | gemini | openai | ollama
    "llm_api_key": "",
    "llm_model": "",
    "llm_base_url": "",
}


def get_connection(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: Path | str = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str = DB_PATH) -> None:
    """Create tables and default settings if they do not exist."""
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS vocab (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT NOT NULL,
                reading TEXT NOT NULL,
                jlpt_level INTEGER NOT NULL CHECK (jlpt_level BETWEEN 1 AND 5),
                pos TEXT NOT NULL,
                pos_code TEXT NOT NULL DEFAULT 'noun',
                meaning_zh TEXT NOT NULL,
                pitch_accent TEXT NOT NULL DEFAULT '',
                examples_json TEXT NOT NULL DEFAULT '[]',
                mnemonic TEXT NOT NULL DEFAULT '',
                mnemonic_type TEXT NOT NULL DEFAULT '',
                is_starred INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE(word, reading)
            );

            CREATE INDEX IF NOT EXISTS idx_vocab_level ON vocab(jlpt_level);
            CREATE INDEX IF NOT EXISTS idx_vocab_pos_code ON vocab(pos_code);
            CREATE INDEX IF NOT EXISTS idx_vocab_word ON vocab(word);

            CREATE TABLE IF NOT EXISTS card_progress (
                vocab_id INTEGER PRIMARY KEY REFERENCES vocab(id) ON DELETE CASCADE,
                card_id INTEGER NOT NULL,
                state INTEGER NOT NULL DEFAULT 1,
                step INTEGER DEFAULT 0,
                stability REAL,
                difficulty REAL,
                due TEXT NOT NULL,
                last_review TEXT,
                reps INTEGER NOT NULL DEFAULT 0,
                lapses INTEGER NOT NULL DEFAULT 0,
                is_mastered INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_progress_due ON card_progress(due);

            CREATE TABLE IF NOT EXISTS review_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vocab_id INTEGER NOT NULL REFERENCES vocab(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 4),
                review_datetime TEXT NOT NULL,
                review_duration_ms INTEGER,
                state_before INTEGER,
                state_after INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_logs_datetime ON review_logs(review_datetime);
            CREATE INDEX IF NOT EXISTS idx_logs_vocab ON review_logs(vocab_id);

            CREATE TABLE IF NOT EXISTS stories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                jlpt_level INTEGER NOT NULL DEFAULT 5,
                target_vocab_ids_json TEXT NOT NULL DEFAULT '[]',
                content_ja TEXT NOT NULL,
                content_zh TEXT NOT NULL,
                tokens_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )


def get_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    raw = {row["key"]: row["value"] for row in rows}
    merged = {**DEFAULT_SETTINGS, **raw}
    return {
        "daily_new_limit": int(merged["daily_new_limit"]),
        "active_levels": json.loads(merged["active_levels"]),
        "desired_retention": float(merged["desired_retention"]),
        "show_furigana": merged["show_furigana"].lower() == "true",
        "auto_play_audio": merged["auto_play_audio"].lower() == "true",
        "llm_provider": merged["llm_provider"],
        "llm_api_key": merged["llm_api_key"],
        "llm_model": merged["llm_model"],
        "llm_base_url": merged["llm_base_url"],
    }


def update_settings(conn: sqlite3.Connection, updates: dict[str, Any]) -> dict[str, Any]:
    for key, val in updates.items():
        if key not in DEFAULT_SETTINGS:
            continue
        if isinstance(val, bool):
            serialized = "true" if val else "false"
        elif isinstance(val, (list, dict)):
            serialized = json.dumps(val, ensure_ascii=False)
        else:
            serialized = str(val)
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, serialized),
        )
    return get_settings(conn)
