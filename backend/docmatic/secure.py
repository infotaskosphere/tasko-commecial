"""Security: protect, unlock, redact, edit and sign, and compare."""
from __future__ import annotations

import difflib
import io
import os
import re
import secrets
import tempfile
from pathlib import Path

from backend.docmatic.common import (MAX_RENDER_PAGES, Problem, check_pdf, choice, colour, number, parse_pages,
                                     pdf_canvas, put_text, reader, stamp, upright, write, writer_from)
from backend.docmatic.render import draw, installed_languages, ocr_words, opened, upright_copy


def protect(inputs, options, extras, out):
    import pikepdf

    password = str(options.get("password") or "")
    if len(password) < 4:
        raise Problem("Choose a password of at least 4 characters.")
    if len(password.encode("utf-8")) > 127:
        raise Problem("That password is too long.")
    may_print = options.get("allow_print", True) is not False
    may_copy = bool(options.get("allow_copy"))
    for item in inputs:
        check_pdf(item["path"], item["name"])
        try:
            pdf = pikepdf.open(item["path"])
        except pikepdf.PasswordError as e:
            raise Problem(f"{item['name']} already has a password. Unlock it first.") from e
        except pikepdf.PdfError as e:
            raise Problem(f"{item['name']} could not be read. Try Repair PDF first.") from e
        with pdf:
            allow = pikepdf.Permissions(print_lowres=may_print, print_highres=may_print, extract=may_copy,
                                        modify_annotation=False, modify_assembly=False, modify_form=True,
                                        modify_other=False)
            pdf.save(out.path(item["name"], "pdf"),
                     encryption=pikepdf.Encryption(user=password, owner=secrets.token_urlsafe(24), R=6, allow=allow))
    out.note("Keep the password safe: the file cannot be opened without it, and OneNexa does not store it.")


def unlock(inputs, options, extras, out):
    import pikepdf

    password = str(options.get("password") or "")
    for item in inputs:
        check_pdf(item["path"], item["name"])
        try:
            pdf = pikepdf.open(item["path"], password=password)
        except pikepdf.PasswordError as e:
            raise Problem(f"That password does not open {item['name']}." if password
                          else f"Type the current password of {item['name']}.") from e
        except pikepdf.PdfError as e:
            raise Problem(f"{item['name']} could not be read. Try Repair PDF first.") from e
        with pdf:
            if not pdf.is_encrypted:
                out.note(f"{item['name']} had no password.")
            pdf.save(out.path(item["name"], "pdf"))


# ── Redact ───────────────────────────────────────────────────────────────────


def _flatten(path: str, target: str) -> None:
    """Filled form fields and comments become part of the page, so that nothing sits hidden in a separate layer."""
    import pypdfium2 as pdfium

    with opened(path) as doc:
        for i in range(len(doc)):
            page = doc[i]
            pdfium.raw.FPDFPage_Flatten(page.raw, 0)
            page.close()
        doc.save(target)


def _found_in_text(page, terms) -> dict:
    """{term: [(left, bottom, right, top), ...]} for the words a page really holds."""
    text = page.get_textpage()
    hits: dict = {}
    for term in terms:
        search = text.search(term, match_case=False)
        while True:
            at = search.get_next()
            if not at:
                break
            for r in range(text.count_rects(at[0], at[1])):
                hits.setdefault(term, []).append(text.get_rect(r))
        search.close()
    text.close()
    return hits


def _found_by_ocr(words, terms) -> dict:
    squash = lambda s: re.sub(r"\W+", "", s).casefold()
    hits: dict = {}
    for term in terms:
        wanted = squash(term)
        if not wanted:
            continue
        joined, owners = "", []
        for i, w in enumerate(words):
            piece = squash(w["text"])
            joined += piece
            owners += [i] * len(piece)
        at = joined.find(wanted)
        while at >= 0:
            for i in sorted(set(owners[at:at + len(wanted)])):
                w = words[i]
                hits.setdefault(term, []).append((w["x0"], w["top"], w["x1"], w["bottom"]))
            at = joined.find(wanted, at + 1)
    return hits


