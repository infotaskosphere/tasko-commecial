"""Reads a statement by where things stand on the page, not by the lines the scan reading made of them.

A photographed page is rarely straight: the figures of a line can sit a little higher or lower than its name, and the
reading then puts them on separate lines, or a smudge in last year's column loses this year's figure with it. Here the
words are gathered into rows along the slant of the print, and each figure belongs to the year whose column it stands
in. No web or database code here.
"""
from __future__ import annotations

import re
from statistics import median
from typing import Dict, List, Optional, Tuple

from backend.roc_reader_parse import DASH_RE, Line, Word, amount

_FIGURE = re.compile(r"\d{3}|\d,\d")            # an amount rather than a note number


def _cx(w: Word) -> float:
    return (w.box[0] + w.box[2]) / 2


def _cy(w: Word) -> float:
    return (w.box[1] + w.box[3]) / 2


def _height(words: List[Word]) -> float:
    return max(6.0, median([w.box[3] - w.box[1] for w in words if re.search(r"[A-Za-z0-9]{2}", w.text)] or [24]))


def slant(lines: List[Line], height: float) -> float:
    """How much the print drops for every point to the right, taken from the longer lines as they were read."""
    slopes = []
    for line in lines:
        words = [w for w in line.words if re.search(r"[A-Za-z0-9]{2}", w.text)]
        if len(words) < 3 or _cx(words[-1]) - _cx(words[0]) < 10 * height:
            continue
        xs, ys = [_cx(w) for w in words], [_cy(w) for w in words]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        spread = sum((x - mx) ** 2 for x in xs)
        if spread:
            slopes.append(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / spread)
    value = median(slopes) if slopes else 0.0
    return value if abs(value) < 0.1 else 0.0


def rows(lines: List[Line], tilt: Optional[float] = None) -> Tuple[List[Line], float]:
    """The page's words as rows across the whole width, top to bottom, and the slant used."""
    words = [w for line in lines for w in line.words]
    if not words:
        return [], 0.0
    height = _height(words)
    tilt = slant(lines, height) if tilt is None else tilt
    level = lambda w: _cy(w) - tilt * _cx(w)
    out: List[List[Word]] = []
    mean = 0.0
    for w in sorted(words, key=level):
        if out and level(w) - mean <= 0.65 * height:
            out[-1].append(w)
            mean += (level(w) - mean) / len(out[-1])
        else:
            out.append([w])
            mean = level(w)
    number = lines[0].page
    return [Line(number, sorted(row, key=lambda w: w.box[0])) for row in out], tilt


def columns(page_rows: List[Line], tilt: float, count: int) -> Tuple[List[float], float]:
    """The right edges of the year columns (this year first) and how far from an edge a figure may end."""
    words = [w for row in page_rows for w in row.words]
    if not words:
        return [], 0.0
    height = _height(words)
    edge = lambda w: w.box[2] + tilt * _cy(w)
    widest = max(edge(w) for w in words)
    ends = sorted(edge(w) for w in words if _FIGURE.search(w.text) and amount(w.text) is not None and edge(w) > 0.45 * widest)
    groups: List[List[float]] = []
    for x in ends:
        if groups and x - groups[-1][-1] <= 1.6 * height:
            groups[-1].append(x)
        else:
            groups.append([x])
    if not groups:
        return [], 0.0
    enough = max(2, 0.3 * max(map(len, groups)))
    edges = [median(g) for g in groups if len(g) >= enough][-count:]
    if len(edges) < count:
        return [], 0.0
    gap = edges[1] - edges[0] if count == 2 else 12 * height
    return edges, max(height, min(0.45 * gap, 4 * height))


def slant_of_figures(lines: List[Line], count: int) -> Optional[float]:
    """The slant as the two year columns show it: this year's figure and last year's belong to one line. A page
    photographed at an angle often slants more on its right-hand side than its headings and names do."""
    if count != 2:
        return None
    page_rows, tilt = rows(lines)
    edges, reach = columns(page_rows, tilt, count)
    if not edges:
        return None
    words = [w for row in page_rows for w in row.words]
    height = _height(words)
    stands = lambda x: [w for w in words if _FIGURE.search(w.text) and amount(w.text.strip("|")) is not None
                        and abs(w.box[2] + tilt * _cy(w) - x) <= reach]
    this_year, last_year = stands(edges[0]), stands(edges[1])
    slopes = []
    for w in this_year:
        level = lambda other: abs(_cy(other) - _cy(w) - tilt * (_cx(other) - _cx(w)))
        mate = min(last_year, key=level, default=None)
        if mate is not None and level(mate) <= 0.8 * height and _cx(mate) - _cx(w) > 3 * height:
            slopes.append((_cy(mate) - _cy(w)) / (_cx(mate) - _cx(w)))
    value = median(slopes) if len(slopes) >= 3 else None
    return value if value is not None and abs(value) < 0.1 else None


def statement_readings(lines: List[Line], count: int) -> List[list]:
    """The page gathered into rows along each slant worth trying."""
    words = [w for line in lines for w in line.words]
    if not words:
        return []
    by_names = slant(lines, _height(words))
    by_figures = slant_of_figures(lines, count)
    tilts = [by_names]
    if by_figures is not None and abs(by_figures - by_names) > 0.004:
        tilts += [by_figures, (by_names + by_figures) / 2]
    found = []
    for tilt in tilts:
        found.append(statement_rows(lines, count, tilt))
        carried = statement_rows(lines, count, tilt, carry=True)
        if carried != found[-1]:
            found.append(carried)
    return found


def statement_rows(lines: List[Line], count: int,
                   tilt: Optional[float] = None, carry: bool = False) -> List[Tuple[str, Dict[str, Optional[Tuple[float, float]]], Line]]:
    """(label, {"current": (amount, confidence) or None, "previous": ...}, the row) for every row with a figure.
    `carry`: a name printed a little above its figures gets the figures of the unnamed line under it."""
    page_rows, tilt = rows(lines, tilt)
    edges, reach = columns(page_rows, tilt, count)
    if not edges:
        return []
    edge = lambda w: w.box[2] + tilt * _cy(w)
    out = []
    waiting = ""                  # a name whose own line shows no figure
    for row in page_rows:
        cells: Dict[str, Optional[Tuple[float, float]]] = {"current": None, "previous": None}
        for year, x in zip(("current", "previous"), edges):
            for w in row.words:
                text = w.text.strip("|")
                value = amount(text)
                if value is not None and abs(edge(w) - x) <= reach and (
                        _FIGURE.search(text) or DASH_RE.match(text) or "." in text or len(text) <= 3):
                    cells[year] = (value, w.conf)
        label = " ".join(w.text for w in row.words if edge(w) < edges[0] - reach)
        label = re.sub(r"^[^A-Za-z(]+", "", label).strip(" |:-_~=")
        label = re.sub(r"^(?:\(\w{1,3}\)|[IVX]+\.|[A-Z]\))\s*", "", label)
        label = re.sub(r"[\s|_~=:\-]+\d{1,2}(?:\.\d)?[\s|_~=:\-]*$", "", label).strip(" |:-_~=")     # the note number
        nothing = not any(cell and cell[0] for cell in cells.values())
        if carry:
            if nothing and re.search(r"[A-Za-z]{4}", label):
                waiting = label
                continue
            if waiting and not re.search(r"[A-Za-z]{3}", label):
                label = waiting
            waiting = ""
        if cells["current"] is None and cells["previous"] is None:
            continue
        out.append((label, cells, row))
    return out
