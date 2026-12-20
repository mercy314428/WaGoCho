"""Flask backend for the Japanese Vocabulary & FSRS WebUI."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request, send_file

from db import (
    BUNDLE_DIR,
    DATA_DIR,
    DB_PATH,
    db_session,
    ensure_seed_db,
    get_settings,
    init_db,
    update_settings,
)
from fsrs_engine import apply_review, get_study_queue, preview_ratings
from grammar import conjugate_word
from story_mnemonic import generate_mnemonic_for_vocab, generate_story, test_llm_connection

app = Flask(
    __name__,
    template_folder=str(BUNDLE_DIR / "templates"),
    static_folder=str(BUNDLE_DIR / "static"),
)
TTS_CACHE_DIR = DATA_DIR / "tts_cache"


def _serialize_vocab(row: Any, progress_row: Any = None, desired_retention: float = 0.9) -> dict[str, Any]:
    examples = json.loads(row["examples_json"] or "[]")
    conj = conjugate_word(row["word"], row["reading"], row["pos_code"], row["pos"])
    previews = preview_ratings(progress_row, row["id"], desired_retention=desired_retention)

    progress_data = None
    if progress_row is not None and progress_row["card_id"] is not None:
        progress_data = {
            "state": progress_row["state"],
            "stability": progress_row["stability"],
            "difficulty": progress_row["difficulty"],
            "due": progress_row["due"],
            "last_review": progress_row["last_review"],
            "reps": progress_row["reps"],
            "lapses": progress_row["lapses"],
            "is_mastered": bool(progress_row["is_mastered"]),
        }

    return {
        "id": row["id"],
        "word": row["word"],
        "reading": row["reading"],
        "jlpt_level": row["jlpt_level"],
        "pos": row["pos"],
        "pos_code": row["pos_code"],
        "meaning_zh": row["meaning_zh"],
        "pitch_accent": row["pitch_accent"],
        "examples": examples,
        "mnemonic": row["mnemonic"],
        "mnemonic_type": row["mnemonic_type"],
        "is_starred": bool(row["is_starred"]),
        "notes": row["notes"],
        "conjugation": conj,
        "rating_previews": previews,
        "progress": progress_data,
    }


@app.route("/")
def index() -> str:
    return render_template("index.html")


@app.route("/api/study/queue", methods=["GET"])
def api_study_queue():
    with db_session(DB_PATH) as conn:
        settings = get_settings(conn)
        q = get_study_queue(
            conn,
            active_levels=settings["active_levels"],
            daily_new_limit=settings["daily_new_limit"],
            limit=40,
        )
        cards = []
        for row in q["cards"]:
            prog = row if row["card_id"] is not None else None
            cards.append(_serialize_vocab(row, prog, settings["desired_retention"]))
        return jsonify(
            {
                "due_count": q["due_count"],
                "new_remaining": q["new_remaining"],
                "new_studied_today": q["new_studied_today"],
                "cards": cards,
            }
        )


@app.route("/api/study/review", methods=["POST"])
def api_study_review():
    data = request.get_json(force=True) or {}
    vocab_id = int(data["vocab_id"])
    rating = int(data["rating"])
    duration_ms = data.get("duration_ms")
    with db_session(DB_PATH) as conn:
        settings = get_settings(conn)
        result = apply_review(
            conn,
            vocab_id=vocab_id,
            rating_int=rating,
            duration_ms=duration_ms,
            desired_retention=settings["desired_retention"],
        )
        return jsonify(result)


@app.route("/api/vocab/<int:vocab_id>", methods=["GET"])
def api_vocab_detail(vocab_id: int):
    with db_session(DB_PATH) as conn:
        settings = get_settings(conn)
        row = conn.execute("SELECT * FROM vocab WHERE id = ?", (vocab_id,)).fetchone()
        if not row:
            return jsonify({"error": "Not found"}), 404
        prog = conn.execute("SELECT * FROM card_progress WHERE vocab_id = ?", (vocab_id,)).fetchone()
        return jsonify(_serialize_vocab(row, prog, settings["desired_retention"]))


@app.route("/api/vocab/<int:vocab_id>/star", methods=["POST"])
def api_vocab_star(vocab_id: int):
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT is_starred FROM vocab WHERE id = ?", (vocab_id,)).fetchone()
        if not row:
            return jsonify({"error": "Not found"}), 404
        new_val = 0 if row["is_starred"] else 1
        conn.execute("UPDATE vocab SET is_starred = ? WHERE id = ?", (new_val, vocab_id))
        return jsonify({"id": vocab_id, "is_starred": bool(new_val)})


@app.route("/api/vocab/<int:vocab_id>/master", methods=["POST"])
def api_vocab_master(vocab_id: int):
    with db_session(DB_PATH) as conn:
        prog = conn.execute("SELECT is_mastered FROM card_progress WHERE vocab_id = ?", (vocab_id,)).fetchone()
        now_iso = datetime.now(timezone.utc).isoformat()
        if prog is None:
            conn.execute(
                """
                INSERT INTO card_progress (vocab_id, card_id, state, step, due, reps, lapses, is_mastered)
                VALUES (?, ?, 2, 0, ?, 1, 0, 1)
                """,
                (vocab_id, vocab_id, now_iso),
            )
            return jsonify({"id": vocab_id, "is_mastered": True})
        new_val = 0 if prog["is_mastered"] else 1
        conn.execute("UPDATE card_progress SET is_mastered = ? WHERE vocab_id = ?", (new_val, vocab_id))
        return jsonify({"id": vocab_id, "is_mastered": bool(new_val)})


@app.route("/api/vocab/<int:vocab_id>/notes", methods=["POST"])
def api_vocab_notes(vocab_id: int):
    data = request.get_json(force=True) or {}
    with db_session(DB_PATH) as conn:
        row = conn.execute("SELECT id FROM vocab WHERE id = ?", (vocab_id,)).fetchone()
        if not row:
            return jsonify({"error": "Not found"}), 404
        if "notes" in data:
            conn.execute("UPDATE vocab SET notes = ? WHERE id = ?", (str(data["notes"]), vocab_id))
        if "mnemonic" in data:
            mtype = str(data.get("mnemonic_type") or "自訂邪修")
            conn.execute(
                "UPDATE vocab SET mnemonic = ?, mnemonic_type = ? WHERE id = ?",
                (str(data["mnemonic"]), mtype, vocab_id),
            )
        return jsonify({"ok": True})


@app.route("/api/vocab/<int:vocab_id>/mnemonic/generate", methods=["POST"])
def api_vocab_generate_mnemonic(vocab_id: int):
    data = request.get_json(silent=True) or {}
    force = bool(data.get("force", False))
    with db_session(DB_PATH) as conn:
        settings = get_settings(conn)
        row = conn.execute("SELECT * FROM vocab WHERE id = ?", (vocab_id,)).fetchone()
        if not row:
            return jsonify({"error": "Not found"}), 404
        res = generate_mnemonic_for_vocab(conn, row, settings, force=force)
        return jsonify(res)


@app.route("/api/vocab", methods=["GET"])
def api_vocab_search():
    q = (request.args.get("q") or "").strip()
    level = request.args.get("level")
    pos_code = (request.args.get("pos_code") or "").strip()
    status = (request.args.get("status") or "all").strip()
    page = max(1, int(request.args.get("page", 1)))
    per_page = min(100, max(10, int(request.args.get("per_page", 30))))

    where = ["1=1"]
    params: list[Any] = []

    if q:
        where.append("(v.word LIKE ? OR v.reading LIKE ? OR v.meaning_zh LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if level and level.isdigit():
        where.append("v.jlpt_level = ?")
        params.append(int(level))
    if pos_code:
        if pos_code == "v5":
            where.append("v.pos_code LIKE 'v5%'")
        elif pos_code == "onbin_sokuon":
            where.append("v.pos_code IN ('v5u','v5t','v5r','v5k-s')")
        elif pos_code == "onbin_hatsu":
            where.append("v.pos_code IN ('v5n','v5b','v5m')")
        elif pos_code == "onbin_i":
            where.append("v.pos_code IN ('v5k','v5g')")
        else:
            where.append("v.pos_code = ?")
            params.append(pos_code)

    if status == "new":
        where.append("cp.vocab_id IS NULL")
    elif status == "learning":
        where.append("cp.vocab_id IS NOT NULL AND cp.is_mastered = 0")
    elif status == "mastered":
        where.append("cp.is_mastered = 1")
    elif status == "starred":
        where.append("v.is_starred = 1")
    elif status == "lapsed":
        where.append("cp.lapses > 0")

    where_sql = " AND ".join(where)
    offset = (page - 1) * per_page

    with db_session(DB_PATH) as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM vocab v LEFT JOIN card_progress cp ON cp.vocab_id = v.id WHERE {where_sql}",
            params,
        ).fetchone()["cnt"]

        rows = conn.execute(
            f"""
            SELECT v.*, cp.state, cp.reps, cp.lapses, cp.due, cp.is_mastered
            FROM vocab v
            LEFT JOIN card_progress cp ON cp.vocab_id = v.id
            WHERE {where_sql}
            ORDER BY v.jlpt_level DESC, v.id ASC
            LIMIT ? OFFSET ?
            """,
            (*params, per_page, offset),
        ).fetchall()

        items = [
            {
                "id": r["id"],
                "word": r["word"],
                "reading": r["reading"],
                "jlpt_level": r["jlpt_level"],
                "pos": r["pos"],
                "pos_code": r["pos_code"],
                "meaning_zh": r["meaning_zh"],
                "pitch_accent": r["pitch_accent"],
                "is_starred": bool(r["is_starred"]),
                "reps": r["reps"] or 0,
                "lapses": r["lapses"] or 0,
                "is_mastered": bool(r["is_mastered"]) if r["is_mastered"] is not None else False,
            }
            for r in rows
        ]
        return jsonify({"total": total, "page": page, "per_page": per_page, "items": items})


@app.route("/api/stats", methods=["GET"])
def api_stats():
    with db_session(DB_PATH) as conn:
        today = datetime.now(timezone.utc).date()
        today_str = today.isoformat()

        reviews_today = conn.execute(
            "SELECT COUNT(*) AS cnt FROM review_logs WHERE substr(review_datetime, 1, 10) = ?",
            (today_str,),
        ).fetchone()["cnt"]

        # Streak calculation
        day_rows = conn.execute(
            "SELECT DISTINCT substr(review_datetime, 1, 10) AS d FROM review_logs ORDER BY d DESC"
        ).fetchall()
        days_set = {r["d"] for r in day_rows}
        streak = 0
        cursor = today if today_str in days_set else today - timedelta(days=1)
        while cursor.isoformat() in days_set:
            streak += 1
            cursor -= timedelta(days=1)

        # Level breakdown
        levels = []
        for lv in (5, 4, 3, 2, 1):
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN cp.vocab_id IS NOT NULL THEN 1 ELSE 0 END) AS started,
                    SUM(CASE WHEN cp.is_mastered = 1 OR (cp.stability IS NOT NULL AND cp.stability >= 21) THEN 1 ELSE 0 END) AS mastered
                FROM vocab v
                LEFT JOIN card_progress cp ON cp.vocab_id = v.id
                WHERE v.jlpt_level = ?
                """,
                (lv,),
            ).fetchone()
            levels.append(
                {
                    "level": lv,
                    "total": row["total"] or 0,
                    "started": row["started"] or 0,
                    "mastered": row["mastered"] or 0,
                }
            )

        # Top lapsed words (錯題榜)
        lapsed_rows = conn.execute(
            """
            SELECT v.id, v.word, v.reading, v.jlpt_level, v.meaning_zh, cp.lapses, cp.reps
            FROM card_progress cp
            JOIN vocab v ON v.id = cp.vocab_id
            WHERE cp.lapses > 0
            ORDER BY cp.lapses DESC, cp.reps DESC
            LIMIT 10
            """
        ).fetchall()

        # Last 7 days review counts
        daily_history = []
        for i in range(6, -1, -1):
            d = (today - timedelta(days=i)).isoformat()
            cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM review_logs WHERE substr(review_datetime, 1, 10) = ?",
                (d,),
            ).fetchone()["cnt"]
            daily_history.append({"date": d[5:], "count": cnt})

        return jsonify(
            {
                "reviews_today": reviews_today,
                "streak": streak,
                "levels": levels,
                "top_lapsed": [dict(r) for r in lapsed_rows],
                "daily_history": daily_history,
            }
        )


