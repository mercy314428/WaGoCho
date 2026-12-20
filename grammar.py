"""Japanese School Grammar (学校文法) 6-form conjugation and Onbin (音便) engine."""

from __future__ import annotations

from typing import Any

# 五段動詞活用表: suffix -> (未然ア, 未然オ, 連用, 音便語尾, 音便て形接尾, 終止/連體, 假定, 命令, 音便類型)
GODAN_TABLE: dict[str, tuple[str, str, str, str, str, str, str, str, str]] = {
    "う": ("わ", "お", "い", "っ", "て/た", "う", "え", "え", "促音便"),
    "く": ("か", "こ", "き", "い", "て/た", "く", "け", "け", "イ音便"),
    "ぐ": ("が", "ご", "ぎ", "い", "で/だ", "ぐ", "げ", "げ", "イ音便（濁音）"),
    "す": ("さ", "そ", "し", "し", "て/た", "す", "せ", "せ", "無音便"),
    "つ": ("た", "と", "ち", "っ", "て/た", "つ", "て", "て", "促音便"),
    "ぬ": ("な", "の", "に", "ん", "で/だ", "ぬ", "ね", "ね", "撥音便"),
    "ぶ": ("ば", "ぼ", "び", "ん", "で/だ", "ぶ", "べ", "べ", "撥音便"),
    "む": ("ま", "も", "み", "ん", "で/だ", "む", "め", "め", "撥音便"),
    "る": ("ら", "ろ", "り", "っ", "て/た", "る", "れ", "れ", "促音便"),
}

POS_CODE_FROM_SUFFIX: dict[str, str] = {
    "う": "v5u",
    "く": "v5k",
    "ぐ": "v5g",
    "す": "v5s",
    "つ": "v5t",
    "ぬ": "v5n",
    "ぶ": "v5b",
    "む": "v5m",
    "る": "v5r",
}

I_ROW_KANA = set("いきぎしじちぢにひびぴみりゐ")
E_ROW_KANA = set("えけげせぜてでねへべぺめれゑ")


def _ichidan_subtype(reading: str) -> str:
    """Distinguish 上一段 vs 下一段 by the vowel of the mora before る."""
    if len(reading) < 2 or not reading.endswith("る"):
        return "一段活用"
    prev = reading[-2]
    if prev in I_ROW_KANA:
        return "上一段活用"
    if prev in E_ROW_KANA:
        return "下一段活用"
    return "一段活用"


def _split_stem(text: str, tail_len: int = 1) -> tuple[str, str]:
    if len(text) <= tail_len:
        return "", text
    return text[:-tail_len], text[-tail_len:]


def conjugate_word(word: str, reading: str, pos_code: str, pos: str = "") -> dict[str, Any]:
    """Return School Grammar 6 conjugations + Onbin metadata for a vocabulary word."""
    w = (word or "").strip()
    r = (reading or w).strip()
    code = (pos_code or "").strip().lower()

    # Handle suru-verbs written as Noun + する or just する
    if code in ("vs", "vs-i", "vs-s") or (code == "vs" and not w.endswith("する")):
        return _conjugate_suru(w, r)

    # カ行変格活用 (来る / くる and compounds like 持ってくる)
    if code == "vk" or (w.endswith("来る") and r.endswith("くる") and "カ変" in pos):
        return _conjugate_kuru(w, r)

    # 五段活用
    if code.startswith("v5") and len(w) >= 1 and w[-1] in GODAN_TABLE:
        return _conjugate_godan(w, r, code)

    # 一段活用 (上一段 / 下一段)
    if code.startswith("v1") and w.endswith("る") and r.endswith("る"):
        return _conjugate_ichidan(w, r)

    # 形容詞 (い形容詞)
    if code in ("adj-i", "adj-ix"):
        return _conjugate_adj_i(w, r, code)

    # 形容動詞 (な形容詞)
    if code == "adj-na":
        return _conjugate_adj_na(w, r)

    # Non-conjugatable (名詞, 副詞, 助詞, 接續詞, etc.)
    return {
        "conjugatable": False,
        "grammar_type": pos or "體言／無活用詞",
        "stem": w,
        "stem_reading": r,
        "onbin_type": None,
        "onbin_note": None,
        "forms": [],
    }


