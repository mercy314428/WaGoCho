"""Download and import JLPT N5-N1 vocabulary, JMdict POS/examples, and Kanjium pitch accents."""

from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from db import DB_PATH, db_session, init_db
from grammar import I_ROW_KANA

RAW_DIR = ROOT_DIR / "data_raw"
JLPT_URL_TMPL = "https://raw.githubusercontent.com/jamsinclair/open-anki-jlpt-decks/main/src/n{level}.csv"
ACCENTS_URL = "https://raw.githubusercontent.com/mifunetoshiro/kanjium/master/data/source_files/raw/accents.txt"
JMDICT_RELEASES_API = "https://api.github.com/repos/scriptin/jmdict-simplified/releases/latest"

# Priority order for choosing primary pos_code from JMdict tags
POS_PRIORITY = [
    "v5k-s", "v5r-i", "vk", "vs-s", "vs-i", "vs",
    "v5u", "v5k", "v5g", "v5s", "v5t", "v5n", "v5b", "v5m", "v5r",
    "v1", "v1-s",
    "adj-ix", "adj-i", "adj-na",
    "adv", "prt", "conj", "pn", "int", "n",
]

POS_LABELS_ZH: dict[str, str] = {
    "v5u": "五段動詞（ワア行）",
    "v5k": "五段動詞（カ行）",
    "v5k-s": "五段動詞（カ行・特殊音便）",
    "v5g": "五段動詞（ガ行）",
    "v5s": "五段動詞（サ行）",
    "v5t": "五段動詞（タ行）",
    "v5n": "五段動詞（ナ行）",
    "v5b": "五段動詞（バ行）",
    "v5m": "五段動詞（マ行）",
    "v5r": "五段動詞（ラ行）",
    "v5r-i": "五段動詞（ラ行・特殊）",
    "vk": "カ行變格動詞",
    "vs": "サ行變格動詞",
    "vs-i": "サ行變格動詞",
    "vs-s": "サ行變格動詞",
    "adj-i": "い形容詞",
    "adj-ix": "い形容詞（特殊）",
    "adj-na": "な形容詞（形容動詞）",
    "adv": "副詞",
    "prt": "助詞",
    "conj": "接續詞",
    "pn": "代名詞",
    "int": "感動詞",
    "n": "名詞",
    "noun": "名詞",
}


