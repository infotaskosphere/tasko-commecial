"""The words of a file attached in AIWeave.

The words themselves are given back to the chat, so questions are answered from what the paper says and not from a
summary of it. Nothing is stored. Typed files are read on this server and are not sent anywhere to be read. A scan
or a photo is read by Gemini (with the office's own key when it has one), and by this server's own OCR when an
office uses its own keys and none is Gemini's, or Gemini fails. Self-contained, so it can later run inside the
desktop software.
"""
from __future__ import annotations

import base64
import csv
import io
import logging
import shutil
from typing import List, Tuple

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from backend import ocr_backup, pdf_text
from backend.ai import aiweave_router as aiweave
from backend.ai_document_reader import require_document_reader
from backend.dependencies import get_current_user
from backend.request_speed import aside
from backend.upload_limits import read_upload

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/aiweave", tags=["AIWeave"])

MAX_FILES = 10
MAX_CHARS = 100_000          # of one file
MAX_PAGES = 60
MAX_SCANS = 30               # scanned pages of one file
BATCH = 8                    # scanned pages shown to Gemini at a time
MAX_ROWS = 2000
PICTURES = ("jpg", "jpeg", "png", "webp", "gif")
TYPES = ("pdf", "docx", "xlsx", "xlsm", "xls", "csv", "txt") + PICTURES
TRANSCRIBE = ("Transcribe all the text in this picture exactly as it appears, in reading order. If it holds no text, "
              "describe what it shows in a few plain sentences. Add nothing else.")


def _pages(raw: bytes) -> Tuple[List[str], List[int], List[str]]:
    """The typed text of a PDF's pages, which of them are only a picture, and what was left out."""
    import pdfplumber

    notes: List[str] = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        total = len(pdf.pages)
        pages = pdf_text.read(raw, pdf.pages[:MAX_PAGES])
    scanned = [i for i, text in enumerate(pages) if len(text.strip()) < pdf_text.A_PICTURE]
    if total > MAX_PAGES:
        notes.append(f"Only the first {MAX_PAGES} of {total} pages were read.")
    if len(scanned) > MAX_SCANS:
        notes.append(f"Only {MAX_SCANS} of {len(scanned)} scanned pages were read.")
    return pages, scanned[:MAX_SCANS], notes


def _drawn(raw: bytes, numbers: List[int]) -> List[Tuple[str, str]]:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        return [_jpeg(pdf.pages[i].to_image(resolution=150).original) for i in numbers]


def _jpeg(picture) -> Tuple[str, str]:
    picture = picture.convert("RGB")
    picture.thumbnail((2000, 2000))
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=80)
    return base64.b64encode(out.getvalue()).decode(), "image/jpeg"


def _upright(raw: bytes):
    from PIL import Image, ImageOps

    return ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")


def _text_of_pages(pages: List[str]) -> str:
    return "\n\n".join(f"--- Page {i + 1} ---\n{t.strip()}" for i, t in enumerate(pages) if t.strip())


async def _pdf(raw: bytes, user) -> Tuple[str, List[str]]:
    pages, scanned, notes = await aside(_pages, raw)
    if scanned:
        allowed, key = await aiweave.picture_key(user)
        if allowed:
            try:
                seen = []
                for start in range(0, len(scanned), BATCH):
                    numbers = scanned[start:start + BATCH]
                    ask = ("These are scanned pages of one document. Transcribe all their text exactly, in order, and "
                           "add nothing. Before each page write a line like --- Page N ---, using these page numbers "
                           f"in order: {', '.join(str(n + 1) for n in numbers)}.")
                    seen.append(await _gemini(await aside(_drawn, raw, numbers), ask, key))
                typed = ["" if i in scanned else t for i, t in enumerate(pages)]
                return "\n\n".join(part for part in [_text_of_pages(typed), *seen] if part.strip()), notes
            except Exception as exc:
                logger.warning("Gemini could not read scanned pages (%s); using the server's OCR", type(exc).__name__)
        pages = await aside(pdf_text.with_scans, raw, pages, None, MAX_SCANS)
        if not allowed and not _text_of_pages(pages):
            raise HTTPException(422, "This scan could not be read. Your office uses its own AI keys, so add a Google "
                                     "Gemini key under Accounts to have difficult scans read.")
    return _text_of_pages(pages), notes


