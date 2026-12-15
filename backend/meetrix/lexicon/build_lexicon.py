"""Rebuild data/*.json from OCR text of the two Hindi PDFs.

    python -m backend.meetrix.lexicon.build_lexicon <glossary_ocr_dir> <hindi_dictionary_ocr_dir>

The PDFs keep Hindi in old font encodings, so the text comes from OCR (tesseract, hin+eng). Everything that goes into the
data files has to pass a spelling-structure check, so garbled OCR lines are dropped instead of being trusted.
"""
from __future__ import annotations

import glob
import json
import re
import sys
from pathlib import Path

from . import _DEV_WORD, valid_devanagari

DEV = re.compile(r"[ऀ-ॿ]")
HEAD = re.compile(r"IGRUA|ENGLISH-HINDI|GLOSSARY|Page|पृष्ठ|शब्दावली|इग्रुआ|अंग्रेजी")


def glossary(ocr_dir: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    prev = None
    for f in sorted(glob.glob(f"{ocr_dir}/*.txt")):
        for line in open(f, encoding="utf8"):
            line = line.strip()
            if not line or HEAD.search(line):
                continue
            m = DEV.search(line)
            if m and m.start() > 1:
                en = line[: m.start()].strip(" ,-/|")
                hi = re.sub(r"[A-Za-z0-9#@_|\\]+\s*$", "", line[m.start():].strip()).strip(" ,")
                if re.fullmatch(r"[A-Za-z][A-Za-z .,'’()/&-]*", en) and hi:
                    entries[en] = hi
                    prev = en
            elif m and m.start() == 0 and prev:
                entries[prev] += " " + line
    clean: dict[str, str] = {}
    for en, hi in entries.items():
        parts = [p.strip() for p in re.split(r"[,;/]", hi) if p.strip()]
        ok = [p for p in parts if all(valid_devanagari(w) for w in re.findall(r"[ऀ-ॿ]+", p))
              and not re.search(r"[A-Za-z0-9]", p)]
        if ok:
            clean[en] = ", ".join(ok)
    return clean


def hindi_words(ocr_dir: str) -> list[str]:
    words: set[str] = set()
    head = re.compile(r"^\s*([ऀ-ॿ][ऀ-ॿ\- ]{0,40}?)\s*[\[/][A-Za-z.À-ɏ ,'-]{1,40}[\]/]")
    for f in sorted(glob.glob(f"{ocr_dir}/*.txt")):
        for line in open(f, encoding="utf8"):
            m = head.match(line)
            if not m:
                continue
            for w in re.findall(r"[ऀ-ॿ]+", m.group(1)):
                if len(w) >= 2 and valid_devanagari(w):
                    words.add(w)
    return sorted(words)


if __name__ == "__main__":
    out = Path(__file__).parent / "data"
    out.mkdir(exist_ok=True)
    g = glossary(sys.argv[1])
    h = hindi_words(sys.argv[2])
    (out / "terms_en_hi.json").write_text(json.dumps(g, ensure_ascii=False, indent=0), encoding="utf-8")
    (out / "hi_words.json").write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    print(f"glossary terms: {len(g)}  hindi words: {len(h)}")