@app.route("/api/stories", methods=["GET"])
def api_stories_list():
    with db_session(DB_PATH) as conn:
        rows = conn.execute("SELECT * FROM stories ORDER BY id DESC LIMIT 30").fetchall()
        items = [
            {
                "id": r["id"],
                "title": r["title"],
                "jlpt_level": r["jlpt_level"],
                "target_vocab_ids": json.loads(r["target_vocab_ids_json"] or "[]"),
                "content_ja": r["content_ja"],
                "content_zh": r["content_zh"],
                "tokens": json.loads(r["tokens_json"] or "[]"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
        return jsonify({"items": items})


@app.route("/api/stories/generate", methods=["POST"])
def api_stories_generate():
    data = request.get_json(force=True) or {}
    mode = data.get("mode", "new")
    count = min(10, max(3, int(data.get("count", 6))))
    max_level = min(5, max(1, int(data.get("max_level", 5))))
    custom_ids = data.get("vocab_ids") or []

    with db_session(DB_PATH) as conn:
        settings = get_settings(conn)
        if custom_ids:
            placeholders = ",".join("?" for _ in custom_ids)
            rows = conn.execute(
                f"SELECT * FROM vocab WHERE id IN ({placeholders})", custom_ids
            ).fetchall()
        elif mode == "lapsed":
            rows = conn.execute(
                """
                SELECT v.* FROM vocab v
                JOIN card_progress cp ON cp.vocab_id = v.id
                WHERE cp.lapses > 0
                ORDER BY cp.lapses DESC, RANDOM()
                LIMIT ?
                """,
                (count,),
            ).fetchall()
        elif mode == "starred":
            rows = conn.execute(
                "SELECT * FROM vocab WHERE is_starred = 1 ORDER BY RANDOM() LIMIT ?",
                (count,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT v.* FROM vocab v
                LEFT JOIN card_progress cp ON cp.vocab_id = v.id
                WHERE v.jlpt_level >= ?
                ORDER BY CASE WHEN cp.vocab_id IS NULL THEN 0 ELSE 1 END, RANDOM()
                LIMIT ?
                """,
                (max_level, count),
            ).fetchall()

        if not rows:
            return jsonify({"error": "找不到符合條件的單字可組故事"}), 400

        story = generate_story(conn, list(rows), settings, max_level=max_level)
        return jsonify(story)


@app.route("/api/tts", methods=["GET"])
def api_tts():
    text = (request.args.get("text") or "").strip()
    if not text or len(text) > 500:
        return jsonify({"error": "Invalid text"}), 400

    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
    mp3_path = TTS_CACHE_DIR / f"{key}.mp3"

    if not mp3_path.exists():
        try:
            import edge_tts

            async def _synth() -> None:
                comm = edge_tts.Communicate(text, "ja-JP-NanamiNeural")
                await comm.save(str(mp3_path))

            asyncio.run(_synth())
        except Exception as exc:
            return jsonify({"error": f"TTS unavailable: {exc}"}), 503

    return send_file(mp3_path, mimetype="audio/mpeg")


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    with db_session(DB_PATH) as conn:
        if request.method == "POST":
            data = request.get_json(force=True) or {}
            return jsonify(update_settings(conn, data))
        return jsonify(get_settings(conn))


@app.route("/api/settings/test-llm", methods=["POST"])
def api_settings_test_llm():
    data = request.get_json(silent=True) or {}
    with db_session(DB_PATH) as conn:
        settings = get_settings(conn)
        for k in ("llm_provider", "llm_api_key", "llm_model", "llm_base_url"):
            if k in data:
                settings[k] = data[k]
        return jsonify(test_llm_connection(settings))


@app.route("/api/export", methods=["GET"])
def api_export():
    with db_session(DB_PATH) as conn:
        progress = [dict(r) for r in conn.execute("SELECT * FROM card_progress").fetchall()]
        custom_vocab = [
            dict(r)
            for r in conn.execute(
                "SELECT id, word, reading, mnemonic, mnemonic_type, notes, is_starred "
                "FROM vocab WHERE mnemonic != '' OR notes != '' OR is_starred = 1"
            ).fetchall()
        ]
        stories = [dict(r) for r in conn.execute("SELECT * FROM stories").fetchall()]
        return jsonify(
            {
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "progress": progress,
                "custom_vocab": custom_vocab,
                "stories": stories,
            }
        )


@app.route("/api/network-info", methods=["GET"])
def api_network_info():
    lan_ip = _get_lan_ip()
    return jsonify(
        {
            "local_url": "http://127.0.0.1:5000",
            "mobile_url": f"http://{lan_ip}:5000",
            "db_path": str(DB_PATH),
        }
    )


def _get_lan_ip() -> str:
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    ensure_seed_db(DB_PATH)
    init_db(DB_PATH)
    lan_ip = _get_lan_ip()
    print("=" * 48)
    print("和語帳 WaGoCho 已啟動！")
    print(f"電腦瀏覽器：http://127.0.0.1:5000")
    print(f"手機同 Wi-Fi：http://{lan_ip}:5000")
    print(f"資料庫位置：{DB_PATH}")
    print("關閉此視窗即可停止服務。")
    print("=" * 48)
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:5000")).start()
    app.run(host="0.0.0.0", port=5000, debug=False)