def _download_file(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    print(f"Downloading {url} -> {dest.name} ...")
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    dest.write_bytes(resp.content)
    return dest


def _get_jmdict_examples_zip() -> Path:
    existing = list(RAW_DIR.glob("jmdict-examples-eng-*.json.zip"))
    if existing:
        return existing[0]
    print("Querying jmdict-simplified latest release...")
    rel = requests.get(JMDICT_RELEASES_API, timeout=20).json()
    for asset in rel.get("assets", []):
        name = asset.get("name", "")
        if name.startswith("jmdict-examples-eng-") and name.endswith(".json.zip"):
            return _download_file(asset["browser_download_url"], RAW_DIR / name)
    raise RuntimeError("Could not find jmdict-examples-eng-*.json.zip in latest release")


def load_accents() -> dict[tuple[str, str], str]:
    path = _download_file(ACCENTS_URL, RAW_DIR / "accents.txt")
    accents: dict[tuple[str, str], str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        word, reading, pitch = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if (word, reading) not in accents:
            accents[(word, reading)] = pitch
        if ("", reading) not in accents:
            accents[("", reading)] = pitch
    print(f"Loaded {len(accents)} pitch accent entries.")
    return accents


def _pick_pos_code(tags: list[str], word: str, reading: str) -> str:
    tag_set = set(tags)
    for p in POS_PRIORITY:
        if p in tag_set:
            if p == "vs" and not word.endswith("する"):
                # Many nouns carry 'vs' (suru-noun); keep as 'n' unless it's する itself
                continue
            return p
    if "n" in tag_set or "n-t" in tag_set or "n-adv" in tag_set:
        return "n"
    return "n"


def _pos_label(pos_code: str, reading: str) -> str:
    if pos_code in ("v1", "v1-s"):
        if len(reading) >= 2 and reading.endswith("る"):
            return "上一段動詞" if reading[-2] in I_ROW_KANA else "下一段動詞"
        return "一段動詞"
    return POS_LABELS_ZH.get(pos_code, "名詞")


def load_jmdict_index() -> dict[tuple[str, str], dict[str, Any]]:
    zip_path = _get_jmdict_examples_zip()
    print(f"Parsing {zip_path.name} (this takes ~10-15s)...")
    with zipfile.ZipFile(zip_path, "r") as zf:
        json_name = [n for n in zf.namelist() if n.endswith(".json")][0]
        with zf.open(json_name) as f:
            data = json.load(f)

    index: dict[tuple[str, str], dict[str, Any]] = {}
    reading_fallback: dict[str, dict[str, Any]] = {}

    for entry in data.get("words", []):
        kanji_forms = [k["text"] for k in entry.get("kanji", [])]
        kana_forms = [k["text"] for k in entry.get("kana", [])]
        senses = entry.get("sense", [])
        if not senses or not kana_forms:
            continue

        all_pos: list[str] = []
        examples: list[dict[str, str]] = []
        for s in senses:
            all_pos.extend(s.get("partOfSpeech", []))
            for ex in s.get("examples", []):
                sents = ex.get("sentences", [])
                ja_sent = next((x["text"] for x in sents if x.get("land") == "jpn" or x.get("lang") == "jpn"), "")
                en_sent = next((x["text"] for x in sents if x.get("land") == "eng" or x.get("lang") == "eng"), "")
                if ja_sent and en_sent:
                    examples.append({"ja": ja_sent, "en": en_sent, "zh": ""})

        # Prefer concise natural examples first
        examples.sort(key=lambda x: len(x["ja"]))
        examples = examples[:2]

        primary_word = kanji_forms[0] if kanji_forms else kana_forms[0]
        primary_read = kana_forms[0]
        pos_code = _pick_pos_code(all_pos, primary_word, primary_read)

        info = {
            "pos_code": pos_code,
            "pos_label": _pos_label(pos_code, primary_read),
            "examples": examples,
        }

        for r in kana_forms:
            if r not in reading_fallback:
                reading_fallback[r] = info
            for k in kanji_forms:
                if (k, r) not in index:
                    index[(k, r)] = info
            if (r, r) not in index:
                index[(r, r)] = info

    index["__reading_fallback__"] = reading_fallback  # type: ignore[assignment]
    print(f"Indexed {len(index)} JMdict word-reading pairs.")
    return index


def import_all() -> int:
    init_db(DB_PATH)
    accents = load_accents()
    jmdict = load_jmdict_index()
    reading_fallback: dict[str, dict[str, Any]] = jmdict.pop("__reading_fallback__")  # type: ignore[assignment]

    inserted = 0
    with db_session(DB_PATH) as conn:
        for level in (5, 4, 3, 2, 1):
            csv_path = _download_file(
                JLPT_URL_TMPL.format(level=level),
                RAW_DIR / f"n{level}.csv",
            )
            text = csv_path.read_text(encoding="utf-8")
            reader = csv.DictReader(io.StringIO(text))
            level_count = 0
            for row in reader:
                word = (row.get("expression") or "").strip()
                reading = (row.get("reading") or word).strip()
                meaning = (row.get("meaning") or "").strip()
                if not word:
                    continue

                jm = jmdict.get((word, reading)) or jmdict.get((reading, reading)) or reading_fallback.get(reading)
                if jm:
                    pos_code = jm["pos_code"]
                    pos_label = jm["pos_label"]
                    examples_json = json.dumps(jm["examples"], ensure_ascii=False)
                else:
                    pos_code = "n"
                    pos_label = "名詞"
                    examples_json = "[]"

                pitch = accents.get((word, reading)) or accents.get(("", reading)) or ""

                cur = conn.execute(
                    """
                    INSERT INTO vocab (
                        word, reading, jlpt_level, pos, pos_code,
                        meaning_zh, pitch_accent, examples_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(word, reading) DO UPDATE SET
                        jlpt_level = MAX(vocab.jlpt_level, excluded.jlpt_level),
                        pos = excluded.pos,
                        pos_code = excluded.pos_code,
                        pitch_accent = CASE WHEN vocab.pitch_accent = '' THEN excluded.pitch_accent ELSE vocab.pitch_accent END,
                        examples_json = CASE WHEN vocab.examples_json = '[]' THEN excluded.examples_json ELSE vocab.examples_json END
                    """,
                    (word, reading, level, pos_label, pos_code, meaning, pitch, examples_json),
                )
                if cur.rowcount > 0:
                    level_count += 1
                    inserted += 1
            print(f"Imported N{level}: {level_count} entries")

    print(f"Total processed across N5-N1: {inserted}")
    return inserted


if __name__ == "__main__":
    import_all()
