"""Organise and edit whole pages: merge, split, remove, extract, organise, rotate, page numbers, watermark, crop."""
from __future__ import annotations

import io

from pypdf import PageObject, PdfWriter
from pypdf.generic import RectangleObject

from backend.docmatic.common import (MAX_PAGES, WORD_TYPES, Problem, choice, colour, ext, number, parse_pages,
                                     pdf_canvas, put_text, reader, stamp, stem, text_width, upright, write,
                                     writer_from)


def merge(inputs, options, extras, out):
    if len(inputs) < 2:
        raise Problem("Choose at least two files to merge.")
    writer, total = PdfWriter(), 0
    for item in inputs:
        path = item["path"]
        if ext(item["name"]) in WORD_TYPES:
            from backend.docmatic.to_pdf import office_to_pdf
            path = office_to_pdf(path, item["name"])
        doc = reader(path, item["name"])
        total += len(doc.pages)
        if total > MAX_PAGES:
            raise Problem(f"Together the files have more than {MAX_PAGES} pages. Merge fewer at a time.")
        writer.append(doc, outline_item=stem(item["name"]))
    write(writer, out.path(inputs[0]["name"], "pdf", " (merged)"))


def _pick(doc, pages, target) -> None:
    writer = PdfWriter()
    writer.append(doc, pages=list(pages), import_outline=False)
    write(writer, target)


def split(inputs, options, extras, out):
    mode = choice(options.get("mode"), ("ranges", "every", "count"))
    for item in inputs:
        doc = reader(item["path"], item["name"])
        total = len(doc.pages)
        if mode == "every":
            groups = [([i], f" page {i + 1}") for i in range(total)]
        elif mode == "count":
            size = int(number(options.get("count"), 0, 0, total))
            if size < 1:
                raise Problem("Type how many pages each part should have.")
            groups = [(list(range(i, min(i + size, total))), f" part {n}")
                      for n, i in enumerate(range(0, total, size), 1)]
        else:
            parts = [p.strip() for p in str(options.get("ranges") or "").replace(";", ",").split(",") if p.strip()]
            if not parts:
                raise Problem("Type the ranges, for example 1-3, 4-8.")
            groups = []
            for p in parts:
                chosen = parse_pages(p, total)
                groups.append((chosen, f" page{'s' if len(chosen) > 1 else ''} {p.replace(' ', '')}"))
        if len(groups) > 200:
            raise Problem("That makes more than 200 files. Split into larger parts.")
        for pages, suffix in groups:
            _pick(doc, pages, out.path(item["name"], "pdf", suffix))


def remove(inputs, options, extras, out):
    for item in inputs:
        doc = reader(item["path"], item["name"])
        gone = set(parse_pages(options.get("pages"), len(doc.pages)))
        keep = [i for i in range(len(doc.pages)) if i not in gone]
        if not keep:
            raise Problem("That would remove every page. Leave at least one.")
        _pick(doc, keep, out.path(item["name"], "pdf"))


def extract(inputs, options, extras, out):
    for item in inputs:
        doc = reader(item["path"], item["name"])
        pages = parse_pages(options.get("pages"), len(doc.pages))
        if options.get("separate"):
            for i in pages:
                _pick(doc, [i], out.path(item["name"], "pdf", f" page {i + 1}"))
        else:
            _pick(doc, pages, out.path(item["name"], "pdf"))


def organise(inputs, options, extras, out):
    """`plan`: the new document page by page: {file, page, rotate} or {blank: true}."""
    docs = [reader(item["path"], item["name"]) for item in inputs]
    plan = options.get("plan")
    if not isinstance(plan, list) or not plan:
        raise Problem("Arrange at least one page.")
    if len(plan) > MAX_PAGES:
        raise Problem(f"At most {MAX_PAGES} pages at a time.")
    writer = PdfWriter()
    size = (595.28, 841.89)
    for step in plan:
        if step.get("blank"):
            writer.add_blank_page(*size)
        else:
            try:
                doc = docs[int(step.get("file", 0))]
                index = int(step["page"]) - 1
                if index < 0 or int(step.get("file", 0)) < 0:
                    raise IndexError
                source = doc.pages[index]
            except (IndexError, KeyError, TypeError, ValueError):
                raise Problem("One of the pages is no longer there. Choose the files again.")
            writer.append(doc, pages=[index], import_outline=False)
            size = (float(source.cropbox.width), float(source.cropbox.height))
            if source.rotation % 180:
                size = size[::-1]
        turn = int(number(step.get("rotate"), 0, 0, 270)) // 90 * 90
        if turn:
            writer.pages[-1].rotate(turn)
    write(writer, out.path(inputs[0]["name"], "pdf"))


def rotate(inputs, options, extras, out):
    angle = int(choice(str(options.get("angle") or "90"), ("90", "180", "270")))
    turns = options.get("turns") or {}            # {"3": 90} turns single pages
    for item in inputs:
        writer = writer_from(item["path"], item["name"])
        total = len(writer.pages)
        if turns:
            for key, value in turns.items():
                index = int(number(key, 0, 0, total)) - 1
                if 0 <= index < total and int(value) % 360 in (90, 180, 270):
                    writer.pages[index].rotate(int(value) % 360)
        else:
            for i in parse_pages(options.get("pages"), total, empty_means_all=True):
                writer.pages[i].rotate(angle)
        write(writer, out.path(item["name"], "pdf"))


POSITIONS = ("bottom-center", "bottom-left", "bottom-right", "top-center", "top-left", "top-right")


