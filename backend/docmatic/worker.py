"""Runs one DocMatic job in its own process: python -I backend/docmatic/worker.py <job.json>"""
from __future__ import annotations

import json
import os
import shutil
import sys
import traceback
import types
from pathlib import Path

if __name__ == "__main__" and "backend" not in sys.modules:
    # The job needs only the tools, not the whole server: no database, no server settings in this process.
    _package = types.ModuleType("backend")
    _package.__path__ = [str(Path(__file__).resolve().parent.parent)]
    sys.modules["backend"] = _package

from backend.docmatic import ai, forms, from_pdf, optimise, pages, secure, to_pdf
from backend.docmatic.common import (IMAGE_TYPES, MAX_PAGES, WORD_TYPES, Outputs, Problem, ext, reader, stem, write)

TOOLS = {
    "merge": pages.merge, "split": pages.split, "remove": pages.remove, "extract": pages.extract,
    "organise": pages.organise, "rotate": pages.rotate, "numbers": pages.numbers, "watermark": pages.watermark,
    "crop": pages.crop, "scan": to_pdf.scan, "compress": optimise.compress, "repair": optimise.repair,
    "ocr": optimise.ocr, "word": to_pdf.word, "jpg": to_pdf.images, "ppt": to_pdf.powerpoint, "excel": to_pdf.excel,
    "html": to_pdf.web, "pdfword": from_pdf.word, "pdfjpg": from_pdf.jpg, "pdfppt": from_pdf.ppt,
    "pdfexcel": from_pdf.excel, "pdfa": from_pdf.pdfa, "markdown": from_pdf.markdown, "edit": secure.edit,
    "sign": secure.edit, "forms": forms.forms, "unlock": secure.unlock, "protect": secure.protect,
    "redact": secure.redact, "compare": secure.compare, "summary": ai.summary, "translate": ai.translate,
}
AI_TOOLS = {"summary", "translate"}
# Steps a saved workflow may chain: each takes PDFs and gives PDFs.
STEPS = ("merge", "compress", "repair", "ocr", "rotate", "numbers", "watermark", "crop", "remove", "extract",
         "protect", "unlock", "pdfa")


def _as_pdfs(items, folder: Path) -> list:
    """Word, PowerPoint, Excel and pictures become PDFs, keeping their names, before a workflow starts."""
    out = []
    for n, item in enumerate(items):
        kind = ext(item["name"])
        if kind == ".pdf":
            out.append(item)
            continue
        step = folder / f"first-{n}"
        step.mkdir()
        made = Outputs(step)
        if kind in IMAGE_TYPES:
            to_pdf.images([item], {"size": "a4", "orientation": "auto"}, {}, made)
        else:
            path = to_pdf.office_to_pdf(item["path"], item["name"], str(step))
            shutil.move(path, made.path(item["name"], "pdf"))
        out.append({"path": made.files[0]["path"], "name": made.files[0]["name"]})
    return out


def workflow(inputs, options, extras, out):
    steps = options.get("steps")
    if not isinstance(steps, list) or not steps:
        raise Problem("Add at least one step to the workflow.")
    if len(steps) > 8:
        raise Problem("A workflow takes at most 8 steps.")
    if any(s.get("tool") not in STEPS for s in steps):
        raise Problem("One of the steps cannot be used in a workflow.")
    if any(s["tool"] == "protect" for s in steps[:-1]):
        raise Problem("Put “Protect” last: nothing can work on a locked file.")
    root = Path(out.folder)
    current = _as_pdfs(inputs, root)
    for n, step in enumerate(steps):
        folder = root / f"step-{n}"
        folder.mkdir()
        made = Outputs(folder)
        if step["tool"] != "merge" or len(current) > 1:
            TOOLS[step["tool"]](current, dict(step.get("options") or {}), extras, made)
            current = [dict(f) for f in made.files]
        for note in made.notes:
            out.note(note)
    for item in current:
        shutil.move(item["path"], out.path(item["name"], "pdf"))


def _compose(paths, target) -> None:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docxcompose.composer import Composer

    master = Document(paths[0])
    composer = Composer(master)
    for path in paths[1:]:
        master.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        composer.append(Document(path))
    composer.save(str(target))


def _as_docx(item, folder: Path) -> str:
    """A .docx of this Word or PDF file."""
    kind = ext(item["name"])
    if kind == ".docx":
        to_pdf.check_office(item["path"], item["name"])
        return item["path"]
    work = folder / f"docx-{len(list(folder.iterdir()))}"
    work.mkdir()
    if kind == ".doc":
        return to_pdf.soffice(item["path"], to_pdf.check_office(item["path"], item["name"]), "docx", str(work))
    if kind != ".pdf":
        raise Problem("“One merged Word” works with PDF and Word files.")
    from_pdf.pdf_to_docx(item["path"], item["name"], work / "made.docx", str(work))
    return str(work / "made.docx")


