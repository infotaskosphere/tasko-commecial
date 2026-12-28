"""Sets a form out from a measured sheet: every printed word, ruled line, option button and tick at its own position.

A sheet (backend/eform_specs/*.json) holds, for each page of an MCA form, the printed wording of the form, its ruled
lines, and named places for the answers. Positions are in points from the top left of a Letter page, as measured on the
form. `render` turns that into the same editable tables the other drafts use. It holds no company's particulars.

A list in a form (meetings, directors) is a `repeat`: the rows drawn on the sheet are replaced by as many as there are,
and everything below moves down; a page that then runs over is carried to the next one.
"""
from __future__ import annotations

import html
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.roc_eform import C, grid, page

LEFT_MARGIN, TEXT_WIDTH, TOP_MARGIN = 20.0, 572.0, 21.0      # the "eform" page set-up
BOTTOM = 771.0
SNAP = 1.3                                                    # positions closer than this are the same line
LEADING = {True: 10.43, False: 10.43}                         # one line of 10 pt text, set single


def _x(x: float) -> float:
    """A position across the page, in the units `grid` takes (its 33…576 is spread over the text width)."""
    return 33.0 + (x - LEFT_MARGIN) * 543.0 / TEXT_WIDTH


def _around(p: Dict[str, Any], x: float, y: float, to: float = 0) -> Optional[Tuple[float, float, float, float]]:
    """The ruled rectangle round words starting at a point (left, top, right, bottom), if they are inside one.
    `to`: where they end, so that a small box drawn under them in the same cell is seen as their floor."""
    end = max(x + 1, to - 1)
    left = [v[0] for v in p["V"] if v[0] <= x + .6 and v[1] - .5 <= y <= v[2] + .5]
    right = [v[0] for v in p["V"] if v[0] > x + .6 and v[1] - .5 <= y <= v[2] + .5]
    top = [h[0] for h in p["H"] if h[0] <= y + .6 and h[1] - .5 <= x + 1 <= h[2] + .5]
    under = [h[0] for h in p["H"] if h[0] > y + .6 and h[1] < end and h[2] > x + 1]
    if not (left and right and top and under):
        return None
    box = (max(left), max(top), min(right), min(under))

    def walled(at: float) -> bool:                  # the upright reaches the whole height, not just past the words
        reach = box[1]
        for s, e in sorted((v[1], v[2]) for v in p["V"] if abs(v[0] - at) < .6):
            if s <= reach + SNAP and e > reach:
                reach = e
        return reach >= box[3] - SNAP
    return box if box[3] - box[1] < 420 and walled(box[0]) and walled(box[2]) else None


def _wrapped(text: str, width: float) -> int:
    """How many lines of 10 pt the words take in a box this wide."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from backend.form_table import form_face
    face, lines, used = form_face(False, False), 1, 0.0
    for word in html.unescape(re.sub(r"<[^>]+>", "", text)).split():
        need = stringWidth(word, face, 10)
        if used and used + 2.3 + need > width:
            lines, used = lines + 1, need
        else:
            used += (2.3 if used else 0.0) + need
        while used > width > 20:                                # one word longer than the box is broken across lines
            lines, used = lines + 1, used - width
    return lines


def _named(slot: str, row: int) -> str:
    name, _, field = slot.partition(".")
    return f"{name}{row}.{field}"


def _shift(p: Dict[str, Any], repeat: Dict[str, Any], count: int, value: Callable[[str], str]) -> Dict[str, Any]:
    """The page with a list's rows made `count` long. `repeat`: {"y": top of the first row, "h": one row's height,
    "rows": rows drawn on the sheet}. An answer place in the first row, named "n.field", becomes "n0.field", "n1.field"…
    A row whose words need more lines than the form's row holds is made taller."""
    y0, h, drawn = repeat["y"], repeat["h"], repeat["rows"]
    y1 = y0 + h * drawn
    first = lambda y: y0 - .7 <= y < y0 + h - .7
    places = [(r, _around(p, r["x"], r["y"] + 3)) for r in p["runs"] if r.get("slot") and first(r["y"])]
    heights = [max([h] + [r["y"] - y0 + 10.43 * _wrapped(value(_named(r["slot"], i)), box[2] - box[0] - 4) + 1.5
                          for r, box in places if box]) for i in range(count)]
    tops = [sum(heights[:i]) for i in range(count)]
    delta = sum(heights) - h * drawn
    out: Dict[str, Any] = {"H": [], "V": [], "runs": [], "marks": []}
    for y, a, b, w in p["H"]:
        if y < y0 + .7:
            out["H"].append([y, a, b, w])
        elif y > y1 + .7:
            out["H"].append([y + delta, a, b, w])
    under = [r for r in p["H"] if y0 + h - .7 <= r[0] <= y0 + h + .7]
    for i in range(count):
        out["H"] += [[y0 + tops[i] + heights[i], a, b, w] for _y, a, b, w in under]
    for x, a, b, w in p["V"]:
        if b <= y0 + .7:
            out["V"].append([x, a, b, w])
        elif a >= y1 - .7:
            out["V"].append([x, a + delta, b + delta, w])
        elif a <= y0 + .7 and b >= y1 - .7:                     # runs through the list
            out["V"].append([x, a, b + delta, w])
        elif first(a):
            out["V"] += [[x, a + tops[i], b + tops[i] + (heights[i] - h if b >= y0 + h - .7 else 0), w] for i in range(count)]
    for group in ("runs", "marks"):
        for item in p[group]:
            y = item["y"]
            if y < y0 - .7:
                out[group].append(item)
            elif y >= y1 - .7:
                out[group].append({**item, "y": y + delta})
            elif first(y):
                for i in range(count):
                    copy = {**item, "y": y + tops[i]}
                    if copy.get("slot"):
                        copy["slot"] = _named(copy["slot"], i)
                    out[group].append(copy)
    return out