def redact(inputs, options, extras, out):
    import pikepdf

    terms = [t.strip() for t in (options.get("words") or []) if str(t).strip()][:50]
    areas = options.get("areas") or []
    if not terms and not areas:
        raise Problem("Draw a box over what to remove, or type the words to black out.")
    folder = str(out.folder)
    for item in inputs:
        upright_path = upright_copy(item["path"], item["name"], folder, MAX_RENDER_PAGES)
        flat = upright_path[:-4] + "-flat.pdf"
        _flatten(upright_path, flat)
        counted = {t: 0 for t in terms}
        covered: dict = {}                                   # page → boxes as fractions of what is seen
        with pikepdf.open(flat) as source, opened(flat) as doc:
            total = len(source.pages)
            for area in areas:
                index = int(number(area.get("page"), 0, 0, total)) - 1
                if 0 <= index < total:
                    x, y = number(area.get("x"), 0, 0, 1), number(area.get("y"), 0, 0, 1)
                    covered.setdefault(index, []).append(
                        (x, y, x + number(area.get("w"), 0, 0, 1 - x), y + number(area.get("h"), 0, 0, 1 - y)))
            for index in range(total) if terms else []:
                page = doc[index]
                box = [float(v) for v in source.pages[index].cropbox]
                cw, ch = box[2] - box[0], box[3] - box[1]
                layer = page.get_textpage()
                empty = len(layer.get_text_range().strip()) < 8
                layer.close()
                for term, rects in _found_in_text(page, terms).items():
                    counted[term] += 1
                    covered.setdefault(index, []).extend(
                        ((l - box[0]) / cw, (box[3] - t) / ch, (r - box[0]) / cw, (box[3] - b) / ch) for l, b, r, t in rects)
                if empty and "eng" in installed_languages():
                    picture = draw(doc, index, 250, longest=4200)
                    dpi = picture.width * 72 / cw
                    for term, rects in _found_by_ocr(ocr_words(picture, "eng", round(dpi), folder), terms).items():
                        counted[term] += 1
                        covered.setdefault(index, []).extend((l / cw, t / ch, r / cw, b / ch) for l, t, r, b in rects)
                page.close()
            missing = [t for t, n in counted.items() if not n]
            if missing and not covered:
                raise Problem("Not found in " + item["name"] + ": " + ", ".join(f"“{t}”" for t in missing)
                              + ". Nothing was changed.")
            source.remove_unreferenced_resources()           # a shared list of pictures must not travel along
            made = pikepdf.Pdf.new()
            holders = []
            for index in range(total):
                if index in covered:
                    picture = draw(doc, index, 200, longest=4600)
                    _blacken(picture, covered[index])
                    box = [float(v) for v in source.pages[index].cropbox]
                    sheet = pdf_canvas(box[2] - box[0], box[3] - box[1])
                    packed = io.BytesIO()
                    picture.save(packed, "JPEG", quality=92)
                    sheet.image(packed, 0, 0, box[2] - box[0], box[3] - box[1])
                    one = pikepdf.open(io.BytesIO(bytes(sheet.output())))
                    holders.append(one)
                    made.pages.append(one.pages[0])
                else:
                    page = source.pages[index]
                    for key in ("/Annots", "/AA", "/Metadata", "/PieceInfo", "/Thumb"):
                        if key in page.obj:
                            del page.obj[key]
                    made.pages.append(page)
            target = out.path(item["name"], "pdf")
            made.save(target)
            for one in holders:
                one.close()
        with opened(target) as check:                         # never hand back a file that still says the words
            for i in range(len(check)):
                page = check[i]
                left = _found_in_text(page, terms)
                page.close()
                if left:
                    raise Problem("Those words could not be fully removed from " + item["name"] + ". Draw a box over them instead.")
        os.unlink(flat)
        os.unlink(upright_path)
        out.note(f"{item['name']}: {len(covered)} page{'s' if len(covered) != 1 else ''} redacted. Those pages are now pictures, "
                 "so what was under the black boxes is gone for good.")
        if missing:
            out.note("Not found, so not blacked out: " + ", ".join(f"“{t}”" for t in missing) + ".")


def _blacken(picture, boxes) -> None:
    from PIL import ImageDraw

    pen = ImageDraw.Draw(picture)
    w, h = picture.size
    for x0, y0, x1, y1 in boxes:
        pen.rectangle((int(x0 * w) - 2, int(y0 * h) - 2, int(x1 * w) + 2, int(y1 * h) + 2), fill=(0, 0, 0))


# ── Edit and sign ────────────────────────────────────────────────────────────

SHAPES = ("text", "image", "rect", "whiteout", "ellipse", "line", "highlight", "draw", "tick", "cross")


