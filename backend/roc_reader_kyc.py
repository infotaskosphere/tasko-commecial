"""Directors' KYC cards (PAN, Aadhaar) → the parent or spouse name and home address that Form MBP-1 asks for.

Only those two are taken. Card numbers are never kept: they are cut out of anything read. A card is small on
its scanned page, so each inked block of the page is enlarged and read on its own.
"""
from __future__ import annotations

import base64
import difflib
import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)
MAX_PAGES = 4
IMAGES = (".jpg", ".jpeg", ".png")
_NUMBERS = re.compile(r"(?:\b(?:VID|UID)\b\s*:?\s*)?(?:\d[ -]?){11,18}\d\b|\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_PIN = re.compile(r"(?<!\d)\d{6}(?!\d)")
_CARE_OF = re.compile(r"\b([SDWC])\s*/\s*O\b\s*[:.\-]?\s*([A-Za-z .]+?)\s*(?:,|$)", re.I)


def _blocks(image):
    """The separately inked parts of a page (each card, a stamp, a signature)."""
    import numpy as np
    from PIL import Image
    small = np.asarray(image.resize((max(1, image.width // 8), max(1, image.height // 8)), Image.BOX))
    dark = small < 215

    def runs(flags, gap, least):
        out: List[List[int]] = []
        for i in np.flatnonzero(flags):
            if out and i - out[-1][1] <= gap:
                out[-1][1] = int(i)
            else:
                out.append([int(i), int(i)])
        return [(a, b + 1) for a, b in out if b - a + 1 >= least]

    boxes = [(max(0, left * 8 - 16), max(0, top * 8 - 16), min(image.width, right * 8 + 16), min(image.height, bottom * 8 + 16))
             for top, bottom in runs(dark.sum(1) > small.shape[1] * 0.02, 14, 12)
             for left, right in runs(dark[top:bottom].sum(0) > 1, 14, 30)]
    return boxes or [(0, 0, image.width, image.height)]     # thin, widely spaced print: read the page as it is


def _png(image) -> str:
    image = image.copy()
    image.thumbnail((900, 500))
    out = io.BytesIO()
    image.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


def _ocr(image) -> List[Dict[str, Any]]:
    import pytesseract
    from PIL import Image, ImageFilter, ImageOps
    lines: List[Dict[str, Any]] = []
    for number, box in enumerate(_blocks(image)):
        if number >= 8:
            break
        part = image.crop(box)
        zoom = max(1.0, min(3.0, 2200 / part.width))
        part = part.resize((int(part.width * zoom), int(part.height * zoom)), Image.LANCZOS)
        part = ImageOps.autocontrast(part, cutoff=1).filter(ImageFilter.SHARPEN)
        data = pytesseract.image_to_data(part, config="--psm 6", output_type=pytesseract.Output.DICT, timeout=60)
        found: Dict[tuple, list] = {}
        for i, raw in enumerate(data["text"]):
            if (raw or "").strip():
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                found.setdefault(key, []).append((raw.strip(), float(data["conf"][i]), data["left"][i], data["top"][i],
                                                  data["left"][i] + data["width"][i], data["top"][i] + data["height"][i]))
        for words in found.values():
            sure = [w for w in words if w[1] >= 40] or words
            # keep faint words beside the clear ones, not the specks read out of a photo or QR code further off
            left, right = min(w[2] for w in sure), max(w[4] for w in sure)
            for w in sorted(words, key=lambda x: -x[4]):
                left = min(left, w[2]) if 0 <= left - w[4] <= 80 else left
            for w in sorted(words, key=lambda x: x[2]):
                right = max(right, w[4]) if 0 <= w[2] - right <= 80 else right
            lines.append({"text": " ".join(w[0] for w in words if w[2] >= left and w[4] <= right), "part": part,
                          "box": (min(w[2] for w in sure), min(w[3] for w in sure), max(w[4] for w in sure), max(w[5] for w in sure))})
    return lines


def card_sources(name: str, raw: bytes) -> List[List[Dict[str, Any]]]:
    """The lines of one file, read in up to two ways: the text a scanner app left in the PDF, and our own reading."""
    from PIL import Image, ImageOps
    if name.lower().endswith(IMAGES):
        picture = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("L")
        picture.thumbnail((3500, 3500))
        return [_ocr(picture)]
    import pdfplumber
    from pdf2image import convert_from_bytes
    layer: List[Dict[str, Any]] = []
    ours: List[Dict[str, Any]] = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        count = min(len(pdf.pages), MAX_PAGES)
        for page in pdf.pages[:count]:
            layer += [{"text": x.strip()} for x in (page.extract_text() or "").splitlines() if x.strip()]
    for number in range(1, count + 1):
        picture = convert_from_bytes(raw, dpi=300, first_page=number, last_page=number, grayscale=True, thread_count=1)[0]
        ours += _ocr(picture)
    return [x for x in (layer, ours) if x]


def _like(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.8


def _words(text: str) -> List[str]:
    return re.findall(r"[A-Za-z]{2,}", text)


def relative_from_name_line(text: str, director: List[str]) -> str:
    """On a PAN card the father's name has the director's middle name and surname, not the director's first name."""
    words = _words(text)
    if len(director) < 2 or len(words) < 2:
        return ""
    first, last = director[0], director[-1]
    end = next((i for i in range(len(words) - 1, -1, -1) if _like(words[i], last)), None)
    if end is None or any(_like(w, first) for w in words):
        return ""
    if len(director) > 2:
        start = next((i for i, w in enumerate(words[:end]) if _like(w, director[1])), None)
        if start is None:
            return ""
        words = [director[1]] + words[start + 1:end] + [last]
    else:
        words = words[max(0, end - 2):end] + [last]
    return " ".join(w.title() for w in words)


def address_in(lines: List[Dict[str, Any]]) -> Tuple[str, str, List[Dict[str, Any]]]:
    """(address, parent or spouse named in it, the lines used) from the lines after "Address"."""
    for start, line in enumerate(lines):
        m = re.search(r"\bad+r?es+s?\b\s*[:;]?", line["text"], re.I)
        if not m:
            continue
        parts, used = [line["text"][m.end():]], [line]
        for later in lines[start + 1:start + 8]:
            if _PIN.search(" ".join(parts)):
                break
            parts.append(later["text"])
            used.append(later)
        text = ", ".join(p.strip(" ,.;:|") for p in parts if p.strip(" ,.;:|"))
        text = _NUMBERS.sub("", text)
        pin = _PIN.search(text)
        if not pin:
            continue
        text, relative = text[:pin.end()], ""
        care = _CARE_OF.search(text)
        if care:
            relative = care[2].strip().title() if care[1].upper() != "C" else ""
            text = text[:care.start()] + text[care.end():]
        return re.sub(r"\s*,[\s,]*", ", ", re.sub(r"\s+", " ", text)).strip(" ,"), relative, used
    return "", "", []


def _crop(used: List[Dict[str, Any]]) -> str:
    boxed = [x for x in used if "box" in x]
    if not boxed:
        return ""
    part = boxed[0]["part"]
    same = [x["box"] for x in boxed if x["part"] is part]
    return _png(part.crop((max(0, min(b[0] for b in same) - 20), max(0, min(b[1] for b in same) - 15),
                           min(part.width, max(b[2] for b in same) + 20), min(part.height, max(b[3] for b in same) + 15))))


def match(director_names: List[str], sources: List[List[Dict[str, Any]]]) -> Optional[str]:
    """Whose card this is: at least two words of the name are on it."""
    seen = {w.lower() for lines in sources for line in lines for w in _words(line["text"])}
    best, score = None, 0
    for name in director_names:
        tokens = [t for t in _words(name)]
        hits = sum(any(_like(t, w) for w in seen) for t in tokens)
        if hits >= min(2, len(tokens)) and hits > score:
            best, score = name, hits
    return best


def read_cards(files: List[Tuple[str, bytes]], director_names: List[str]) -> Dict[str, Any]:
    people: Dict[str, Dict[str, Any]] = {}
    unmatched: List[str] = []
    for name, raw in files:
        try:
            sources = card_sources(name, raw)
        except Exception:                       # one bad card must not lose the whole reading
            logger.exception("roc reader: a KYC file could not be read")
            unmatched.append(name)
            continue
        director = match(director_names, sources)
        if director is None:
            unmatched.append(name)
            continue
        person = people.setdefault(director, {"director": director, "relative": "", "address": "",
                                              "relative_crop": "", "address_crop": ""})
        for lines in sources:
            address, relative, used = address_in(lines)
            if address:
                person["address"] = person["address"] or address
                person["address_crop"] = person["address_crop"] or _crop(used)
            if relative:
                person["relative"] = person["relative"] or relative
        for lines in reversed(sources):          # our own enlarged reading of a name is the better one
            for line in lines:
                if not person["relative"]:
                    person["relative"] = relative_from_name_line(line["text"], _words(director))
        if person["relative"] and not person["relative_crop"]:
            person["relative_crop"] = _name_crop(person["relative"], sources)
    return {"people": list(people.values()), "unmatched": unmatched}


def _name_crop(relative: str, sources: List[List[Dict[str, Any]]]) -> str:
    """The picture of the line the name stands on, for the person to compare with."""
    wanted = _words(relative)
    scored = [(sum(any(_like(w, x) for x in _words(line["text"])) for w in wanted), line)
              for lines in sources for line in lines if "box" in line]
    hits, line = max(scored, key=lambda x: x[0], default=(0, None))
    return _crop([line]) if hits >= 2 else ""