def _cells(p: Dict[str, Any], value: Callable[[str], str]) -> List[Dict[str, Any]]:
    """What goes on the page, each piece with the rectangle it is set in."""
    boxes: Dict[Tuple[float, float, float, float], List[Dict[str, Any]]] = {}
    free: List[Dict[str, Any]] = []
    for run in p["runs"]:
        text = value(run["slot"]) if run.get("slot") else run["t"]
        if not text:
            continue
        item = {**run, "text": text}
        rect = _around(p, run["x"], run["y"] + 3, run.get("x1", 0) if not run.get("slot") else 0)
        (boxes.setdefault(rect, []) if rect else free).append(item)
    out = [{"rect": rect, "items": items} for rect, items in boxes.items()]
    for item in free:
        x, y = item["x"], item["y"]
        stops = [r["x"] for r in p["runs"] if r is not item and r["x"] > x + 2 and abs(r["y"] - y) < 9]
        stops += [v[0] for v in p["V"] if v[0] > x + 2 and v[1] < y + 8 and v[2] > y]
        stops += [m["x"] for m in p["marks"] if m["x"] > x + 2 and abs(m["y"] - y) < 9]
        right = min(stops + [590.0])
        under = [h[0] for h in p["H"] if y + 2 < h[0] < y + 11 and h[1] < right and h[2] > x]
        out.append({"rect": (x, y - 2.5, right, min(under + [y + 9.6])), "items": [item]})
    for mark in p["marks"]:
        picture = value(mark["slot"]) if mark.get("slot") else mark["t"]
        if picture:
            out.append({"rect": (mark["x"], mark["y"], mark["x"] + mark["d"] + .8, mark["y"] + mark["d"]), "mark": picture})
    return out


def _pt(v: float) -> str:
    return f"{round(v, 1):g}pt" if v > .05 else "0"


def _paragraph(text: str, item: Dict[str, Any], indent: float, above: float, align: str, leading: float) -> str:
    size = item.get("s", 10)
    if item.get("b"):
        text = f"<b>{text}</b>"
    if item.get("i"):
        text = f"<i>{text}</i>"
    if size != 10:
        text = f'<span style="font-size:{size:g}pt">{text}</span>'
    margin = f"{_pt(above)} 0 0 {_pt(indent)}" if above > .05 or indent > .05 else "0"
    style = f"margin:{margin};line-height:{round(leading * 1.15 / (size * 1.2), 3):g}"
    if align != "left":
        style += f";text-align:{align}"
    return f'<p style="{style}">{text}</p>'


