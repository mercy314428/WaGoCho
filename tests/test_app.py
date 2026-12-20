"""Unit and API tests for 和語帳 (grammar, FSRS, and Flask endpoints)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as flask_app
import db
from fsrs_engine import apply_review, get_study_queue, preview_ratings
from grammar import conjugate_word


class GrammarTests(unittest.TestCase):
    def test_godan_onbin(self):
        kaku = conjugate_word("書く", "かく", "v5k")
        self.assertEqual(kaku["onbin_type"], "イ音便")
        self.assertEqual(len(kaku["forms"]), 6)
        self.assertIn("書い", kaku["forms"][1]["form"])

        iku = conjugate_word("行く", "いく", "v5k-s")
        self.assertIn("促音便", iku["onbin_type"])
        self.assertIn("行っ", iku["forms"][1]["form"])

        nomu = conjugate_word("飲む", "のむ", "v5m")
        self.assertEqual(nomu["onbin_type"], "撥音便")
        self.assertIn("飲ん", nomu["forms"][1]["form"])

        kau = conjugate_word("買う", "かう", "v5u")
        self.assertEqual(kau["onbin_type"], "促音便")
        self.assertIn("買っ", kau["forms"][1]["form"])

    def test_ichidan_and_irregular(self):
        taberu = conjugate_word("食べる", "たべる", "v1")
        self.assertEqual(taberu["grammar_type"], "下一段活用")
        self.assertEqual(taberu["forms"][0]["form"], "食べ")

        miru = conjugate_word("見る", "みる", "v1")
        self.assertEqual(miru["grammar_type"], "上一段活用")

        kuru = conjugate_word("来る", "くる", "vk")
        self.assertIn("カ行變格", kuru["grammar_type"])
        self.assertEqual(kuru["forms"][0]["reading"], "こ")

        suru = conjugate_word("勉強する", "べんきょうする", "vs")
        self.assertIn("サ行變格", suru["grammar_type"])

    def test_adjectives_and_noun(self):
        ii = conjugate_word("いい", "いい", "adj-ix")
        self.assertIn("よく", ii["forms"][1]["form"])

        shizuka = conjugate_word("静か", "しずか", "adj-na")
        self.assertIn("静かな", shizuka["forms"][3]["form"])

        neko = conjugate_word("猫", "ねこ", "n")
        self.assertFalse(neko["conjugatable"])


class AppAndFsrsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        db.init_db(self.db_path)
        with db.db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO vocab (word, reading, jlpt_level, pos, pos_code, meaning_zh, pitch_accent, examples_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("食べる", "たべる", 5, "下一段動詞", "v1", "to eat; 吃", "2", '[{"ja":"パンを食べる。","en":"Eat bread.","zh":""}]'),
            )
            conn.execute(
                """
                INSERT INTO vocab (word, reading, jlpt_level, pos, pos_code, meaning_zh, pitch_accent, examples_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("行く", "いく", 5, "五段動詞", "v5k-s", "to go; 去", "0", '[{"ja":"学校に行く。","en":"Go to school.","zh":""}]'),
            )
            conn.execute(
                """
                INSERT INTO vocab (word, reading, jlpt_level, pos, pos_code, meaning_zh, pitch_accent, examples_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("飲む", "のむ", 5, "五段動詞", "v5m", "to drink; 喝", "1", '[{"ja":"水を飲む。","en":"Drink water.","zh":""}]'),
            )
        self.orig_db_path = flask_app.DB_PATH
        flask_app.DB_PATH = self.db_path
        self.client = flask_app.app.test_client()

    def tearDown(self):
        flask_app.DB_PATH = self.orig_db_path
        self.tmp.cleanup()

    def test_fsrs_4_ratings_and_queue(self):
        with db.db_session(self.db_path) as conn:
            previews = preview_ratings(None, 1)
            self.assertEqual(set(previews.keys()), {1, 2, 3, 4})
            res = apply_review(conn, 1, 3)
            self.assertEqual(res["reps"], 1)
            q = get_study_queue(conn, [5], daily_new_limit=20)
            self.assertEqual(q["new_studied_today"], 1)

    def test_flask_endpoints(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        q = self.client.get("/api/study/queue").get_json()
        self.assertEqual(len(q["cards"]), 3)

        rev = self.client.post("/api/study/review", json={"vocab_id": 1, "rating": 3}).get_json()
        self.assertEqual(rev["rating"], 3)

        vlist = self.client.get("/api/vocab?level=5&pos_code=onbin_sokuon").get_json()
        self.assertEqual(vlist["total"], 1)
        self.assertEqual(vlist["items"][0]["word"], "行く")

        story = self.client.post("/api/stories/generate", json={"mode": "new", "count": 3, "max_level": 5}).get_json()
        self.assertIn("content_ja", story)
        self.assertTrue(len(story["tokens"]) > 0)

        stats = self.client.get("/api/stats").get_json()
        self.assertEqual(stats["reviews_today"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