def _paint(sheet, item, w, h, extras) -> None:
    kind = choice(item.get("type"), SHAPES)
    x, y = number(item.get("x"), 0, -0.2, 1.2) * w, number(item.get("y"), 0, -0.2, 1.2) * h
    bw, bh = number(item.get("w"), 0.2, -1, 1.2) * w, number(item.get("h"), 0.05, -1, 1.2) * h
    ink = colour(item.get("colour"))
    line = number(item.get("width"), 1.5, 0.25, 40)
    sheet.set_draw_color(*ink)
    sheet.set_line_width(line)
    opacity = number(item.get("opacity"), 0.4 if kind == "highlight" else 1, 0.05, 1)
    with sheet.local_context(fill_opacity=opacity, stroke_opacity=opacity):
        if kind == "text":
            size = number(item.get("size"), 14, 4, 200)
            sheet.set_font("body", "B" if item.get("bold") else "", size)
            sheet.set_text_color(*ink)
            for n, text in enumerate(str(item.get("text") or "")[:4000].split("\n")[:100]):
                if text:
                    put_text(sheet, x, y + size * 0.95 + n * size * 1.2, text)
        elif kind == "image":
            from PIL import Image

            path = extras.get(str(item.get("image")))
            try:
                with Image.open(path) as picture:
                    ratio = picture.height / picture.width
            except Exception as e:
                raise Problem("One of the pictures could not be read. Add it again.") from e
            width = min(bw, bh / ratio) if bh > 0 else bw
            sheet.image(path, x, y, width, width * ratio)
        elif kind in ("rect", "ellipse"):
            shape = sheet.rect if kind == "rect" else sheet.ellipse
            if item.get("fill"):
                sheet.set_fill_color(*colour(item.get("fill"), (255, 255, 255)))
                shape(x, y, bw, bh, style="DF")
            else:
                shape(x, y, bw, bh, style="D")
        elif kind == "whiteout":
            sheet.set_fill_color(255, 255, 255)
            sheet.rect(x, y, bw, bh, style="F")
        elif kind == "highlight":
            sheet.set_fill_color(*colour(item.get("colour"), (255, 225, 0)))
            sheet.rect(x, y, bw, bh, style="F")
        elif kind == "line":
            sheet.line(x, y, x + bw, y + bh)
        elif kind == "tick":
            sheet.polyline([(x, y + bh * 0.55), (x + bw * 0.35, y + bh * 0.9), (x + bw, y + bh * 0.1)])
        elif kind == "cross":
            sheet.line(x, y, x + bw, y + bh)
            sheet.line(x + bw, y, x, y + bh)
        elif kind == "draw":
            points = [(number(p[0], 0, 0, 1) * w, number(p[1], 0, 0, 1) * h)
                      for p in (item.get("points") or [])[:3000] if isinstance(p, (list, tuple)) and len(p) == 2]
            if len(points) > 1:
                sheet.polyline(points)


def edit(inputs, options, extras, out):
    """`items`: what to put where. x, y, w, h and points are fractions of the page as it is seen, from the top left."""
    items = options.get("items") or []
    if not items:
        raise Problem("Add something to the page first.")
    if len(items) > 1000:
        raise Problem("That is too much to add at once.")
    for item in inputs:
        writer = writer_from(item["path"], item["name"])
        total = len(writer.pages)
        by_page: dict = {}
        for thing in items:
            where = thing.get("page")
            chosen = parse_pages("all", total) if where == "all" else [int(number(where, 1, 1, total)) - 1]
            for index in chosen:
                by_page.setdefault(index, []).append(thing)
        for index, things in by_page.items():
            page = writer.pages[index]
            _, _, w, h = upright(page)
            sheet = pdf_canvas(w, h)
            for thing in things:
                _paint(sheet, thing, w, h, extras)
            stamp(page, bytes(sheet.output()))
        write(writer, out.path(item["name"], "pdf"))


# ── Compare ──────────────────────────────────────────────────────────────────


def _all_words(path: str, name: str, folder: str):
    """[(word, page, x0, top, x1, bottom)] with positions as fractions of the page, plus the page count."""
    import pdfplumber

    from backend.docmatic.layout import plain_copy

    flat = plain_copy(path, name, folder)
    words: list = []
    with pdfplumber.open(flat) as pdf, opened(flat) as doc:
        total = len(pdf.pages)
        if total > 100:
            raise Problem(f"{name} has {total} pages. Compare takes at most 100: split it first.")
        for i, page in enumerate(pdf.pages):
            found = page.extract_words(x_tolerance=1.5)
            if not found and "eng" in installed_languages():
                picture = draw(doc, i, 200, longest=3600)
                found = ocr_words(picture, "eng", round(picture.width * 72 / page.width), folder)
            words += [(w["text"], i, w["x0"] / page.width, w["top"] / page.height,
                       w["x1"] / page.width, w["bottom"] / page.height) for w in found]
    return words, total, flat