def _conjugate_godan(w: str, r: str, code: str) -> dict[str, Any]:
    ending = w[-1]
    stem_w, _ = _split_stem(w, 1)
    stem_r, _ = _split_stem(r, 1)
    mizen_a, mizen_o, renyou, onbin_tail, onbin_te, shuushi, katei, meirei, onbin_type = GODAN_TABLE[ending]

    is_iku = code == "v5k-s" or (w in ("行く", "いく") and r in ("いく", "ゆく"))
    is_aru = code == "v5r-i" or (w in ("ある", "有る", "在る") and r == "ある")

    if is_iku:
        onbin_tail = "っ"
        onbin_te = "て/た"
        onbin_type = "促音便（例外）"
        onbin_note = "「行く」雖為カ行五段，但連用形接「て・た」時發生例外促音便（行って／行った），而非イ音便。"
    else:
        onbin_note = f"語尾「{ending}」在連用形接「て・た・たり・たら」時發生{onbin_type}（{ending} → {onbin_tail}＋{onbin_te}）。"

    mizen_form = f"{stem_w}{mizen_a}（＋ない）／ {stem_w}{mizen_o}（＋う）"
    mizen_read = f"{stem_r}{mizen_a} ／ {stem_r}{mizen_o}"
    if is_aru:
        mizen_form = f"（ない）／ {stem_w}{mizen_o}（＋う）"
        mizen_read = f"ない ／ {stem_r}{mizen_o}"

    renyou_form = f"{stem_w}{renyou}（＋ます） ／ {stem_w}{onbin_tail}（＋{onbin_te}）"
    renyou_read = f"{stem_r}{renyou} ／ {stem_r}{onbin_tail}"

    row = {"う": "ワア行", "く": "カ行", "ぐ": "ガ行", "す": "サ行", "つ": "タ行", "ぬ": "ナ行", "ぶ": "バ行", "む": "マ行", "る": "ラ行"}[ending]

    return {
        "conjugatable": True,
        "grammar_type": f"{row}五段活用",
        "stem": stem_w or "（無獨立語幹）",
        "stem_reading": stem_r,
        "onbin_type": onbin_type,
        "onbin_note": onbin_note,
        "forms": [
            {
                "name": "未然形",
                "form": mizen_form,
                "reading": mizen_read,
                "connections": "＋ない（否定）、う（意志/推量）、れる（被動）、せる（使役）",
            },
            {
                "name": "連用形",
                "form": renyou_form,
                "reading": renyou_read,
                "connections": f"＋ます・たい（原連用） ／ ＋{onbin_te}（{onbin_type}）",
                "is_onbin": True,
            },
            {
                "name": "終止形",
                "form": f"{stem_w}{shuushi}",
                "reading": f"{stem_r}{shuushi}",
                "connections": "句尾結尾（原形／辭書形）",
            },
            {
                "name": "連體形",
                "form": f"{stem_w}{shuushi}",
                "reading": f"{stem_r}{shuushi}",
                "connections": "＋名詞（體言）、の、こと",
            },
            {
                "name": "假定形",
                "form": f"{stem_w}{katei}",
                "reading": f"{stem_r}{katei}",
                "connections": "＋ば（假定條件）",
            },
            {
                "name": "命令形",
                "form": f"{stem_w}{meirei}",
                "reading": f"{stem_r}{meirei}",
                "connections": "單獨命令（句尾）",
            },
        ],
    }


