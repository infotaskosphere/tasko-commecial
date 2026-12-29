"""The text of a PDF's pages, repaired where the usual extraction breaks words apart or runs them together.

Some scanners put their own invisible text behind each page's picture with letters placed so that pdfplumber reads
"Name oft heA pplicant". Poppler reads the same page correctly, so such a page takes Poppler's text. Every other page
is left exactly as it was. Both are free and run on this computer: no paper is sent anywhere. No database and no web
server, so it can later run inside the desktop software.
"""
from __future__ import annotations

import html
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Sequence

logger = logging.getLogger(__name__)

_WORD = re.compile(r"[a-z]{3,}")
ENOUGH_WORDS = 20              # fewer than this says nothing either way
AGREE = 0.75                   # of the words, how many both must find


def _words(text: str) -> List[str]:
    return _WORD.findall((text or "").lower())


def broken(text: str, other: str) -> bool:
    """Has `text` cut up the words that `other`, read from the same page, has whole?"""
    ours, theirs = _words(text), _words(other)
    # the second reading must have at least as much to say, or it is the poorer of the two
    if len(ours) < ENOUGH_WORDS or len(theirs) < 0.8 * len(ours):
        return False
    known = set(theirs)
    return sum(w in known for w in ours) / len(ours) < AGREE


def _poppler(raw: bytes, args: Sequence[str], password: Optional[str]) -> str:
    """What `pdftotext` says of the file; "" when it is not installed or the file cannot be opened."""
    if not shutil.which("pdftotext"):
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.pdf")
        with open(src, "wb") as fh:
            fh.write(raw)
        secret = ["-upw", password] if password else []
        try:
            done = subprocess.run(["pdftotext", *args, "-enc", "UTF-8", *secret, src, "-"],
                                  capture_output=True, timeout=60, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("pdf text: the second reading failed: %s", type(exc).__name__)    # the command holds the password
            return ""
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def repaired(raw: bytes, pages: List[str], numbers: Optional[Sequence[int]] = None,
             password: Optional[str] = None) -> List[str]:
    """`pages`: the text already extracted. `numbers`: their page numbers, when they are not 1, 2, 3, …"""
    numbers = list(numbers or range(1, len(pages) + 1))
    if not any(len(_words(t)) >= ENOUGH_WORDS for t in pages):
        return pages
    other = _poppler(raw, ["-layout", "-f", str(min(numbers)), "-l", str(max(numbers))], password).split("\f")
    out = []
    for ours, number in zip(pages, numbers):
        at = number - min(numbers)
        out.append(other[at] if at < len(other) and broken(ours, other[at]) else ours)
    return out


def read(raw: bytes, sheets: Iterable[Any], password: Optional[str] = None, **how: Any) -> List[str]:
    """The text of these pdfplumber pages, which start at page 1; `how` goes to their extract_text."""
    return repaired(raw, [sheet.extract_text(**how) or "" for sheet in sheets], password=password)


_BOX = re.compile(r'<word xMin="([\d.\-]+)" yMin="([\d.\-]+)" xMax="([\d.\-]+)" yMax="([\d.\-]+)">(.*?)</word>')


def word_boxes(raw: bytes, number: int) -> List[Dict[str, Any]]:
    """Poppler's words on one page with where they stand, in the same shape as pdfplumber's extract_words."""
    page = _poppler(raw, ["-bbox", "-f", str(number), "-l", str(number)], None)
    return [{"x0": float(x0), "top": float(top), "x1": float(x1), "bottom": float(bottom), "text": html.unescape(text)}
            for x0, top, x1, bottom, text in _BOX.findall(page)]
