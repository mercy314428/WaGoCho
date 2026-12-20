"""Mnemonic (邪修記憶法) and multi-word Story Mode (數詞串聯小故事) generator."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import requests

from grammar import conjugate_word

ONBIN_MNEMONIC_HINTS: dict[str, str] = {
    "v5u": "【音便口訣】語尾「う・つ・る」→ 促音便「って」（想像：『鬱（うつ）る』到跳起來『っ』）",
    "v5t": "【音便口訣】語尾「う・つ・る」→ 促音便「って」（想像：『鬱（うつ）る』到跳起來『っ』）",
    "v5r": "【音便口訣】語尾「う・つ・る」→ 促音便「って」（想像：『鬱（うつ）る』到跳起來『っ』）",
    "v5n": "【音便口訣】語尾「ぬ・ぶ・む」→ 撥音便「んで」（口訣：『奴（ぬ）不（ぶ）目（む）』鼻音『ん』）",
    "v5b": "【音便口訣】語尾「ぬ・ぶ・む」→ 撥音便「んで」（口訣：『奴（ぬ）不（ぶ）目（む）』鼻音『ん』）",
    "v5m": "【音便口訣】語尾「ぬ・ぶ・む」→ 撥音便「んで」（口訣：『奴（ぬ）不（ぶ）目（む）』鼻音『ん』）",
    "v5k": "【音便口訣】語尾「く」→ イ音便「いて」（把 k 磨平變成滑順的 i）",
    "v5g": "【音便口訣】語尾「ぐ」→ イ音便「いで」（濁音保留到『で』！）",
    "v5k-s": "【特殊警告】「行く」雖然是『く』結尾，但て形不走イ音便，強制促音便「行って」！",
    "v5s": "【音便口訣】語尾「す」→ 無音便「して」（直接變 し＋て，最乖不搞事）",
}


def _call_llm(settings: dict[str, Any], prompt: str) -> tuple[str | None, str | None]:
    """Call configured LLM provider. Returns (response_text, error_message)."""
    provider = (settings.get("llm_provider") or "none").lower()
    api_key = (settings.get("llm_api_key") or "").strip()
    model = (settings.get("llm_model") or "").strip()
    base_url = (settings.get("llm_base_url") or "").strip()

    if provider == "none":
        return None, None

    try:
        if provider == "gemini":
            if not api_key:
                return None, "未填寫 Gemini API Key"
            m = model or "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={api_key}"
            resp = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=30,
            )
            if not resp.ok:
                return None, f"Gemini API 錯誤 ({resp.status_code}): {resp.text[:200]}"
            data = resp.json()
            return data["candidates"][0]["content"]["parts"][0]["text"], None

        if provider == "openai":
            if not api_key:
                return None, "未填寫 OpenAI API Key"
            url = (base_url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model or "gpt-4o-mini",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.8,
                },
                timeout=30,
            )
            if not resp.ok:
                return None, f"OpenAI API 錯誤 ({resp.status_code}): {resp.text[:200]}"
            return resp.json()["choices"][0]["message"]["content"], None

        if provider == "ollama":
            url = (base_url or "http://localhost:11434").rstrip("/") + "/api/generate"
            resp = requests.post(
                url,
                json={"model": model or "qwen2.5:7b", "prompt": prompt, "stream": False},
                timeout=45,
            )
            if not resp.ok:
                return None, f"Ollama 錯誤 ({resp.status_code}): {resp.text[:200]}"
            return resp.json().get("response"), None
    except Exception as exc:
        return None, f"連線失敗：{exc}"
    return None, f"未知的服務商：{provider}"


def test_llm_connection(settings: dict[str, Any]) -> dict[str, Any]:
    """Test LLM connectivity with a tiny prompt."""
    provider = (settings.get("llm_provider") or "none").lower()
    if provider == "none":
        return {"ok": False, "message": "目前設定為「不使用 LLM」，請先選擇服務商（如 Google Gemini）。"}
    text, err = _call_llm(settings, "Reply with OK only.")
    if err:
        return {"ok": False, "message": err}
    return {"ok": True, "message": f"連線成功！AI 回應：{(text or '').strip()[:40]}"}


def generate_local_mnemonic(word: str, reading: str, pos_code: str, meaning: str) -> tuple[str, str]:
    """Generate a deterministic local mnemonic when no LLM is configured."""
    parts: list[str] = []
    mtype = "詞形與規律"

    if pos_code in ONBIN_MNEMONIC_HINTS:
        parts.append(ONBIN_MNEMONIC_HINTS[pos_code])
        mtype = "音便口訣"

    gram = conjugate_word(word, reading, pos_code)
    if gram.get("conjugatable"):
        parts.append(f"【活用類型】{gram['grammar_type']}（語幹：{gram['stem']}）")

    # Phonetic / kana structure hints
    hints: list[str] = []
    if "っ" in reading:
        hints.append("含促音「っ」（停頓一拍再發音，像憋氣一下）")
    if "ん" in reading:
        hints.append("含撥音「ん」（鼻音收尾，常對應中文 -n / -ng 尾音）")
    if any(pair in reading for pair in ("おう", "こう", "そう", "とう", "のう", "ほう", "もう", "よう", "ろう", "えい", "けい", "せい", "てい")):
        hints.append("含長音（拉長兩拍，中文多為 -ng 韻母或複韻母）")
    if hints:
        parts.append("【發音記憶點】" + "；".join(hints))

    if not parts:
        parts.append(f"【聯想提示】把「{word}（{reading}）」與畫面「{meaning}」綁在一起大聲唸三遍！")

    return "\n".join(parts), mtype


def generate_mnemonic_for_vocab(
    conn: sqlite3.Connection,
    vocab_row: sqlite3.Row,
    settings: dict[str, Any],
    force: bool = False,
) -> dict[str, str]:
    """Return existing or newly generated mnemonic for a vocab item, caching in SQLite."""
    if not force and vocab_row["mnemonic"]:
        return {
            "mnemonic": vocab_row["mnemonic"],
            "mnemonic_type": vocab_row["mnemonic_type"] or "邪修記憶法",
        }

    prompt = (
        f"請用繁體中文為日文單字「{vocab_row['word']}」（讀音：{vocab_row['reading']}，"
        f"詞性：{vocab_row['pos']}，意思：{vocab_row['meaning_zh']}）設計一個簡短好笑又好記的「邪修記憶法」。\n"
        "可以結合：1. 中文/台語/英文諧音梗 2. 漢字字根拆解 3. 漢日音讀規律。\n"
        "請控制在 100 字以內，直接輸出記憶法內容即可。"
    )
    llm_text, llm_err = _call_llm(settings, prompt)
    if llm_text:
        mnemonic = llm_text.strip()
        mtype = "AI 邪修記憶法"
    else:
        mnemonic, mtype = generate_local_mnemonic(
            vocab_row["word"], vocab_row["reading"], vocab_row["pos_code"], vocab_row["meaning_zh"]
        )

    conn.execute(
        "UPDATE vocab SET mnemonic = ?, mnemonic_type = ? WHERE id = ?",
        (mnemonic, mtype, vocab_row["id"]),
    )
    return {"mnemonic": mnemonic, "mnemonic_type": mtype, "llm_error": llm_err}


def annotate_story_tokens(conn: sqlite3.Connection, text_ja: str) -> list[dict[str, Any]]:
    """Match N5-N1 vocab words inside Japanese story text for click-to-lookup."""
    rows = conn.execute(
        "SELECT id, word, reading, jlpt_level, meaning_zh, pos FROM vocab WHERE length(word) >= 1"
    ).fetchall()
    # Map surface form -> shortest/most common (highest jlpt_level number = N5 first)
    vocab_map: dict[str, sqlite3.Row] = {}
    for r in rows:
        w = r["word"]
        if w not in vocab_map or r["jlpt_level"] > vocab_map[w]["jlpt_level"]:
            vocab_map[w] = r

    # Longest-match scan
    tokens: list[dict[str, Any]] = []
    i = 0
    n = len(text_ja)
    max_len = 10
    buf = ""
    while i < n:
        matched: sqlite3.Row | None = None
        for length in range(min(max_len, n - i), 0, -1):
            sub = text_ja[i : i + length]
            if len(sub) == 1 and ord(sub) < 0x3000:
                continue
            if sub in vocab_map:
                # Avoid matching single-kana particles unless it's a kanji or >=2 chars
                if len(sub) == 1 and "\u3040" <= sub <= "\u30ff":
                    continue
                matched = vocab_map[sub]
                break
        if matched:
            if buf:
                tokens.append({"text": buf})
                buf = ""
            tokens.append(
                {
                    "text": matched["word"],
                    "vocab_id": matched["id"],
                    "reading": matched["reading"],
                    "jlpt_level": matched["jlpt_level"],
                    "meaning": matched["meaning_zh"],
                    "pos": matched["pos"],
                }
            )
            i += len(matched["word"])
        else:
            buf += text_ja[i]
            i += 1
    if buf:
        tokens.append({"text": buf})
    return tokens


def generate_story(
    conn: sqlite3.Connection,
    vocab_rows: list[sqlite3.Row],
    settings: dict[str, Any],
    max_level: int = 5,
) -> dict[str, Any]:
    """Generate a coherent short story linking multiple vocab words and save to SQLite."""
    if not vocab_rows:
        raise ValueError("No vocabulary words provided for story generation.")

    target_ids = [r["id"] for r in vocab_rows]
    word_list_desc = "\n".join(
        f"- {r['word']}（{r['reading']}）：{r['meaning_zh']}" for r in vocab_rows
    )

    prompt = (
        "請用以下這幾個日文單字，寫一篇有趣、有畫面感、容易記住的極短日文小故事（約 120～200 字日文）：\n"
        f"{word_list_desc}\n\n"
        f"要求：\n"
        f"1. 盡量使用 N{max_level} 程度左右的簡單文法與詞彙串聯。\n"
        "2. 必須包含上面所有目標單字。\n"
        "3. 請嚴格以 JSON 格式回傳，包含三個欄位：title（繁體中文標題）、content_ja（日文故事全文）、content_zh（繁體中文翻譯）。"
    )

    llm_raw, llm_err = _call_llm(settings, prompt)
    title = ""
    content_ja = ""
    content_zh = ""

    if llm_raw:
        try:
            cleaned = llm_raw.strip()
            if "```" in cleaned:
                cleaned = cleaned.split("```")[1]
                if cleaned.startswith("json"):
                    cleaned = cleaned[4:]
            parsed = json.loads(cleaned.strip())
            title = parsed.get("title", "").strip()
            content_ja = parsed.get("content_ja", "").strip()
            content_zh = parsed.get("content_zh", "").strip()
        except Exception as exc:
            llm_err = f"AI 回傳格式解析失敗：{exc}"

    if not content_ja:
        # Offline / fallback story builder using word meanings & example snippets
        title = "、".join(r["word"] for r in vocab_rows[:3]) + " の小故事"
        ja_lines: list[str] = ["今日（きょう）の出来事（できごと）："]
        zh_lines: list[str] = ["今天的小故事："]
        connectors_ja = ["まず、", "それから、", "ところが、", "そして、", "ついに、", "最後に、"]
        connectors_zh = ["首先，", "接著，", "然而，", "然後，", "終於，", "最後，"]

        for idx, r in enumerate(vocab_rows):
            c_ja = connectors_ja[idx % len(connectors_ja)]
            c_zh = connectors_zh[idx % len(connectors_zh)]
            exs = json.loads(r["examples_json"] or "[]")
            if exs:
                ja_lines.append(f"{c_ja}{exs[0]['ja']}")
                zh_lines.append(f"{c_zh}{exs[0].get('zh') or exs[0].get('en', '')}（目標詞：{r['word']}）")
            else:
                ja_lines.append(f"{c_ja}「{r['word']}（{r['reading']}）」を使いました。")
                zh_lines.append(f"{c_zh}用到了「{r['word']}（{r['meaning_zh']}）」。")

        content_ja = "\n".join(ja_lines)
        content_zh = "\n".join(zh_lines)

    tokens = annotate_story_tokens(conn, content_ja)
    cur = conn.execute(
        """
        INSERT INTO stories (title, jlpt_level, target_vocab_ids_json, content_ja, content_zh, tokens_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            title,
            max_level,
            json.dumps(target_ids),
            content_ja,
            content_zh,
            json.dumps(tokens, ensure_ascii=False),
        ),
    )
    story_id = cur.lastrowid
    return {
        "id": story_id,
        "title": title,
        "jlpt_level": max_level,
        "target_vocab_ids": target_ids,
        "content_ja": content_ja,
        "content_zh": content_zh,
        "tokens": tokens,
        "llm_error": llm_err,
    }