def page_pictures(item, options: dict, folder: Path) -> dict:
    import base64
    import io

    from backend.docmatic.common import number
    from backend.docmatic.render import draw, opened

    if ext(item["name"]) != ".pdf":
        raise Problem("Page pictures are for PDF files.")
    width = int(number(options.get("width"), 240, 100, 1200))
    password = str(options.get("password") or "")
    reader(item["path"], item["name"], password)
    with opened(item["path"], password) as doc:
        total = len(doc)
        start = int(number(options.get("start"), 1, 1, total))
        pages = []
        for i in range(start - 1, min(total, start - 1 + int(number(options.get("count"), 24, 1, 48)))):
            page = doc[i]
            w, h = page.get_size()
            page.close()
            picture = draw(doc, i, width * 72 / w, longest=2400)
            packed = io.BytesIO()
            picture.save(packed, "JPEG", quality=80)
            pages.append({"n": i + 1, "w": round(w, 2), "h": round(h, 2),
                          "image": "data:image/jpeg;base64," + base64.b64encode(packed.getvalue()).decode("ascii")})
    return {"total": total, "pages": pages}


def run(job: dict) -> dict:
    tool, options, extras = job["tool"], job.get("options") or {}, job.get("extras") or {}
    inputs, download = job.get("inputs") or [], job.get("download") or "each"
    folder = Path(job["folder"])
    if tool == "_pages":
        return {"files": [], "data": page_pictures(inputs[0], options, folder)}
    if tool == "_fields":
        item = inputs[0]
        data = {"fields": forms.list_fields(item["path"], item["name"]),
                "blanks": forms.blanks(item["path"], item["name"]) if options.get("suggest") else []}
        return {"files": [], "data": data}
    (folder / "out").mkdir(exist_ok=True)
    out = Outputs(folder / "out")
    if tool != "html" and not inputs:
        raise Problem("Choose a file first.")
    originals_are_word = bool(inputs) and all(ext(i["name"]) in WORD_TYPES for i in inputs)
    if download == "word" and tool in ("merge", "word") and originals_are_word:
        # Word files merged as Word keep their own formatting: no trip through PDF.
        paths = [_as_docx(i, folder / "out") for i in inputs]
        _compose(paths, out.path(inputs[0]["name"], "docx", " (merged)" if len(paths) > 1 else ""))
    else:
        (workflow if tool == "workflow" else TOOLS[tool])(inputs, options, extras, out)
        if download == "pdf" and len(out.files) > 1:
            if any(ext(f["name"]) != ".pdf" for f in out.files):
                raise Problem("Only PDF results can be merged into one PDF.")
            made = list(out.files)
            out.files, out._taken = [], set()
            _merge_pdfs(made, out, inputs)
        elif download == "word":
            made = list(out.files)
            if not made or any(ext(f["name"]) not in (".pdf", ".docx") for f in made):
                raise Problem("These results cannot be joined into one Word file.")
            paths = [_as_docx(f, folder / "out") for f in made]
            out.files, out._taken = [], set()
            name = inputs[0]["name"] if inputs else made[0]["name"]
            _compose(paths, out.path(name, "docx", " (merged)" if len(paths) > 1 else ""))
    if not out.files:
        raise Problem("Nothing was made.")
    return {"files": out.files, "notes": out.notes, "text": out.text}


def _merge_pdfs(made, out, inputs) -> None:
    from pypdf import PdfWriter

    writer, total = PdfWriter(), 0
    for item in made:
        doc = reader(item["path"], item["name"])
        total += len(doc.pages)
        if total > MAX_PAGES:
            raise Problem(f"Together the files have more than {MAX_PAGES} pages.")
        writer.append(doc, outline_item=stem(item["name"]))
    # written beside the parts, under a number none of them has
    target = Path(out.folder) / "merged.pdf"
    write(writer, target)
    out.files.append({"path": str(target), "name": f"{stem(inputs[0]['name'] if inputs else made[0]['name'])} (merged).pdf"})


def _first_to_go() -> None:
    """If the server runs short of memory, let the system stop this job (and what it starts), not the whole app."""
    try:
        Path("/proc/self/oom_score_adj").write_text("900")
    except OSError:
        pass


def main(job_file: str) -> int:
    _first_to_go()
    job = json.loads(Path(job_file).read_text(encoding="utf-8"))
    try:
        result = run(job)
    except Problem as e:
        result = {"error": str(e)}
    except MemoryError:
        result = {"error": "This file is too large for the server. Split it first."}
    except Exception:
        traceback.print_exc()
        result = {"error": "This file could not be processed. Try Repair PDF, or a different file."}
    (Path(job["folder"]) / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
