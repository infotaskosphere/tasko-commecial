"""Drawing PDF pages (pdfium), and OCR (Tesseract)."""
from __future__ import annotations

import os
import subprocess
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from backend.docmatic.common import Problem, upright, write, writer_from

LANGUAGES = {"eng": "English", "hin": "Hindi", "guj": "Gujarati", "mar": "Marathi"}


@contextmanager
def opened(path, password: str = ""):
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(str(path), password=password or None)
        doc.init_forms()                              # so that filled fields are drawn
    except Exception as e:
        raise Problem("The PDF could not be drawn. It may be damaged or password protected.") from e
    try:
        yield doc
    finally:
        doc.close()


def draw(doc, index: int, dpi: float, *, longest: int = 6000):
    """One page as an RGB picture, turned the way a viewer shows it."""
    page = doc[index]
    try:
        w, h = page.get_size()
        scale = min(dpi / 72, longest / max(w, h, 1))
        return page.render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
    finally:
        page.close()


def upright_copy(path: str, name: str, folder: str, limit: int = 500) -> str:
    """A copy whose pages all stand upright, so every tool measures them the same way."""
    writer = writer_from(path, name, limit=limit)
    for page in writer.pages:
        upright(page)
    handle, target = tempfile.mkstemp(suffix=".pdf", dir=folder)
    os.close(handle)
    write(writer, target)
    return target


@lru_cache(maxsize=1)
def installed_languages() -> frozenset:
    try:
        done = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    return frozenset(line.strip() for line in (done.stdout + done.stderr).splitlines()[1:] if line.strip())


def ocr_languages(wanted: str) -> str:
    """"hin+eng" as Tesseract takes it; says which language the server cannot read."""
    names = [w for w in str(wanted or "eng").split("+") if w in LANGUAGES] or ["eng"]
    missing = [LANGUAGES[n] for n in names if n not in installed_languages()]
    if missing:
        raise Problem(f"The server cannot read {', '.join(missing)} scans yet.")
    if "eng" not in names and "eng" in installed_languages():
        names.append("eng")                           # figures and English words on an Indian page
    return "+".join(names)


def _tesseract(picture, lang: str, dpi: int, kind: str, folder: str, extra=()) -> Path:
    handle, image = tempfile.mkstemp(suffix=".png", dir=folder)
    os.close(handle)
    picture.save(image)
    base = image[:-4] + "-read"
    try:
        subprocess.run(["tesseract", image, base, "-l", lang, "--dpi", str(int(dpi)), *extra, kind],
                       check=True, capture_output=True, timeout=240)
    except FileNotFoundError as e:
        raise Problem("The server cannot read scans just now.") from e
    except subprocess.SubprocessError as e:
        raise Problem("A page could not be read. Try a clearer scan.") from e
    finally:
        os.unlink(image)
    return Path(f"{base}.{kind}")


def ocr_text_layer(picture, lang: str, dpi: int, folder: str) -> bytes:
    """A one page PDF holding only invisible, selectable words, placed where the picture shows them."""
    made = _tesseract(picture, lang, dpi, "pdf", folder, ("-c", "textonly_pdf=1"))
    data = made.read_bytes()
    made.unlink()
    return data


def ocr_words(picture, lang: str, dpi: int, folder: str) -> list:
    """Every word Tesseract reads: {text, x0, x1, top, bottom (points), line key, confidence}."""
    made = _tesseract(picture, lang, dpi, "tsv", folder)
    rows = made.read_text(encoding="utf-8", errors="replace").splitlines()
    made.unlink()
    out, k = [], 72 / dpi
    for row in rows[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or cells[0] != "5" or not cells[11].strip():
            continue
        x, y, w, h = (int(cells[i]) for i in (6, 7, 8, 9))
        conf = float(cells[10])
        if conf < 20:
            continue
        out.append({"text": cells[11], "x0": x * k, "x1": (x + w) * k, "top": y * k, "bottom": (y + h) * k,
                    "line": (int(cells[2]), int(cells[3]), int(cells[4])), "conf": conf})
    return out
