"""PDF forms: read the fields, fill them (in any language), make new ones, and suggest where blanks are."""
from __future__ import annotations

import re

from pypdf import PdfWriter
from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject, FloatObject, NameObject, NumberObject,
                           RectangleObject, StreamObject, TextStringObject)

from backend.docmatic.common import (Problem, number, pdf_canvas, put_text, reader, stamp, text_width, upright, write,
                                     writer_from)

COMB, MULTILINE, RADIO, PUSH = 1 << 24, 1 << 12, 1 << 15, 1 << 16


def _inherited(widget, key):
    node = widget
    for _ in range(20):
        if key in node:
            return node[key]
        if "/Parent" not in node:
            return None
        node = node["/Parent"]
    return None


def _full_name(widget) -> str:
    parts, node = [], widget
    for _ in range(20):
        if "/T" in node:
            parts.append(str(node["/T"]))
        if "/Parent" not in node:
            break
        node = node["/Parent"]
    return ".".join(reversed(parts))


def widgets(doc):
    """Every field box: (page index, the widget, its full name, its kind)."""
    for index, page in enumerate(doc.pages):
        for ref in page.get("/Annots") or []:
            widget = ref.get_object()
            if widget.get("/Subtype") != "/Widget":
                continue
            kind = str(_inherited(widget, "/FT") or "")
            flags = int(_inherited(widget, "/Ff") or 0)
            if kind == "/Tx":
                shown = "text"
            elif kind == "/Ch":
                shown = "choice"
            elif kind == "/Btn" and not flags & PUSH:
                shown = "radio" if flags & RADIO else "checkbox"
            else:
                continue
            yield index, widget, _full_name(widget), shown


def _on_states(widget) -> list:
    normal = ((widget.get("/AP") or {}).get("/N") or {})
    return [str(k)[1:] for k in normal.keys() if str(k) != "/Off"] if hasattr(normal, "keys") else []


def list_fields(path: str, name: str) -> list:
    doc = reader(path, name)
    found: dict = {}
    for index, widget, field, kind in widgets(doc):
        if not field:
            continue
        entry = found.setdefault(field, {"name": field, "type": kind, "page": index + 1, "value": "", "options": []})
        value = _inherited(widget, "/V")
        if value is not None:
            entry["value"] = str(value)[1:] if kind in ("checkbox", "radio") and str(value).startswith("/") else str(value)
        if kind == "choice":
            choices = _inherited(widget, "/Opt") or []
            entry["options"] = [str(c[0] if isinstance(c, list) else c) for c in choices]
        if kind in ("checkbox", "radio"):
            entry["options"] += [s for s in _on_states(widget) if s not in entry["options"]]
    return list(found.values())


def blanks(path: str, name: str) -> list:
    """Places that look meant to be written in: ______ runs and small empty squares. Fractions of the visible page."""
    import os
    import tempfile

    import pdfplumber

    from backend.docmatic.layout import plain_copy

    found: list = []
    with tempfile.TemporaryDirectory() as folder:
        flat = plain_copy(path, name, folder)
        with pdfplumber.open(flat) as pdf:
            for index, page in enumerate(pdf.pages[:50]):
                w, h = page.width, page.height
                for word in page.extract_words(x_tolerance=1.5):
                    for run in re.finditer(r"_{4,}", word["text"]):
                        k = (word["x1"] - word["x0"]) / len(word["text"])
                        x0, x1 = word["x0"] + run.start() * k, word["x0"] + run.end() * k
                        top = word["bottom"] - 16
                        found.append({"page": index + 1, "type": "text", "x": x0 / w, "y": top / h,
                                      "w": (x1 - x0) / w, "h": 16 / h})
                for box in page.rects:
                    if 6 <= box["width"] <= 18 and abs(box["width"] - box["height"]) <= 1.5:
                        found.append({"page": index + 1, "type": "checkbox", "x": box["x0"] / w, "y": box["top"] / h,
                                      "w": box["width"] / w, "h": box["height"] / h})
        os.unlink(flat)
    return found[:300]


# ── Filling ──────────────────────────────────────────────────────────────────