def _docx(raw: bytes) -> str:
    from docx import Document
    from docx.table import Table

    lines = []
    for block in Document(io.BytesIO(raw)).iter_inner_content():
        if isinstance(block, Table):
            lines += [" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows]
        else:
            lines.append(block.text)
    return "\n".join(lines)


def _sheet(raw: bytes, ext: str) -> Tuple[str, List[str]]:
    rows: List[str] = []
    if ext == "csv":
        for row in csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))):
            rows.append("\t".join(row))
    elif ext == "xls":
        import xlrd

        for sheet in xlrd.open_workbook(file_contents=raw).sheets():
            rows.append(f"--- Sheet: {sheet.name} ---")
            rows += ["\t".join(str(v) for v in sheet.row_values(i)) for i in range(sheet.nrows)]
    else:
        import openpyxl

        book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        for sheet in book.worksheets:
            rows.append(f"--- Sheet: {sheet.title} ---")
            for row in sheet.iter_rows(values_only=True):
                if any(v not in (None, "") for v in row):
                    rows.append("\t".join("" if v is None else str(v) for v in row))
                if len(rows) > MAX_ROWS:
                    break
    notes = [f"Only the first {MAX_ROWS} rows were read."] if len(rows) > MAX_ROWS else []
    return "\n".join(rows[:MAX_ROWS]), notes


def _ocr(raw: bytes) -> str:
    """What this server's own OCR reads in a picture; "" when it cannot."""
    picture = _upright(raw)
    text = ""
    if shutil.which("tesseract"):
        import pytesseract

        try:
            text = pytesseract.image_to_string(picture, config="--psm 4", timeout=60)
        except RuntimeError:
            logger.warning("OCR took too long on an attached picture")
    return ocr_backup.one(picture, text)


async def _gemini(images: List[Tuple[str, str]], ask: str, key: str) -> str:
    from backend.gemini_reader import read_images

    return await read_images(images, ask, key=key)


async def _picture(raw: bytes, user) -> str:
    allowed, key = await aiweave.picture_key(user)
    if allowed:
        try:
            return await _gemini([_jpeg(await aside(_upright, raw))], TRANSCRIBE, key)
        except Exception as exc:
            logger.warning("Gemini could not read a picture (%s); using the server's OCR", type(exc).__name__)
    text = await aside(_ocr, raw)
    if not allowed and not text.strip():
        raise HTTPException(422, "No text could be read in this picture. Your office uses its own AI keys, so add a "
                                 "Google Gemini key under Accounts to have pictures read.")
    return text


async def read_one(filename: str, raw: bytes, user) -> Tuple[str, List[str]]:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in TYPES:
        raise HTTPException(415, "This kind of file cannot be read. Use PDF, Word (.docx), Excel, CSV, text or a picture.")
    if not raw:
        raise HTTPException(400, "The file is empty.")
    notes: List[str] = []
    try:
        if ext == "pdf":
            text, notes = await _pdf(raw, user)
        elif ext == "docx":
            text = await aside(_docx, raw)
        elif ext in ("xlsx", "xlsm", "xls", "csv"):
            text, notes = await aside(_sheet, raw, ext)
        elif ext == "txt":
            text = raw.decode("utf-8-sig", errors="replace")
        else:
            text = await _picture(raw, user)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("AIWeave could not read a %s file: %s", ext, type(exc).__name__)
        raise HTTPException(422, "The file could not be opened. It may be damaged or locked with a password.")
    if not text.strip():
        raise HTTPException(422, "No text was found in this file.")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
        notes.append("The file is very long, so only its beginning was read.")
    return text, notes


@router.post("/read", dependencies=[Depends(require_document_reader)])
async def read_files(files: List[UploadFile] = File(...), user=Depends(get_current_user)):
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"Attach at most {MAX_FILES} files at a time.")
    results, errors = [], []
    for upload in files:
        name = upload.filename or "file"
        try:
            text, notes = await read_one(name, await read_upload(upload, refuse=True), user)
            results.append({"filename": name, "text": text, "notes": notes})
        except HTTPException as exc:
            errors.append({"filename": name, "error": str(exc.detail)})
    return {"results": results, "errors": errors}
