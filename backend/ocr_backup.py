"""A second reader for photos and scans that Tesseract cannot make out: RapidOCR (PaddleOCR's models).

It is free, runs on this computer and sends nothing anywhere. It is slower than Tesseract and holds about half a
gigabyte while it works, so it runs in a process of its own, one at a time, and only for a picture Tesseract read
little or nothing from (the trademark upload also compares both readings of a photo). When it is not installed, or fails, every function gives back what Tesseract read.

No database and no web server, so it can later run inside the desktop software. It is also the script that process
runs: `python ocr_backup.py <folder>`.
"""
import sys

if __name__ == "__main__":
    del sys.path[0]                  # this folder holds names (platform, ...) that would hide the standard library

import difflib
import importlib.util
import io
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
from typing import Any, Dict, List, Sequence

logger = logging.getLogger(__name__)

if __name__ != "__main__":
    from backend import server_memory

MAX_SIDE = 2000                      # the letters are read at this size
FIND_AT = 960                        # the lines are found on a smaller copy: 315 MB at the peak instead of 560 MB
NEEDS_MB = 400                       # not started with less memory free
WAIT = 30                            # seconds another reading is given to finish
MAX_PICTURES = 20                    # in one file
WEAK = 12                            # fewer words than this is little or nothing
_ONE_AT_A_TIME = threading.Lock()


def available() -> bool:
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None


def words_in(text: str) -> int:
    return len(re.findall(r"[A-Za-z]{3,}", text or ""))


def weak(text: str) -> bool:
    return words_in(text) < WEAK


def as_text(lines: Sequence[Dict[str, Any]]) -> str:
    """The lines as they stand on the page: those level with each other are one line, left to right."""
    rows: List[list] = []
    for line in sorted(lines, key=lambda x: x["box"][1] + x["box"][3]):
        left, top, _, bottom = line["box"]
        middle = (top + bottom) / 2
        if rows and abs(rows[-1][0] - middle) < (bottom - top) * 0.5:
            rows[-1][1].append((left, line["text"]))
        else:
            rows.append([middle, [(left, line["text"])]])
    return "\n".join("  ".join(text for _, text in sorted(parts)) for _, parts in rows)


def _save(picture: Any, path: str) -> None:
    """A PIL picture, the bytes of one or the path of one, kept as a PNG."""
    from PIL import Image, ImageOps
    if isinstance(picture, (bytes, bytearray)):
        picture = io.BytesIO(picture)
    if not isinstance(picture, Image.Image):
        picture = ImageOps.exif_transpose(Image.open(picture))
    picture.convert("RGB").save(path, "PNG", compress_level=1)


def read(pictures: Sequence[Any]) -> List[List[Dict[str, Any]]]:
    """For each picture its lines: {text, box: [left, top, right, bottom], words: [[text, left, top, right, bottom]]},
    in the picture's own pixels. An empty list for one that could not be read."""
    nothing: List[List[Dict[str, Any]]] = [[] for _ in pictures]
    if not pictures or not available():
        return nothing
    some = list(pictures)[:MAX_PICTURES]
    try:
        with _ONE_AT_A_TIME, tempfile.TemporaryDirectory() as folder:
            server_memory.give_back()                       # what the first reading left behind
            if not server_memory.room_for(NEEDS_MB, WAIT):
                logger.warning("backup reader left out: only %s MB of memory free", server_memory.free_mb())
                return nothing
            for number, picture in enumerate(some):
                _save(picture, os.path.join(folder, f"{number}.png"))
            child = subprocess.Popen([sys.executable, os.path.abspath(__file__), folder],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                     env={**os.environ, "MALLOC_ARENA_MAX": "2"})
            # stopped a little earlier than the reading that asked for it, whose own result still stands
            with server_memory.watch(child.pid, server_memory.KEEP_FREE_MB + 20):
                try:
                    _, said = child.communicate(timeout=90 + 30 * len(some))
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
            if child.returncode != 0:
                logger.warning("backup reader stopped: %s", said.decode("utf-8", "replace")[-300:])
                return nothing
            with open(os.path.join(folder, "out.json"), encoding="utf-8") as fh:
                found = json.load(fh)
    except Exception as exc:                  # a second opinion must never break the first
        logger.warning("backup reader failed: %s", type(exc).__name__)
        return nothing
    return found + nothing[len(found):]


def improve(pictures: Sequence[Any], texts: Sequence[str]) -> List[str]:
    """`texts`: what Tesseract read from each picture. Where that is little or nothing and the second reader makes
    out more, its text is used."""
    out = list(texts)
    poor = [i for i, text in enumerate(out) if weak(text) and i < len(pictures)]
    for i, lines in zip(poor, read([pictures[i] for i in poor])):
        text = as_text(lines)
        if words_in(text) > words_in(out[i]):
            out[i] = text
    return out


def one(picture: Any, text: str) -> str:
    return improve([picture], [text])[0]


# ── the process that reads ────────────────────────────────────────────────────

