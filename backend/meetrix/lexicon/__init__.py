"""Meetrix lexicon: the words this product hears (company law, tax, accounts) in English, Hindi and Gujarati.

What it does, in plain terms
- hint_terms(): a short, relevant word list given to the transcription engine so terms are spelled the right way.
- fix_spelling(): puts Hindi words that differ only in how they are encoded or how a nasal is written (अन्त / अंत) into the
  dictionary spelling. Dots (सजा / सज़ा) and chandrabindu (हंस / हँस) are never merged because they change the meaning.
  It only changes a word when exactly one dictionary word has the same shape, so it never "guesses" a new word.
- meeting_type_from_words(): recognises Hindi and Gujarati phrases such as "बोर्ड बैठक" or "ઓડિટ સમિતિ".
Data files sit in ./data and come from tools/build_lexicon.py (official English-Hindi glossary and the Hindi dictionary).
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .core_terms import CORE_TERMS, MEETING_TYPE_WORDS

_DATA = Path(__file__).parent / "data"
_DEV_WORD = re.compile(r"[ऀ-ॿ]+")
_INVISIBLE = str.maketrans({"\u200c": "", "\u200d": ""})   # joiners change how a word looks, not what it says
_NASAL_CLUSTER = {  # a nasal consonant + virama before its own class is the same sound as an anusvara
    "ङ": "कखगघ", "ञ": "चछजझ", "ण": "टठडढ",
    "न": "तथदध", "म": "पफबभ",
}
_NUKTA_CHARS = {"क़": "क", "ख़": "ख", "ग़": "ग", "ज़": "ज", "ड़": "ड",
                "ढ़": "ढ", "फ़": "फ", "य़": "य"}
# Words that must never be rewritten even when they look alike (different meanings): kept deliberately small.
_NEVER = {"हैं", "है", "में", "मैं"}


def shape(word: str) -> str:
    """Form of a Devanagari word that ignores only encoding/joiner differences and homorganic nasal spelling (अन्त = अंत)."""
    # Dots (nukta) and chandrabindu are NOT merged: सजा / सज़ा and हंस / हँस are different words.
    w = unicodedata.normalize("NFC", word).translate(_INVISIBLE)
    out: list[str] = []
    i = 0
    while i < len(w):
        c = w[i]
        if c in _NASAL_CLUSTER and i + 2 < len(w) and w[i + 1] == "्" and w[i + 2] in _NASAL_CLUSTER[c]:
            out.append("ं")
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def valid_devanagari(word: str) -> bool:
    """Structural check used when loading OCR-derived data: rejects words no one could have spelled."""
    if not word or not _DEV_WORD.fullmatch(word):
        return False
    if re.search(r"[\u093e-\u094c\u0901-\u0903\u094d]{3,}", word):
        return False
    if re.match(r"[\u093c\u093e-\u094d\u0901-\u0903]", word):
        return False
    if re.search(r"[\u093e-\u094c]{2,}", word):
        return False
    if re.search(r"\u094d[\u093e-\u094c\u0901-\u0903]", word) or word.endswith("\u094d"):
        return False
    return True


@lru_cache(maxsize=1)
def _load() -> dict:
    def read(name: str):
        p = _DATA / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    hi_words: list[str] = read("hi_words.json") or []
    glossary: dict[str, str] = read("terms_en_hi.json") or {}
    core_hi: list[str] = []
    for en, hi, _gu in CORE_TERMS:
        core_hi.extend(_DEV_WORD.findall(hi))
    by_shape: dict[str, set[str]] = {}
    for w in list(hi_words) + core_hi + [t for v in glossary.values() for t in _DEV_WORD.findall(v)]:
        if valid_devanagari(w):
            by_shape.setdefault(shape(w), set()).add(w)
    return {"by_shape": by_shape, "glossary": glossary, "hi_words": set(hi_words)}


def fix_spelling(text: str) -> str:
    """Normalise spelling variants of Hindi words to the dictionary form (only when the match is unambiguous)."""
    if not text or not _DEV_WORD.search(text):
        return text
    by_shape = _load()["by_shape"]

    def sub(m: re.Match) -> str:
        w = m.group(0)
        if w in _NEVER:
            return w
        forms = by_shape.get(shape(w))
        if not forms or w in forms:
            return w
        return next(iter(forms)) if len(forms) == 1 else w
    return _DEV_WORD.sub(sub, text)


_NON_DOMAIN = re.compile(r"\b(aircraft|aeronaut\w*|flight|pilot\w*|engine|runway|airport|aerodrome|airway\w*|landing|take.?off|"
                         r"wind|cloud\w*|fan|fuel|brake|gear|radar|jet|rotor|propell\w*|helicopter|glider|parachute|"
                         r"compass|gyro\w*|altitude\w*|aviation|air\s|hull|cockpit|taxiway|fog|haze|barometer|"
                         r"anemometer|hygrometer|temperature|vibration|lubrication|ejector|condenser|tachometer)\b", re.I)


@lru_cache(maxsize=8)
def _hints(language: str) -> tuple[str, ...]:
    out: list[str] = []
    for en, hi, gu in CORE_TERMS:
        out.append(en)
        if language in ("", "hi", "mixed", "hi-IN"):
            out.append(hi)
        if language in ("", "gu", "mixed", "gu-IN"):
            out.append(gu)
    gl = _load()["glossary"]
    for en, hi in gl.items():
        if _NON_DOMAIN.search(en) or len(en) > 40:
            continue
        out.append(en)
        if language in ("", "hi", "mixed", "hi-IN"):
            out.append(hi.split(",")[0].strip())
    seen: set[str] = set()
    return tuple(t for t in out if t and not (t in seen or seen.add(t)))


def hint_terms(language: str = "", limit: int = 400) -> list[str]:
    """Core terms first, then the official-glossary terms that suit meetings (aviation terms are left out)."""
    lang = (language or "").split("-")[0].lower()
    return list(_hints(lang))[:limit]


def meeting_type_from_words(text: str) -> Optional[str]:
    t = unicodedata.normalize("NFC", text or "")
    for label, phrases in MEETING_TYPE_WORDS.items():
        if any(p in t for p in phrases):
            return label
    return None


def translate_term(english: str) -> str:
    """Official Hindi for an English term, when the glossary has it (used for hints and review only)."""
    return _load()["glossary"].get((english or "").strip(), "")