def _content(cell: Dict[str, Any]) -> C:
    """One rectangle's words, each line at its own height and indent."""
    left, top, right, bottom = cell["rect"]
    if "mark" in cell:                     # an option button, as wide as the form's own
        size = f'{(right - left - .8) / 1.2:.2f}pt'
        return C(f'<p style="margin:0;line-height:0.8"><span style="font-size:{size}">{cell["mark"]}</span></p>', pad="0")
    lines: List[List[Dict[str, Any]]] = []
    for item in sorted(cell["items"], key=lambda r: (r["y"], r["x"])):
        if lines and abs(lines[-1][0]["y"] - item["y"]) < 3:
            lines[-1].append(item)
        else:
            lines.append([item])
    start = min(min(r["x"] for r in line) for line in lines) - left
    start = max(0.0, start)
    out, at = [], None
    pad_top = max(0.0, lines[0][0]["y"] - top - 2.5)
    for n, line in enumerate(lines):
        line.sort(key=lambda r: r["x"])
        head = line[0]
        size = head.get("s", 10)
        gap = lines[n + 1][0]["y"] - head["y"] if n + 1 < len(lines) else 0
        leading = min(gap, size * 1.3) if gap else size * 1.043
        above = 0.0 if at is None else max(0.0, head["y"] - 2.5 - at)
        words = head["text"]
        for before, item in zip(line, line[1:]):          # further words on the same line, at about their own place
            spaces = max(1, int(round((item["x"] - before.get("x1", before["x"] + 20)) / 2.26)))
            words += "&nbsp;" * spaces + item["text"]
        centred = head.get("c") and len(line) == 1
        indent = 0.0 if centred else max(0.0, head["x"] - left - start)
        out.append(_paragraph(words, head, indent, above, "center" if centred else "left", leading))
        at = head["y"] - 2.5 + leading
    wanted = pad_top + (at - (lines[0][0]["y"] - 2.5))
    if wanted > bottom - top:
        pad_top = max(0.0, pad_top - (wanted - (bottom - top)))
    centred = all(line[0].get("c") and len(line) == 1 for line in lines)
    body = "".join(out)
    return C(body, pad=f"{_pt(pad_top)} {'0' if centred else '1pt'} 0 {'0' if centred else _pt(start)}")


def _snapper(values: Sequence[float]) -> Callable[[float], float]:
    marks: List[float] = []
    for v in sorted(values):
        if not marks or v - marks[-1] > SNAP:
            marks.append(v)

    def snap(v: float) -> float:
        return min(marks, key=lambda m: abs(m - v))
    return snap


def _covered(rules: Sequence[Tuple[float, float, float, float]], at: float, a: float, b: float) -> float:
    """The weight of the line along this side of a cell, 0 when there is none."""
    spans = sorted((s, e, w) for pos, s, e, w in rules if abs(pos - at) < .05)
    reach = a
    for s, e, _w in spans:
        if s <= reach + SNAP and e > reach:
            reach = e
    if reach < b - SNAP:
        return 0.0
    over = [w for s, e, w in spans if min(e, b) - max(s, a) > (b - a) / 2]      # a heavy line may lie on a thin one
    return max(over or [w for s, e, w in spans if min(e, b) > max(s, a)], default=0.0)      # none there: no line


def _band(cells: List[Dict[str, Any]], H: List, V: List, top: float, bottom: float) -> str:
    """One stretch of the page as a table."""
    xs = sorted({c["rect"][0] for c in cells} | {c["rect"][2] for c in cells} | {v[0] for v in V} |
                {h[1] for h in H} | {h[2] for h in H})
    snap = _snapper(xs)
    xs = sorted({snap(x) for x in xs})
    ys = sorted({top, bottom} | {c["rect"][1] for c in cells} | {c["rect"][3] for c in cells} | {h[0] for h in H} |
                {v[1] for v in V} | {v[2] for v in V})
    at_x = {x: i for i, x in enumerate(xs)}
    at_y = {y: i for i, y in enumerate(ys)}
    taken: Dict[Tuple[int, int], Any] = {}
    for cell in sorted(cells, key=lambda c: (c["rect"][1], c["rect"][0])):
        x0, y0, x1, y1 = cell["rect"]
        c0, c1, r0, r1 = at_x[snap(x0)], at_x[snap(x1)], at_y[y0], at_y[y1]
        c1, r1 = max(c1, c0 + 1), max(r1, r0 + 1)
        # stop short of whatever is already there (a tick or a box may stand in the middle of the stretch)
        c1 = next((c for c in range(c0 + 1, c1) if any((r, c) in taken for r in range(r0, r1))), c1)
        r1 = next((r for r in range(r0 + 1, r1) if any((r, c) in taken for c in range(c0, c1))), r1)
        if any((r, c) in taken for r in range(r0, r1) for c in range(c0, c1)):
            continue
        for r in range(r0, r1):
            for c in range(c0, c1):
                taken[(r, c)] = False
        taken[(r0, c0)] = (cell, r1 - r0, c1 - c0)
    hr = [(y, a if a not in (None,) else 0, b, w) for y, a, b, w in H]
    hr = [(y, snap(a), snap(b), w) for y, a, b, w in H]
    vr = [(snap(x), a, b, w) for x, a, b, w in V]

    def sides(r0: int, r1: int, c0: int, c1: int) -> str:
        found = {"top": _covered(hr, ys[r0], xs[c0], xs[c1]), "bottom": _covered(hr, ys[r1], xs[c0], xs[c1]),
                 "left": _covered(vr, xs[c0], ys[r0], ys[r1]), "right": _covered(vr, xs[c1], ys[r0], ys[r1])}
        return " ".join(f"{k}" if w < 1 else f"{k}:{w:g}" for k, w in found.items() if w)

    rows = []
    for r in range(len(ys) - 1):
        row: List[C] = []
        c = 0
        while c < len(xs) - 1:
            here = taken.get((r, c))
            if here is False:
                c += 1
                continue
            if here:
                cell, down, across = here
                made = _content(cell)
                made.rowspan, made.colspan = down, across
                made.border = sides(r, r + down, c, c + across)
                row.append(made)
                c += across
                continue
            end = c + 1
            kind = (bool(_covered(hr, ys[r], xs[c], xs[end])), bool(_covered(hr, ys[r + 1], xs[c], xs[end])))
            while (end < len(xs) - 1 and (r, end) not in taken and not _covered(vr, xs[end], ys[r], ys[r + 1])
                   and (bool(_covered(hr, ys[r], xs[end], xs[end + 1])),
                        bool(_covered(hr, ys[r + 1], xs[end], xs[end + 1]))) == kind):
                end += 1
            row.append(C(pad="0", colspan=end - c, border=sides(r, r + 1, c, end)))
            c = end
        rows.append((round(ys[r + 1] - ys[r], 2), row))
    return grid([_x(x) for x in xs], rows, after=0)


