"""Create a clean seed_vocab.db from vocab.db with all personal data and API keys stripped."""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from db import DEFAULT_SETTINGS


def build_seed_db() -> Path:
    src = ROOT_DIR / "vocab.db"
    dst = ROOT_DIR / "seed_vocab.db"
    if not src.exists():
        raise FileNotFoundError(f"{src} not found. Run scripts/import_vocab.py first.")

    shutil.copy2(src, dst)
    conn = sqlite3.connect(str(dst))
    try:
        conn.execute("DELETE FROM card_progress;")
        conn.execute("DELETE FROM review_logs;")
        conn.execute("DELETE FROM stories;")
        conn.execute("DELETE FROM settings;")
        conn.execute(
            "UPDATE vocab SET is_starred = 0, notes = '', mnemonic = '', mnemonic_type = '';"
        )
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute("INSERT INTO settings (key, value) VALUES (?, ?);", (k, v))
        conn.commit()
        conn.execute("VACUUM;")
    finally:
        conn.close()

    # Verify zero secrets
    check = sqlite3.connect(str(dst))
    row = check.execute("SELECT value FROM settings WHERE key = 'llm_api_key'").fetchone()
    cnt = check.execute("SELECT COUNT(*) FROM vocab").fetchone()[0]
    check.close()
    assert row and row[0] == "", "API key was not cleared!"
    print(f"Created clean {dst.name} ({dst.stat().st_size} bytes, {cnt} vocab entries, API key cleared).")
    return dst


if __name__ == "__main__":
    build_seed_db()