def _conjugate_ichidan(w: str, r: str) -> dict[str, Any]:
    stem_w, _ = _split_stem(w, 1)
    stem_r, _ = _split_stem(r, 1)
    subtype = _ichidan_subtype(r)
    return {
        "conjugatable": True,
        "grammar_type": subtype,
        "stem": stem_w or "（語幹與語尾融合）",
        "stem_reading": stem_r,
        "onbin_type": "無音便",
        "onbin_note": f"{subtype}動詞語幹不變，直接去「る」接「て・た」，不發生音便。",
        "forms": [
            {"name": "未然形", "form": stem_w or stem_r, "reading": stem_r, "connections": "＋ない、よう、られる、させる"},
            {"name": "連用形", "form": stem_w or stem_r, "reading": stem_r, "connections": "＋ます、て・た、たい", "is_onbin": False},
            {"name": "終止形", "form": w, "reading": r, "connections": "句尾結尾（原形）"},
            {"name": "連體形", "form": w, "reading": r, "connections": "＋名詞（體言）"},
            {"name": "假定形", "form": f"{stem_w}れ", "reading": f"{stem_r}れ", "connections": "＋ば（假定條件）"},
            {"name": "命令形", "form": f"{stem_w}ろ ／ {stem_w}よ", "reading": f"{stem_r}ろ ／ {stem_r}よ", "connections": "口語「ろ」、書面「よ」"},
        ],
    }


def _conjugate_kuru(w: str, r: str) -> dict[str, Any]:
    prefix_w = w[:-2] if w.endswith("来る") else (w[:-2] if w.endswith("くる") else "")
    prefix_r = r[:-2] if r.endswith("くる") else ""
    kanji = "来" if w.endswith("来る") else "く"
    return {
        "conjugatable": True,
        "grammar_type": "カ行變格活用（カ變）",
        "stem": prefix_w or "（無獨立語幹）",
        "stem_reading": prefix_r,
        "onbin_type": "無音便（不規則變化）",
        "onbin_note": "カ變動詞「来る」依接續改變漢字讀音（こ／き／く），接「て・た」為「来て（きて）／来た（きた）」。",
        "forms": [
            {"name": "未然形", "form": f"{prefix_w}{kanji}", "reading": f"{prefix_r}こ", "connections": "＋ない、よう、られる、させる"},
            {"name": "連用形", "form": f"{prefix_w}{kanji}", "reading": f"{prefix_r}き", "connections": "＋ます、て・た、たい"},
            {"name": "終止形", "form": f"{prefix_w}{kanji}る", "reading": f"{prefix_r}くる", "connections": "句尾結尾（原形）"},
            {"name": "連體形", "form": f"{prefix_w}{kanji}る", "reading": f"{prefix_r}くる", "connections": "＋名詞（體言）"},
            {"name": "假定形", "form": f"{prefix_w}{kanji}れ", "reading": f"{prefix_r}くれ", "connections": "＋ば"},
            {"name": "命令形", "form": f"{prefix_w}{kanji}い", "reading": f"{prefix_r}こい", "connections": "單獨命令"},
        ],
    }


def _conjugate_suru(w: str, r: str) -> dict[str, Any]:
    if w.endswith("する") and r.endswith("する"):
        prefix_w = w[:-2]
        prefix_r = r[:-2]
    else:
        prefix_w = w
        prefix_r = r
    return {
        "conjugatable": True,
        "grammar_type": "サ行變格活用（サ變）",
        "stem": prefix_w or "（無獨立語幹）",
        "stem_reading": prefix_r,
        "onbin_type": "無音便（不規則變化）",
        "onbin_note": "サ變動詞未然形隨後續助動詞不同而變為「し（＋ない）」「せ（＋ず）」「さ（＋れる/せる）」。",
        "forms": [
            {"name": "未然形", "form": f"{prefix_w}し ／ {prefix_w}せ ／ {prefix_w}さ", "reading": f"{prefix_r}し ／ {prefix_r}せ ／ {prefix_r}さ", "connections": "し＋ない・よう ／ せ＋ず ／ さ＋れる・せる"},
            {"name": "連用形", "form": f"{prefix_w}し", "reading": f"{prefix_r}し", "connections": "＋ます、て・た、たい"},
            {"name": "終止形", "form": f"{prefix_w}する", "reading": f"{prefix_r}する", "connections": "句尾結尾（原形）"},
            {"name": "連體形", "form": f"{prefix_w}する", "reading": f"{prefix_r}する", "connections": "＋名詞（體言）"},
            {"name": "假定形", "form": f"{prefix_w}すれ", "reading": f"{prefix_r}すれ", "connections": "＋ば"},
            {"name": "命令形", "form": f"{prefix_w}しろ ／ {prefix_w}せよ", "reading": f"{prefix_r}しろ ／ {prefix_r}せよ", "connections": "口語「しろ」、書面「せよ」"},
        ],
    }