def _draw_value(sheet, kind, value, box) -> None:
    x, y, w, h, multiline = box
    if kind in ("checkbox", "radio"):
        sheet.set_draw_color(0, 0, 0)
        sheet.set_line_width(max(1, min(w, h) * 0.12))
        if kind == "radio":
            sheet.set_fill_color(0, 0, 0)
            sheet.ellipse(x + w * 0.25, y + h * 0.25, w * 0.5, h * 0.5, style="F")
        else:
            sheet.polyline([(x + w * 0.18, y + h * 0.55), (x + w * 0.42, y + h * 0.8), (x + w * 0.85, y + h * 0.2)])
        return
    size = 11.0 if multiline else max(5.0, min(12.0, h * 0.68))
    sheet.set_font("body", "", size)
    sheet.set_text_color(0, 0, 0)
    if multiline:
        sheet.set_xy(x + 2, y + 2)
        sheet.multi_cell(w - 4, size * 1.2, value, new_x="LMARGIN", new_y="NEXT", max_line_height=size * 1.2)
        return
    while size > 4 and text_width(sheet, value) > w - 4:
        size -= 0.5
        sheet.set_font("body", "", size)
    put_text(sheet, x + 2, y + h / 2 + size * 0.35, value)


def _flatten_with_values(writer, values: dict) -> int:
    """Draw every field's value into the page and drop the boxes, so any language shows the same everywhere."""
    used = 0
    for index, page in enumerate(writer.pages):
        _, _, pw, ph = upright(page) if page.rotation % 360 == 0 else (0, 0, 0, 0)
        refs = page.get("/Annots") or []
        keep, drawings = ArrayObject(), []
        for ref in refs:
            widget = ref.get_object()
            if widget.get("/Subtype") != "/Widget":
                keep.append(ref)
                continue
            drawings.append(widget)
        if not drawings:
            continue
        box = page.cropbox
        left, bottom, pw, ph = float(box.left), float(box.bottom), float(box.width), float(box.height)
        sheet, drew = pdf_canvas(pw, ph), False
        for widget in drawings:
            field = _full_name(widget)
            kind_flags = int(_inherited(widget, "/Ff") or 0)
            kind = str(_inherited(widget, "/FT") or "")
            raw = values.get(field, _inherited(widget, "/V"))
            r = [float(v) for v in widget["/Rect"]]
            place = (min(r[0], r[2]) - left, bottom + ph - max(r[1], r[3]), abs(r[2] - r[0]), abs(r[3] - r[1]),
                     bool(kind == "/Tx" and kind_flags & MULTILINE))
            if int(widget.get("/F", 0)) & 2 or raw is None:          # hidden, or nothing in it
                continue
            text = str(raw)
            if kind == "/Btn":
                if kind_flags & PUSH:
                    continue
                state = text[1:] if text.startswith("/") else text
                if state in ("", "Off", "False", "false"):
                    continue
                shape = "radio" if kind_flags & RADIO else "checkbox"
                if shape == "radio" and _on_states(widget) and state not in _on_states(widget):
                    continue
                _draw_value(sheet, shape, "", place)
                drew = True
            elif text:
                _draw_value(sheet, "text", text, place)
                drew = True
            used += field in values
        page[NameObject("/Annots")] = keep
        if drew:
            stamp(page, bytes(sheet.output()))
    if "/AcroForm" in writer.root_object:
        del writer.root_object["/AcroForm"]
    return used


def _fill_live(writer, values: dict) -> None:
    for index, page in enumerate(writer.pages):
        here: dict = {}
        for _, widget, field, kind in widgets(writer):
            if field not in values:
                continue
            value = values[field]
            if kind == "checkbox":
                on = (_on_states(widget) or ["Yes"])[0]
                here[field] = NameObject("/" + on) if value not in (False, "", "Off", None) else NameObject("/Off")
            elif kind == "radio":
                here[field] = NameObject("/" + str(value or "Off"))
            else:
                here[field] = str(value)
        break
    if here:
        writer.update_page_form_field_values(None, here, auto_regenerate=False)
    writer.set_need_appearances_writer(True)


# ── Making fields ────────────────────────────────────────────────────────────


def _box_look(writer, width: float, height: float, ticked: bool):
    stream = StreamObject()
    mark = (f"q 1.4 w 0 G {width * .2:.2f} {height * .5:.2f} m {width * .42:.2f} {height * .22:.2f} l "
            f"{width * .82:.2f} {height * .8:.2f} l S Q") if ticked else ""
    stream.set_data(mark.encode("ascii"))
    stream.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                   NameObject("/BBox"): RectangleObject((0, 0, width, height))})
    return writer._add_object(stream)