def _straight(image, corners):
    """The line inside these four corners, laid level."""
    import cv2
    import numpy as np
    c = np.array(corners, dtype=np.float32)
    wide = int(max(np.linalg.norm(c[0] - c[1]), np.linalg.norm(c[2] - c[3])))
    high = int(max(np.linalg.norm(c[0] - c[3]), np.linalg.norm(c[1] - c[2])))
    turn = cv2.getPerspectiveTransform(c, np.float32([[0, 0], [wide, 0], [wide, high], [0, high]]))
    return cv2.warpPerspective(image, turn, (wide, high), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _gaps(line) -> List[tuple]:
    """Where each word of a level line begins and ends: cut wherever the blank is wide enough to be a space."""
    import cv2
    ink = cv2.threshold(cv2.GaussianBlur(cv2.cvtColor(line, cv2.COLOR_BGR2GRAY), (3, 3), 0), 0, 255,
                        cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    high = ink.shape[0]
    used = (ink[int(high * .15):int(high * .85)] > 0).any(axis=0)
    need = max(3, int(high * 0.22))
    spans, start, end, blank = [], None, 0, 0
    for x, inked in enumerate(used):
        if inked:
            start, end, blank = x if start is None else start, x, 0
        elif start is not None:
            blank += 1
            if blank >= need:
                spans.append((start, end))
                start, blank = None, 0
    if start is not None:
        spans.append((start, end))
    return [(a, b) for a, b in spans if b - a > 1]


def _spaced(text: str, pieces: Sequence[tuple]) -> List[tuple]:
    """(word, from, to) of a line. `text` is the line as read whole; `pieces` are (text, from, to) of the stretches
    between its blanks, each read by itself. The letters and digits stay those of `text`: the pieces only say where
    the spaces go, and never inside a number (a "1" stands in a wide blank of its own)."""
    blocks = difflib.SequenceMatcher(None, text, "".join(p[0] for p in pieces), autojunk=False).get_matching_blocks()
    words, begun, start, so_far = [], 0, pieces[0][1], 0
    for (piece, _, end), following in zip(pieces, pieces[1:]):
        so_far += len(piece)
        at = next((i + max(0, so_far - j) for i, j, size in blocks if so_far <= j + size), len(text))
        number = 0 < at < len(text) and text[at - 1].isdigit() and text[at].isdigit()
        if number or at <= begun:
            continue
        words.append((text[begun:at].strip(), start, end))
        begun, start = at, following[1]
    words.append((text[begun:].strip(), start, pieces[-1][2]))
    return [word for word in words if word[0]]


def _line(engine, image, corners, text: str, scale: float) -> Dict[str, Any]:
    """One line with its words. The model often runs the words of a line together, so each stretch between blanks is
    also read by itself, to find where the spaces are."""
    xs, ys = [p[0] / scale for p in corners], [p[1] / scale for p in corners]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    words: List[tuple] = []
    if len(text) > 3:
        level = _straight(image, corners)
        spans = _gaps(level)
        if len(spans) > 1:
            high, wide = level.shape[:2]
            pad = max(2, int(high * 0.12))
            for a, b in spans:
                got = engine(level[:, max(0, a - pad):min(wide, b + pad + 1)], use_det=False, use_cls=False, use_rec=True)[0]
                if got and got[0][0].strip():
                    words.append((got[0][0].strip(), a / wide, b / wide))
    squash = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    if words and difflib.SequenceMatcher(None, squash(" ".join(w for w, _, _ in words)), squash(text)).ratio() > 0.9:
        words = _spaced(text, words)
        text = " ".join(w for w, _, _ in words)
    else:                                       # share the line's width out by letters
        at, words, length = 0, [], max(1, len(text))
        for word in text.split():
            start = text.index(word, at)
            at = start + len(word)
            words.append((word, start / length, at / length))
    across = right - left
    return {"text": text, "box": [int(left), int(top), int(right), int(bottom)],
            "words": [[w, int(left + across * a), int(top), int(left + across * b), int(bottom)] for w, a, b in words]}


def _light(engine) -> None:
    """Less memory: the lines are found on a small copy of the picture and read one by one."""
    finder, reader, turner = (getattr(engine, name, None) for name in ("text_det", "text_rec", "text_cls"))
    if hasattr(reader, "rec_batch_num"):
        reader.rec_batch_num = 1
    if hasattr(turner, "cls_batch_num"):
        turner.cls_batch_num = 1
    if hasattr(finder, "get_preprocess"):
        from rapidocr_onnxruntime.ch_ppocr_det.utils import DetPreProcess
        finder.get_preprocess = lambda _: DetPreProcess(FIND_AT, "max", finder.mean, finder.std)


def _main(folder: str) -> None:
    import numpy as np
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR

    if hasattr(os, "nice"):
        os.nice(10)                             # the website comes first
    engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    _light(engine)
    names = sorted((n for n in os.listdir(folder) if n.endswith(".png")), key=lambda n: int(n[:-4]))
    out = []
    for name in names:
        picture = Image.open(os.path.join(folder, name)).convert("RGB")
        width = picture.width
        picture.thumbnail((MAX_SIDE, MAX_SIDE))
        scale = picture.width / width
        image = np.asarray(picture)[:, :, ::-1].copy()          # the engine expects blue, green, red
        out.append([_line(engine, image, corners, text, scale) for corners, text, _ in engine(image)[0] or []])
    with open(os.path.join(folder, "out.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh)


if __name__ == "__main__":
    try:                                        # short of memory: this goes, not the website (server_memory.py)
        with open("/proc/self/oom_score_adj", "w", encoding="utf-8") as own:
            own.write("950")
    except OSError:
        pass
    _main(sys.argv[1])