def numbers(inputs, options, extras, out):
    position = choice(options.get("position"), POSITIONS)
    style = choice(options.get("style"), ("n", "page-n", "n-of-N", "page-n-of-N"))
    start = int(number(options.get("start"), 1, 0, 100000))
    size = number(options.get("size"), 11, 6, 48)
    margin = number(options.get("margin"), 28, 8, 144)
    ink = colour(options.get("colour"))
    for item in inputs:
        writer = writer_from(item["path"], item["name"])
        chosen = sorted(set(parse_pages(options.get("pages"), len(writer.pages), empty_means_all=True)))
        last = start + len(chosen) - 1
        for n, i in enumerate(chosen, start):
            page = writer.pages[i]
            _, _, w, h = upright(page)
            label = {"n": f"{n}", "page-n": f"Page {n}", "n-of-N": f"{n} of {last}",
                     "page-n-of-N": f"Page {n} of {last}"}[style]
            sheet = pdf_canvas(w, h)
            sheet.set_font("body", "", size)
            sheet.set_text_color(*ink)
            tw = text_width(sheet, label)
            side = position.split("-")[1]
            x = margin if side == "left" else w - margin - tw if side == "right" else (w - tw) / 2
            y = margin + size * 0.8 if position.startswith("top") else h - margin
            put_text(sheet, x, y, label)
            stamp(page, bytes(sheet.output()))
        write(writer, out.path(item["name"], "pdf"))


def watermark(inputs, options, extras, out):
    text = str(options.get("text") or "").strip()[:120]
    image = extras.get("image")
    if not text and not image:
        raise Problem("Type the watermark text, or choose a stamp image.")
    opacity = number(options.get("opacity"), 0.25, 0.03, 1)
    angle = number(options.get("angle"), 45, -180, 180)
    place = choice(options.get("place"), ("center", "top", "bottom", "tile"))
    ink = colour(options.get("colour"), (120, 120, 120))
    under = options.get("layer") == "under"
    wide = number(options.get("width"), 0.6, 0.05, 1)        # of the page
    ratio = 1.0
    if image:
        from PIL import Image
        try:
            with Image.open(image) as picture:
                ratio = picture.height / picture.width
        except Exception as e:
            raise Problem("The stamp image could not be read. Use a PNG or JPG picture.") from e
    for item in inputs:
        writer = writer_from(item["path"], item["name"])
        made = {}
        for i in sorted(set(parse_pages(options.get("pages"), len(writer.pages), empty_means_all=True))):
            page = writer.pages[i]
            _, _, w, h = upright(page)
            key = (round(w, 1), round(h, 1))
            if key not in made:
                sheet = pdf_canvas(w, h)
                if image:
                    bw = w * (wide if place != "tile" else wide / 2.5)
                    bh = bw * ratio
                else:
                    size = number(options.get("size"), 0, 0, 300)
                    if not size:                        # as large as fits the width asked for
                        sheet.set_font("body", "B", 100)
                        target = w * (wide if place != "tile" else wide / 2.5)
                        size = min(200.0, 100 * target / max(1.0, text_width(sheet, text)))
                    sheet.set_font("body", "B", size)
                    sheet.set_text_color(*ink)
                    bw, bh = text_width(sheet, text), size
                if place == "tile":
                    spots = [(x, y) for x in (w * 0.2, w * 0.5, w * 0.8) for y in (h * 0.15, h * 0.4, h * 0.65, h * 0.9)]
                else:
                    cy = h / 2 if place == "center" else bh / 2 + h * 0.05 if place == "top" else h - bh / 2 - h * 0.05
                    spots = [(w / 2, cy)]
                turn = angle if place in ("center", "tile") else 0
                with sheet.local_context(fill_opacity=opacity, stroke_opacity=opacity):
                    for cx, cy in spots:
                        with sheet.rotation(turn, cx, cy):
                            if image:
                                sheet.image(image, cx - bw / 2, cy - bh / 2, bw, bh)
                            else:
                                put_text(sheet, cx - bw / 2, cy + bh * 0.34, text)
                made[key] = bytes(sheet.output())
            stamp(page, made[key], under=under)
        write(writer, out.path(item["name"], "pdf"))


def crop(inputs, options, extras, out):
    """`box`: the part to keep, as fractions of the page seen (x, y from the top left); or `margins` in mm."""
    box, margins = options.get("box"), options.get("margins") or {}
    for item in inputs:
        writer = writer_from(item["path"], item["name"])
        for i in sorted(set(parse_pages(options.get("pages"), len(writer.pages), empty_means_all=True))):
            page = writer.pages[i]
            left, bottom, w, h = upright(page)
            if box:
                x, y = number(box.get("x"), 0, 0, 0.98), number(box.get("y"), 0, 0, 0.98)
                bw, bh = number(box.get("w"), 1, 0.02, 1 - x), number(box.get("h"), 1, 0.02, 1 - y)
                area = (left + x * w, bottom + (1 - y - bh) * h, left + (x + bw) * w, bottom + (1 - y) * h)
            else:
                mm = 72 / 25.4
                t, r, b, l = (number(margins.get(k), 0, 0, 500) * mm for k in ("top", "right", "bottom", "left"))
                if not any((t, r, b, l)):
                    raise Problem("Drag over the page, or type how much to trim.")
                if l + r >= w - 10 or t + b >= h - 10:
                    raise Problem("The margins are larger than the page.")
                area = (left + l, bottom + b, left + w - r, bottom + h - t)
            page.cropbox = RectangleObject(area)
            page.trimbox = RectangleObject(area)
        write(writer, out.path(item["name"], "pdf"))
    out.note("Cropping hides what is outside the box; it does not erase it. Use Redact PDF for secrets.")