def compare(inputs, options, extras, out):
    from PIL import Image, ImageChops, ImageDraw

    if len(inputs) != 2:
        raise Problem("Choose exactly two PDFs: the older one first, then the newer one.")
    folder = str(out.folder)
    a_words, a_pages, a_flat = _all_words(inputs[0]["path"], inputs[0]["name"], folder)
    b_words, b_pages, b_flat = _all_words(inputs[1]["path"], inputs[1]["name"], folder)
    matcher = difflib.SequenceMatcher(None, [w[0] for w in a_words], [w[0] for w in b_words], autojunk=False)
    removed, added, changes = [], [], []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        removed += a_words[i1:i2]
        added += b_words[j1:j2]
        page = (b_words[j1][1] if j2 > j1 else a_words[i1][1]) + 1
        before = " ".join(w[0] for w in a_words[i1:i2])
        after = " ".join(w[0] for w in b_words[j1:j2])
        changes.append((page, before, after))
    lines = [f"Older: {inputs[0]['name']} ({a_pages} pages)", f"Newer: {inputs[1]['name']} ({b_pages} pages)", ""]
    looks_different = []
    pages_made: list = []
    with opened(a_flat) as a_doc, opened(b_flat) as b_doc:
        for i in range(max(a_pages, b_pages)):
            left = draw(a_doc, i, 100) if i < a_pages else None
            right = draw(b_doc, i, 100) if i < b_pages else None
            if left and right and not any(w[1] == i for w in removed + added):
                if left.size != right.size or (ImageChops.difference(left, right).convert("L")
                                               .point(lambda v: 255 if v > 40 else 0).getbbox()):
                    looks_different.append(i + 1)
            for picture, words, tint in ((left, removed, (255, 60, 60, 90)), (right, added, (30, 190, 80, 90))):
                if not picture:
                    continue
                layer = Image.new("RGBA", picture.size, (0, 0, 0, 0))
                pen = ImageDraw.Draw(layer)
                for _, page, x0, top, x1, bottom in words:
                    if page == i:
                        pen.rectangle((x0 * picture.width - 1, top * picture.height - 1,
                                       x1 * picture.width + 1, bottom * picture.height + 1), fill=tint)
                picture.paste(layer, (0, 0), layer)
            pages_made.append((left, right))
    if not changes and not looks_different and a_pages == b_pages:
        lines.append("No difference was found: the words and the look of every page are the same.")
    else:
        lines.append(f"{len(changes)} change{'s' if len(changes) != 1 else ''} in the words: "
                     f"{len(removed)} word{'s' if len(removed) != 1 else ''} removed, {len(added)} added.")
        if looks_different:
            lines.append("Same words but a different look (picture, spacing or format) on page "
                         + ", ".join(map(str, looks_different)) + ".")
        lines.append("")
        for page, before, after in changes[:400]:
            if before and after:
                lines.append(f"Page {page}: “{before[:300]}” became “{after[:300]}”")
            else:
                lines.append(f"Page {page}: {'removed' if before else 'added'} “{(before or after)[:300]}”")
        if len(changes) > 400:
            lines.append(f"… and {len(changes) - 400} more, marked on the pages.")
    report = pdf_canvas(842, 595)
    report.set_font("body", "B", 15)
    report.text(36, 44, "Comparison")
    report.set_font("body", "", 10)
    report.set_xy(36, 60)
    report.set_auto_page_break(True, 36)
    report.set_left_margin(36)
    report.set_right_margin(36)
    for line in lines:
        report.multi_cell(770, 15, line or " ", new_x="LMARGIN", new_y="NEXT")
    report.set_auto_page_break(False)
    for i, pair in enumerate(pages_made):
        report.add_page()
        for side, picture in enumerate(pair):
            x = 24 + side * 405
            report.set_font("body", "B", 9)
            report.set_text_color(0, 0, 0)
            report.text(x, 22, f"{'Older' if not side else 'Newer'}, page {i + 1}")
            if picture is None:
                report.set_font("body", "", 9)
                report.text(x, 50, "No such page")
                continue
            k = min(389 / picture.width, 555 / picture.height)
            packed = io.BytesIO()
            picture.save(packed, "JPEG", quality=85)
            report.image(packed, x, 30, picture.width * k, picture.height * k)
            report.set_draw_color(180, 180, 180)
            report.rect(x, 30, picture.width * k, picture.height * k)
    report.output(str(out.path(inputs[1]["name"], "pdf", " (compared)")))
    out.text = "\n".join(lines)[:100_000]
    os.unlink(a_flat)
    os.unlink(b_flat)
