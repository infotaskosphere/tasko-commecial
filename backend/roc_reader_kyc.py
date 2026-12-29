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
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple
from backend import ocr_backup
from backend import pdf_text

logger = logging.getLogger(__name__)
MAX_PAGES = 4
IMAGES = (".jpg", ".jpeg", ".png")
_NUMBERS = re.compile(r"(?:\b(?:VID|UID)\b\s*:?\s*)?(?:\d[ -]?){11,18}\d\b|\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_PIN = re.compile(r"(?<!\d)\d{6}(?!\d)")
_CARE_OF = re.compile(r"\b([SDWC])\s*/\s*O\b\s*[:.\-]?\s*([A-Za-z .]+?)\s*(?:,|$)", re.I)
_ADDRESS = re.compile(r"address\s*[:;]|\bad+r?es+s?\b\s*[:;]?", re.I)
_AADHAAR = re.compile(r"(?<!\d)\d{4}[ \-]?\d{4}[ \-]?\d{4}(?![\d])")          # only to pair the two sides, never kept
_CARD_WORDS = re.compile(r"income\s*tax|government|india|address|father|identification|this\s*card|election|licen[cs]e", re.I)
_SHORT = {"nr", "rd", "st", "of", "at", "to", "po", "ta", "di", "na", "no", "and"}        # two letters an address does use
_PAN_BACK = re.compile(r"this\s*card\s*is\s*lost|pan\s*services?\s*unit", re.I)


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
            kept = [w for w in words if w[2] >= left and w[4] <= right]
            lines.append({"text": " ".join(w[0] for w in kept), "part": part,
                          "words": [(w[0], w[2], w[4], w[3]) for w in kept],          # text, left, right, top
                          "box": (min(w[2] for w in sure), min(w[3] for w in sure), max(w[4] for w in sure), max(w[5] for w in sure))})
    return lines


def _flat(picture):
    """A photographed card with its coloured background evened out to white, so the black print stands clear."""
    import numpy as np
    from PIL import Image, ImageFilter
    bright = np.asarray(picture.convert("RGB")).max(axis=2)             # pale colours are bright in one channel
    gray = Image.fromarray(bright)
    small = gray.resize((max(1, gray.width // 4), max(1, gray.height // 4)), Image.BILINEAR)
    paper = (small.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7)).filter(ImageFilter.GaussianBlur(3))
             .resize(gray.size, Image.BILINEAR))
    even = bright.astype(np.float32) * 255 / np.maximum(np.asarray(paper, np.float32), 1)
    return Image.fromarray(np.clip(even, 0, 255).astype(np.uint8))


def _whole(picture) -> List[Dict[str, Any]]:
    """The card read as one piece, and the strip under "Father's Name" read again on its own: a signature across
    the name spoils it when the whole card is read."""
    import pytesseract
    from PIL import Image
    width = 1600
    picture = picture.resize((width, max(1, picture.height * width // picture.width)), Image.LANCZOS)
    lines: List[Dict[str, Any]] = []
    for mode in (6, 11):
        data = pytesseract.image_to_data(picture, config=f"--psm {mode}", output_type=pytesseract.Output.DICT, timeout=60)
        found: Dict[tuple, list] = {}
        for i, raw in enumerate(data["text"]):
            if (raw or "").strip():
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                found.setdefault(key, []).append((raw.strip(), data["left"][i], data["left"][i] + data["width"][i],
                                                  data["top"][i], data["top"][i] + data["height"][i]))
        for words in found.values():
            lines.append({"text": " ".join(w[0] for w in words), "part": picture,
                          "words": [(w[0], w[1], w[2], w[3]) for w in words],
                          "box": (min(w[1] for w in words), min(w[3] for w in words), max(w[2] for w in words),
                                  max(w[4] for w in words))})
    return lines


def _father_strips(flat, plain) -> List[Dict[str, Any]]:
    """What stands under "Father's Name", read from the evened and the plain picture at two sizes: a signature often
    runs across the name, and one of the readings usually gets past it."""
    import pytesseract
    from PIL import Image
    width = 1600
    tall = max(1, flat.height * width // flat.width)
    pictures = [x.resize((width, tall), Image.LANCZOS) for x in (flat, plain)]
    data = pytesseract.image_to_data(pictures[0], config="--psm 11", output_type=pytesseract.Output.DICT, timeout=60)
    label = next((i for i, t in enumerate(data["text"]) if re.match(r"(?i)\W*father", t or "")), None)
    if label is None:
        return []
    left, top, high = data["left"][label], data["top"][label], max(24, data["height"][label])
    upper, lower = top + int(high * 0.8), min(tall, top + high * 3)
    if lower <= upper + 10:
        return []
    out: List[Dict[str, Any]] = []
    for picture, start in ((pictures[0], 0), (pictures[0], max(0, left - width // 6)), (pictures[1], max(0, left - width // 6))):
        strip = picture.crop((start, upper, int(width * 0.75), lower))
        for text in pytesseract.image_to_string(strip, config="--psm 6", timeout=60).splitlines()[:3]:
            if text.strip():
                out.append({"text": text.strip(), "father": True, "part": strip, "box": (0, 0, strip.width, strip.height)})
    return out


def _picture_sources(picture) -> List[List[Dict[str, Any]]]:
    """A photograph of a card, read plainly and with its background evened out; turned first if it lies sideways."""

    def read(image):
        flat = _flat(image)
        return flat, [_ocr(image.convert("L")), _whole(flat)]

    known = lambda sources: any(_CARD_WORDS.search(line["text"]) for lines in sources for line in lines)
    flat, sources = read(picture)
    if not known(sources):
        for angle in (90, 270, 180):
            turned = picture.rotate(angle, expand=True)
            turned_flat, again = read(turned)
            if known(again):
                picture, flat, sources = turned, turned_flat, again
                break
    sources[1] += _father_strips(flat, picture.convert("L"))
    if not known(sources):                       # nothing on it says which card it is: ask the backup reader
        spare = [{"text": line["text"]} for line in ocr_backup.read([picture])[0]]
        sources += [spare] if spare else []
    return sources


def card_sources(name: str, raw: bytes) -> List[List[Dict[str, Any]]]:
    """The lines of one file, read in up to two ways: the text a scanner app left in the PDF, and our own reading."""
    from PIL import Image, ImageOps
    if name.lower().endswith(IMAGES):
        picture = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        picture.thumbnail((3500, 3500))
        return _picture_sources(picture)
    import pdfplumber
    from pdf2image import convert_from_bytes
    layer: List[Dict[str, Any]] = []
    ours: List[Dict[str, Any]] = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        count = min(len(pdf.pages), MAX_PAGES)
        for text in pdf_text.read(raw, pdf.pages[:count]):
            layer += [{"text": x.strip()} for x in text.splitlines() if x.strip()]
    for number in range(1, count + 1):
        picture = convert_from_bytes(raw, dpi=300, first_page=number, last_page=number, grayscale=True, thread_count=1)[0]
        found = _ocr(picture)
        if ocr_backup.weak(" ".join(line["text"] for line in found)):
            found += [{"text": line["text"]} for line in ocr_backup.read([picture])[0]]
        ours += found
    return [x for x in (layer, ours) if x]


def _like(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.8


def _words(text: str) -> List[str]:
    return re.findall(r"[A-Za-z]{2,}", text)


def _stem(a: str, b: str) -> bool:
    """The same name, allowing for "Ravi" on one paper and "Ravikumar" on another."""
    a, b = a.lower(), b.lower()
    return _like(a, b) or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def father_from_strip(text: str, director: List[str]) -> str:
    """The line printed under "Father's Name" on a PAN card, up to the surname."""
    words = re.findall(r"[A-Z]{3,}", text)
    if len(director) < 2 or len(words) < 2 or _like(words[0], director[0]):
        return ""
    surname = director[-1]
    end = next((i for i, w in enumerate(words) if i and _like(w, surname)), None)
    if end is None:                  # without the surname the reading cannot be told from noise
        return ""
    return " ".join(w.title() for w in words[:end] + [surname])[:80]


def relative_from_name_line(text: str, director: List[str]) -> str:
    """On a PAN card the father's name has the director's middle name and surname, not the director's first name."""
    # a line of an address is not a name, even when a building is named after the family
    if re.search(r"\b[SDWC]\s*/\s*O\b|address|\d{3}|,\s*[A-Za-z0-9]", text, re.I):
        return ""
    words = _words(text)
    if len(director) < 2 or len(words) < 2:
        return ""
    first, last = director[0], director[-1]
    end = next((i for i in range(len(words) - 1, -1, -1) if _like(words[i], last)), None)
    if end is None or any(_like(w, first) for w in words):
        return ""
    if len(director) > 2:
        start = next((i for i, w in enumerate(words[:end]) if _stem(w, director[1])), None)
        if start is None:
            return ""
        words = [words[start] if not _like(words[start], director[1]) else director[1]] + words[start + 1:end] + [last]
    else:
        words = words[max(0, end - 2):end] + [last]
    return " ".join(w.title() for w in words)


def family_care_of(text: str, director: List[str]) -> str:
    """Aadhaar now prints "C/O" for a father or a husband alike. The name is taken only when it is plainly family:
    it carries the director's surname or middle name, and is not the director."""
    m = _CARE_OF.search(text)
    words = _words(m[2]) if m and m[1].upper() == "C" else []
    if len(director) < 2 or not words or _like(words[0], director[0]):
        return ""
    family = director[1:]
    return " ".join(w.title() for w in words)[:80] if any(_like(w, f) or _stem(w, f) for w in words for f in family) else ""


def _column(line: Dict[str, Any], left: int, part: Any) -> str:
    """The words of a line that stand in the column starting at `left`: an Aadhaar card prints the same address in
    another language beside the English one, and an e-Aadhaar letter has notes beside it."""
    if "words" not in line or line.get("part") is not part:
        return line["text"]
    out, end = [], None
    for text, start, stop, top in line["words"]:
        if start < left - 40:
            continue
        height = max(20, line["box"][3] - line["box"][1])
        if end is not None and start - end > height * 3:       # a wide gap: the next column has begun
            break
        out.append(text)
        end = stop
    return " ".join(out)


def _tidy(parts: List[str]) -> Tuple[str, str]:
    """(address, parent or spouse) from the lines of an address, ending at the PIN code."""
    text = ", ".join(p.strip(" ,.;:|'\u2018\u2019") for p in parts if p.strip(" ,.;:|'\u2018\u2019"))
    text = _NUMBERS.sub("", re.sub(r"[|\[\]{}_~=\u00ae\u00a9'\u2018\u2019\"]+", " ", text))
    pin = _PIN.search(text)
    if not pin:
        return "", ""
    text, relative = text[:pin.end()], ""
    early = re.search(r"[SDWC]\s*/\s*[O0]\b", text)
    if early and early.start() < 14:                          # specks read before "S/O"
        text = text[early.start():]
    text = " ".join(w for w in text.split() if not re.fullmatch(r"[a-z]{1,2}[,.]?", w) or w.strip(",.") in _SHORT)
    care = _CARE_OF.search(text)
    if care:
        relative = care[2].strip().title() if care[1].upper() != "C" else ""
        text = text[:care.start()] + text[care.end():]
    text = re.sub(r"\s*,[\s,]*", ", ", re.sub(r"\s+", " ", text)).strip(" ,-.:")
    return text, relative


def address_in(lines: List[Dict[str, Any]]) -> Tuple[str, str, List[Dict[str, Any]]]:
    """(address, parent or spouse named in it, the lines used): the first of `addresses_in`."""
    return next(iter(addresses_in(lines)), ("", "", []))


def addresses_in(lines: List[Dict[str, Any]]):
    """Every address these lines give: after "Address", and from the "S/O …" line of an e-Aadhaar letter."""
    for label in (_ADDRESS, re.compile(r"(?=\b[SDWC]\s*/\s*O\b)", re.I)):
        for start, line in enumerate(lines):
            m = label.search(line["text"])
            if not m:
                continue
            left, part, first = 0, line.get("part"), line["text"][m.end():]
            if "words" in line:
                at = 0
                for index, word in enumerate(line["words"]):
                    if at + len(word[0]) > m.start():
                        left = word[1]
                        first = _column({**line, "words": line["words"][index:]}, left, part)
                        inside = label.search(first)
                        first = first[inside.end():] if inside else first
                        break
                    at += len(word[0]) + 1
            parts, used = [first], [line]
            for later in lines[start + 1:start + 12]:
                if _PIN.search(" ".join(parts)) or len(used) > 7:
                    break
                text = _column(later, left, part) if left else later["text"]
                if text.strip():
                    parts.append(text)
                    used.append(later)
            address, relative = _tidy(parts)
            if address:
                yield address, relative, used
                break


def _seen_words(sources: List[List[Dict[str, Any]]]) -> Counter:
    return Counter(w.lower() for lines in sources for line in lines for w in re.findall(r"[A-Za-z]{3,}", line["text"]))


def _agreement(address: str, seen: Counter) -> float:
    """How much of an address other readings of the same cards also saw, to choose between them."""
    words = address.replace(",", " ").split()
    good = 0.0
    for w in words:
        plain = w.strip(".,()-").lower()
        if re.fullmatch(r"[a-z]{3,}", plain):
            good += 1.0 if seen[plain] > 1 else 0.4
        elif re.fullmatch(r"[a-z]?-?\d+[a-z]?(?:[-/]\d+)?", plain):
            good += 1.0
    return good / max(1, len(words))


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


def _by_relative(director_names: List[str], sources: List[List[Dict[str, Any]]]) -> Optional[str]:
    """Whose card a side without a name is: "D/O Ravikumar" is the director whose middle name that is."""
    for lines in sources:
        relative = address_in(lines)[1].split()
        if relative:
            hits = [n for n in director_names if len(_words(n)) > 2 and _stem(_words(n)[1], relative[0])]
            if len(hits) == 1:
                return hits[0]
    return None


def read_cards(files: List[Tuple[str, bytes]], director_names: List[str]) -> Dict[str, Any]:
    people: Dict[str, Dict[str, Any]] = {}
    unmatched: List[str] = []
    numbers: Dict[str, str] = {}            # card number -> director, held only while these files are read
    cards = []
    for name, raw in files:
        try:
            sources = card_sources(name, raw)
        except Exception:                       # one bad card must not lose the whole reading
            logger.exception("roc reader: a KYC file could not be read")
            unmatched.append(name)
            continue
        own = {re.sub(r"\D", "", m) for lines in sources for line in lines for m in _AADHAAR.findall(line["text"])}
        director = match(director_names, sources)
        if director:
            numbers.update({n: director for n in own})
        cards.append((name, sources, own, director))

    mine: Dict[str, List[List[Dict[str, Any]]]] = {}
    for name, sources, own, director in cards:
        director = director or next((numbers[n] for n in own if n in numbers), None) or _by_relative(director_names, sources)
        if director is None:
            if not any(_PAN_BACK.search(line["text"]) for lines in sources for line in lines):   # nothing to take there
                unmatched.append(name)
            continue
        mine.setdefault(director, []).extend(sources)

    for director, sources in mine.items():
        person = {"director": director, "relative": "", "address": "", "relative_crop": "", "address_crop": ""}
        people[director] = person
        seen = _seen_words(sources)
        found = [x for lines in sources for x in addresses_in(lines)]
        if found:
            address, _, used = max(found, key=lambda x: (_agreement(x[0], seen), len(x[0])))
            person["address"], person["address_crop"] = address, _crop(used)
        words = _words(director)
        care = next((x[1] for x in found if x[1]), "") or next(
            (name for x in found for name in [family_care_of(", ".join(line["text"] for line in x[2]), words)] if name), "")
        # the whole name from the PAN card is better than the one word after "D/O"
        names = [(father, line) for lines in sources for line in lines
                 for father in (father_from_strip(line["text"], words) if line.get("father") else "",
                                relative_from_name_line(line["text"], words)) if father]
        if names:
            count = Counter(n for n, _ in names)
            father, line = max(names, key=lambda x: (len(x[0].split()), count[x[0]], bool(x[1].get("father"))))
            person["relative"] = father
            person["relative_crop"] = _png(line["part"]) if line.get("father") else _name_crop(father, sources)
        elif care:
            person["relative"], person["relative_crop"] = care, _name_crop(care, sources)
    return {"people": list(people.values()), "unmatched": unmatched}


def _name_crop(relative: str, sources: List[List[Dict[str, Any]]]) -> str:
    """The picture of the line the name stands on, for the person to compare with."""
    wanted = _words(relative)
    scored = [(sum(any(_like(w, x) for x in _words(line["text"])) for w in wanted), line)
              for lines in sources for line in lines if "box" in line]
    hits, line = max(scored, key=lambda x: x[0], default=(0, None))
    return _crop([line]) if hits >= 2 else ""
