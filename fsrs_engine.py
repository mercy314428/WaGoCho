"""FSRS (Free Spaced Repetition Scheduler) integration and review queue builder."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from fsrs import Card, Rating, Scheduler

RATING_MAP: dict[int, Rating] = {
    1: Rating.Again,
    2: Rating.Hard,
    3: Rating.Good,
    4: Rating.Easy,
}

RATING_LABELS: dict[int, str] = {
    1: "重來",
    2: "困難",
    3: "通過",
    4: "簡單",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _format_interval(due: datetime, now: datetime) -> str:
    seconds = max(0, int((due - now).total_seconds()))
    if seconds < 60:
        return f"{max(1, seconds)}秒"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}分"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}小時"
    days = round(seconds / 86400)
    if days < 30:
        return f"{days}天"
    months = round(days / 30)
    if months < 12:
        return f"{months}個月"
    years = round(days / 365, 1)
    return f"{years}年"


def _row_to_card(row: sqlite3.Row | None, vocab_id: int) -> Card:
    if row is None:
        return Card(card_id=vocab_id)
    data: dict[str, Any] = {
        "card_id": row["card_id"],
        "state": row["state"],
        "step": row["step"],
        "stability": row["stability"],
        "difficulty": row["difficulty"],
        "due": row["due"],
        "last_review": row["last_review"],
    }
    return Card.from_dict(data)


def preview_ratings(
    progress_row: sqlite3.Row | None,
    vocab_id: int,
    desired_retention: float = 0.9,
) -> dict[int, dict[str, str]]:
    """Return human-readable next interval previews for all 4 FSRS ratings."""
    scheduler = Scheduler(desired_retention=desired_retention, enable_fuzzing=False)
    now = _now_utc()
    base_card = _row_to_card(progress_row, vocab_id)
    previews: dict[int, dict[str, str]] = {}
    for rating_int, rating_enum in RATING_MAP.items():
        next_card, _ = scheduler.review_card(base_card, rating_enum, review_datetime=now)
        previews[rating_int] = {
            "label": RATING_LABELS[rating_int],
            "interval": _format_interval(next_card.due, now),
        }
    return previews


def apply_review(
    conn: sqlite3.Connection,
    vocab_id: int,
    rating_int: int,
    duration_ms: int | None = None,
    desired_retention: float = 0.9,
) -> dict[str, Any]:
    """Apply an FSRS review rating (1=Again, 2=Hard, 3=Good, 4=Easy) and persist."""
    if rating_int not in RATING_MAP:
        raise ValueError(f"Invalid rating: {rating_int}. Must be 1..4.")

    row = conn.execute(
        "SELECT * FROM card_progress WHERE vocab_id = ?", (vocab_id,)
    ).fetchone()
    card = _row_to_card(row, vocab_id)
    state_before = int(card.state.value) if hasattr(card.state, "value") else int(card.state)
    reps_before = row["reps"] if row else 0
    lapses_before = row["lapses"] if row else 0

    scheduler = Scheduler(desired_retention=desired_retention)
    now = _now_utc()
    next_card, _review_log = scheduler.review_card(
        card, RATING_MAP[rating_int], review_datetime=now
    )
    d = next_card.to_dict()
    state_after = int(d["state"])
    new_reps = reps_before + 1
    new_lapses = lapses_before + (1 if rating_int == 1 and reps_before > 0 else 0)

    conn.execute(
        """
        INSERT INTO card_progress (
            vocab_id, card_id, state, step, stability, difficulty,
            due, last_review, reps, lapses, is_mastered
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        ON CONFLICT(vocab_id) DO UPDATE SET
            state = excluded.state,
            step = excluded.step,
            stability = excluded.stability,
            difficulty = excluded.difficulty,
            due = excluded.due,
            last_review = excluded.last_review,
            reps = excluded.reps,
            lapses = excluded.lapses,
            is_mastered = 0
        """,
        (
            vocab_id,
            d["card_id"],
            state_after,
            d["step"],
            d["stability"],
            d["difficulty"],
            d["due"],
            d["last_review"],
            new_reps,
            new_lapses,
        ),
    )

    conn.execute(
        """
        INSERT INTO review_logs (
            vocab_id, rating, review_datetime, review_duration_ms, state_before, state_after
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (vocab_id, rating_int, now.isoformat(), duration_ms, state_before, state_after),
    )

    return {
        "vocab_id": vocab_id,
        "rating": rating_int,
        "interval": _format_interval(next_card.due, now),
        "due": d["due"],
        "stability": d["stability"],
        "difficulty": d["difficulty"],
        "reps": new_reps,
        "lapses": new_lapses,
    }


def get_study_queue(
    conn: sqlite3.Connection,
    active_levels: list[int],
    daily_new_limit: int = 20,
    limit: int = 50,
) -> dict[str, Any]:
    """Fetch due review cards + today's remaining new cards."""
    levels = sorted({int(x) for x in active_levels if 1 <= int(x) <= 5}, reverse=True)
    if not levels:
        levels = [5]

    placeholders = ",".join("?" for _ in levels)
    now_iso = _now_utc().isoformat()
    today_prefix = _now_utc().date().isoformat()

    due_rows = conn.execute(
        f"""
        SELECT v.*, cp.card_id, cp.state, cp.step, cp.stability, cp.difficulty,
               cp.due, cp.last_review, cp.reps, cp.lapses, cp.is_mastered,
               0 AS is_new
        FROM card_progress cp
        JOIN vocab v ON v.id = cp.vocab_id
        WHERE cp.is_mastered = 0
          AND cp.due <= ?
          AND v.jlpt_level IN ({placeholders})
        ORDER BY cp.due ASC
        LIMIT ?
        """,
        (now_iso, *levels, limit),
    ).fetchall()

    # Count how many distinct new words were first reviewed today
    new_today_row = conn.execute(
        """
        SELECT COUNT(*) AS cnt FROM (
            SELECT vocab_id, MIN(review_datetime) AS first_rev
            FROM review_logs
            GROUP BY vocab_id
            HAVING substr(first_rev, 1, 10) = ?
        )
        """,
        (today_prefix,),
    ).fetchone()
    new_studied_today = new_today_row["cnt"] if new_today_row else 0
    remaining_new = max(0, daily_new_limit - new_studied_today)

    new_rows: list[sqlite3.Row] = []
    if remaining_new > 0 and len(due_rows) < limit:
        take = min(remaining_new, limit - len(due_rows))
        new_rows = conn.execute(
            f"""
            SELECT v.*, NULL AS card_id, 1 AS state, 0 AS step, NULL AS stability,
                   NULL AS difficulty, NULL AS due, NULL AS last_review,
                   0 AS reps, 0 AS lapses, 0 AS is_mastered,
                   1 AS is_new
            FROM vocab v
            LEFT JOIN card_progress cp ON cp.vocab_id = v.id
            WHERE cp.vocab_id IS NULL
              AND v.jlpt_level IN ({placeholders})
            ORDER BY v.jlpt_level DESC, v.id ASC
            LIMIT ?
            """,
            (*levels, take),
        ).fetchall()

    return {
        "due_count": len(due_rows),
        "new_remaining": remaining_new,
        "new_studied_today": new_studied_today,
        "cards": list(due_rows) + list(new_rows),
    }