def _page(p: Dict[str, Any], value: Callable[[str], str]) -> List[str]:
    cells = _cells(p, value)
    H = [tuple(h) for h in p["H"]]
    heavy = [(y, w) for y, _a, _b, w in H if w > 1.5]

    def end(y: float) -> float:                             # an upright that stops inside a heavy line stops at it
        return next((at for at, w in heavy if abs(y - at) <= w / 2 + .6), y)

    V = [(x, end(a), end(b), w) for x, a, b, w in p["V"]]
    V = [v for v in V if v[2] - v[1] > SNAP]
    snap = _snapper([c["rect"][1] for c in cells] + [c["rect"][3] for c in cells] + [h[0] for h in H] +
                    [v[1] for v in V] + [v[2] for v in V])
    for c in cells:
        x0, y0, x1, y1 = c["rect"]
        y0, y1 = snap(y0), snap(y1)
        c["rect"] = (x0, y0, x1, y1 if y1 > y0 else y0 + 2)
    H = [(snap(y), a, b, w) for y, a, b, w in H]
    V = [(x, snap(a), snap(b), w) for x, a, b, w in V]
    spans = sorted([(c["rect"][1], c["rect"][3]) for c in cells] + [(a, b) for _x_, a, b, _w in V] + [(y, y + .1) for y, *_ in H])
    bands: List[List[float]] = []
    for a, b in spans:
        if bands and a <= bands[-1][1] + 1.6:
            bands[-1][1] = max(bands[-1][1], b)
        else:
            bands.append([a, b])
    breaks, lift = {}, 0.0                                  # a list made the page run over: {first band of the next page}
    for i, (a, b) in enumerate(bands):
        if b - lift > BOTTOM and a - lift > 60:
            first = i                                       # its heading (and the line under it) go over with it
            while first and i - first < 2 and first - 1 not in breaks and bands[first - 1][1] - bands[first - 1][0] < 30:
                first -= 1
            lift = bands[first][0] - 30.0
            breaks[first] = lift
    out: List[str] = []
    y, lift = TOP_MARGIN, 0.0
    for i, (a, b) in enumerate(bands):
        if i in breaks:
            out.append(page())
            y, lift = TOP_MARGIN, breaks[i]
        if a - lift - y > .3:
            out.append(grid([33, 576], [(round(a - lift - y, 2), [C(pad="0pt 0pt 0pt 0pt")])], after=0))
        inside = [c for c in cells if a - .1 <= c["rect"][1] and c["rect"][3] <= b + .1]
        out.append(_band(inside, [h for h in H if a - .1 <= h[0] <= b + .2], [v for v in V if a - .1 <= v[1] and v[2] <= b + .1],
                         a, max(b, a + .5)))
        y = b - lift
    return out


def render(sheet: Dict[str, Any], values: Dict[str, str], lists: Optional[Dict[str, int]] = None) -> str:
    """`values` gives the words for each answer place (missing: left empty); `lists` how many rows each list has."""
    out: List[str] = []
    for number, drawn in enumerate(sheet["pages"]):
        if number:
            out.append(page())
        p = drawn
        repeats = sorted((r for r in drawn.get("repeats", [])), key=lambda r: -r["y"])
        for repeat in repeats:                                  # lowest first, so those above stay where they are
            p = _shift(p, repeat, max(1, (lists or {}).get(repeat["list"], 1)), lambda name: values.get(name, ""))
        out += _page(p, lambda name: values.get(name, ""))
    return "".join(out)