def _conjugate_adj_i(w: str, r: str, code: str) -> dict[str, Any]:
    is_ii = code == "adj-ix" or w in ("いい", "良い") and r == "いい"
    if is_ii:
        stem_w, stem_r = "よ", "よ"
        base_w, base_r = "いい（よい）", "いい（よい）"
        note = "「いい」由「よい」演變而來，除終止形／連體形可用「いい」外，其餘活用皆須從「よ」變化（よく・よかった・よければ）。"
    else:
        stem_w, _ = _split_stem(w, 1)
        stem_r, _ = _split_stem(r, 1)
        base_w, base_r = w, r
        note = "形容詞連用形「〜く」在敬語中偶有ウ音便（例：早く→早う、ありがとう）。"

    return {
        "conjugatable": True,
        "grammar_type": "形容詞活用（ク活用／い形容詞）",
        "stem": stem_w,
        "stem_reading": stem_r,
        "onbin_type": "一般無音便（敬語偶有ウ音便）",
        "onbin_note": note,
        "forms": [
            {"name": "未然形", "form": f"{stem_w}かろ", "reading": f"{stem_r}かろ", "connections": "＋う（推量）"},
            {"name": "連用形", "form": f"{stem_w}く ／ {stem_w}かっ", "reading": f"{stem_r}く ／ {stem_r}かっ", "connections": "く＋ない・て・なる ／ かっ＋た"},
            {"name": "終止形", "form": base_w, "reading": base_r, "connections": "句尾結尾"},
            {"name": "連體形", "form": base_w, "reading": base_r, "connections": "＋名詞（體言）"},
            {"name": "假定形", "form": f"{stem_w}けれ", "reading": f"{stem_r}けれ", "connections": "＋ば"},
            {"name": "命令形", "form": "（無／〜かれ）", "reading": "（ー）", "connections": "現代口語一般不用命令形"},
        ],
    }


def _conjugate_adj_na(w: str, r: str) -> dict[str, Any]:
    stem_w = w[:-1] if w.endswith("な") else w
    stem_r = r[:-1] if r.endswith("な") else r
    return {
        "conjugatable": True,
        "grammar_type": "形容動詞活用（ダ活用／な形容詞）",
        "stem": stem_w,
        "stem_reading": stem_r,
        "onbin_type": "無音便",
        "onbin_note": "形容動詞無音便；語幹本身常可當作獨立名詞概念理解。",
        "forms": [
            {"name": "未然形", "form": f"{stem_w}だろ", "reading": f"{stem_r}だろ", "connections": "＋う（推量）"},
            {"name": "連用形", "form": f"{stem_w}だっ ／ {stem_w}で ／ {stem_w}に", "reading": f"{stem_r}だっ ／ {stem_r}で ／ {stem_r}に", "connections": "だっ＋た ／ で＋ない・て ／ に＋なる・する"},
            {"name": "終止形", "form": f"{stem_w}だ", "reading": f"{stem_r}だ", "connections": "句尾結尾"},
            {"name": "連體形", "form": f"{stem_w}な", "reading": f"{stem_r}な", "connections": "＋名詞（體言）"},
            {"name": "假定形", "form": f"{stem_w}なら", "reading": f"{stem_r}なら", "connections": "＋（ば）"},
            {"name": "命令形", "form": "（無）", "reading": "（ー）", "connections": "現代語無命令形"},
        ],
    }