def add_fields(writer, new: list) -> None:
    root = writer.root_object
    if "/AcroForm" not in root:
        root[NameObject("/AcroForm")] = writer._add_object(DictionaryObject({NameObject("/Fields"): ArrayObject()}))
    form = root["/AcroForm"]
    if "/Fields" not in form:
        form[NameObject("/Fields")] = ArrayObject()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")}))
    resources = form.get("/DR") or DictionaryObject()
    fonts = resources.get("/Font") or DictionaryObject()
    fonts[NameObject("/Helv")] = font
    resources[NameObject("/Font")] = fonts
    form[NameObject("/DR")] = resources
    form[NameObject("/DA")] = TextStringObject("/Helv 0 Tf 0 g")
    taken = {str(f.get_object().get("/T", "")) for f in form["/Fields"]}
    total = len(writer.pages)
    for n, spec in enumerate(new[:500], 1):
        page = writer.pages[int(number(spec.get("page"), 1, 1, total)) - 1]
        left, bottom, w, h = upright(page)
        x, y = number(spec.get("x"), 0, 0, 1), number(spec.get("y"), 0, 0, 1)
        bw, bh = number(spec.get("w"), 0.2, 0.01, 1 - x), number(spec.get("h"), 0.03, 0.008, 1 - y)
        rect = (left + x * w, bottom + (1 - y - bh) * h, left + (x + bw) * w, bottom + (1 - y) * h)
        kind = spec.get("type") if spec.get("type") in ("text", "multiline", "checkbox", "dropdown", "list") else "text"
        name = re.sub(r"[.\x00-\x1f]", " ", str(spec.get("name") or "")).strip()[:80] or f"Field {n}"
        base, extra = name, 1
        while name in taken:
            extra += 1
            name = f"{base} {extra}"
        taken.add(name)
        field = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/T"): TextStringObject(name), NameObject("/F"): NumberObject(4),
            NameObject("/Rect"): ArrayObject([FloatObject(round(v, 2)) for v in rect]),
            NameObject("/MK"): DictionaryObject({NameObject("/BC"): ArrayObject([FloatObject(0.4)] * 3)}),
            NameObject("/P"): page.indirect_reference,
        })
        if kind == "checkbox":
            bw_pt, bh_pt = rect[2] - rect[0], rect[3] - rect[1]
            field.update({NameObject("/FT"): NameObject("/Btn"), NameObject("/V"): NameObject("/Off"),
                          NameObject("/AS"): NameObject("/Off"),
                          NameObject("/AP"): DictionaryObject({NameObject("/N"): DictionaryObject({
                              NameObject("/Yes"): _box_look(writer, bw_pt, bh_pt, True),
                              NameObject("/Off"): _box_look(writer, bw_pt, bh_pt, False)})})})
        elif kind in ("dropdown", "list"):
            options = [str(o).strip()[:120] for o in (spec.get("options") or []) if str(o).strip()][:200]
            if not options:
                raise Problem(f"Type the choices for “{name}”.")
            field.update({NameObject("/FT"): NameObject("/Ch"), NameObject("/Ff"): NumberObject((1 << 17) if kind == "dropdown" else 0),
                          NameObject("/Opt"): ArrayObject([TextStringObject(o) for o in options]),
                          NameObject("/DA"): TextStringObject("/Helv 10 Tf 0 g")})
        else:
            field.update({NameObject("/FT"): NameObject("/Tx"),
                          NameObject("/Ff"): NumberObject(MULTILINE if kind == "multiline" else 0),
                          NameObject("/DA"): TextStringObject("/Helv 0 Tf 0 g" if kind != "multiline" else "/Helv 10 Tf 0 g")})
        ref = writer._add_object(field)
        if "/Annots" not in page:
            page[NameObject("/Annots")] = ArrayObject()
        page["/Annots"].append(ref)
        form["/Fields"].append(ref)
    form[NameObject("/NeedAppearances")] = BooleanObject(True)


def forms(inputs, options, extras, out):
    values = options.get("values") or {}
    new = options.get("new") or []
    flatten = bool(options.get("flatten"))
    if not values and not new and not flatten:
        raise Problem("Fill in a field, or add one.")
    for item in inputs:
        writer = writer_from(item["path"], item["name"])
        if new:
            add_fields(writer, new)
        if values and not flatten and any(any(ord(c) > 255 for c in str(v)) for v in values.values()):
            flatten = True
            out.note("Indian-language text was written into the page itself, so that it shows correctly everywhere.")
        if flatten:
            _flatten_with_values(writer, values)
        elif values:
            _fill_live(writer, values)
        write(writer, out.path(item["name"], "pdf"))
