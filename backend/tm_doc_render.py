"""Edited page (HTML from the Trademark Document editor) → Word (.docx) and PDF.

The editor is a Word-style page in the browser; whatever the person formats there (font, size, bold, italic, underline,
colours, shading, borders, alignment, line spacing, lists, indents, tables, page breaks) arrives here as plain HTML.
`parse_html` reads it once into a small neutral structure (`Para`, `Rule`, `PageBreak`, `Table`); `make_docx` and `make_pdf`
write that structure out. Nothing here runs a browser, so the same module works on the server and, later, inside the
desktop software.

Word files keep every font name exactly as chosen (Word shows it if the computer has it). A PDF can only carry fonts the
server has, so each family is mapped to the nearest standard one (Times, Helvetica or Courier) and `fonts_substituted`
tells the caller which names were replaced.
"""
from __future__ import annotations

import io
import re
from copy import copy
from dataclasses import replace, dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape

from bs4 import BeautifulSoup, NavigableString, Tag

from backend import form_table
from backend.form_table import FormTable

MAX_PAGE_HTML = 700_000             # an 18-page government form, box by box
MAX_PAGES = 12
BASE_FONT = "Cambria"
BASE_SIZE = 11.0
DEFAULT_LINE = 1.15

PAPERS = {"A4": (21.0, 29.7), "Letter": (21.59, 27.94), "Legal": (21.59, 35.56)}              # cm, portrait
MARGINS = {"normal": (2.54, 2.54), "moderate": (1.91, 2.54), "narrow": (1.27, 1.27), "wide": (5.08, 2.54),   # (left/right, top/bottom) cm
           "form": (1.217, 0.741), "eform": (0.7056, 0.741)}                                 # the MCA forms (eform: 20 pt)

# ── structure ──────────────────────────────────────────────────────────────────


@dataclass
class RunStyle:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    sup: bool = False
    sub: bool = False
    font: str = ""
    size: float = 0.0          # pt; 0 = the page default
    color: str = ""            # RRGGBB
    bg: str = ""               # RRGGBB (shading behind the text)


@dataclass
class Run:
    text: str = ""
    st: RunStyle = field(default_factory=RunStyle)
    br: bool = False


@dataclass
class Para:
    runs: List[Run] = field(default_factory=list)
    align: str = "left"        # left | center | right | justify
    before: float = 0.0
    after: float = 0.0
    left: float = 0.0
    first: float = 0.0
    line: float = DEFAULT_LINE
    bg: str = ""
    border: bool = False
    marker: str = ""           # list bullet / number, written before the text with a hanging indent
    size: float = 0.0          # size of an empty paragraph
    keep_next: bool = False    # same page as what follows (a heading, part of a signature block)


@dataclass
class Rule:
    keep_next: bool = False


@dataclass
class PageBreak:
    pass


@dataclass
class Cell:
    blocks: List[Any] = field(default_factory=list)
    bg: str = ""               # RRGGBB fill, read only in a table marked data-shade


@dataclass
class Table:
    rows: List[List[Cell]] = field(default_factory=list)
    widths: List[float] = field(default_factory=list)   # share of the page width per column (sums to 1)
    border: bool = False
    head_rows: int = 0         # printed again at the top of each further page
    after: float = 0.0
    keep_next: bool = False
    keep_tail: bool = False    # the last rows go with what follows (a signature block is never left alone)
    line_color: str = ""       # RRGGBB of the grid, in a table marked data-shade ("" = black)


@dataclass
class RunningHead:
    """A letterhead printed at the top of every page of its document. It also starts that document's first page."""
    blocks: List[Any] = field(default_factory=list)


@dataclass
class NewSetup:
    """In one file of several papers: the next one has a page setup of its own (size, margins, frame, numbering)."""
    opt: Any = None


SHORT_TABLE = 9                # rows; a table this short is not split over two pages

# ── value readers ──────────────────────────────────────────────────────────────

NAMED_COLORS = {
    "black": "000000", "white": "FFFFFF", "red": "FF0000", "green": "008000", "blue": "0000FF", "yellow": "FFFF00", "orange": "FFA500",
    "purple": "800080", "gray": "808080", "grey": "808080", "silver": "C0C0C0", "navy": "000080", "maroon": "800000", "teal": "008080",
    "lime": "00FF00", "aqua": "00FFFF", "cyan": "00FFFF", "fuchsia": "FF00FF", "magenta": "FF00FF", "pink": "FFC0CB", "brown": "A52A2A",
}
SIZE_WORDS = {"xx-small": 7.0, "x-small": 8.0, "small": 10.0, "medium": 12.0, "large": 14.0, "x-large": 18.0, "xx-large": 24.0, "xxx-large": 36.0}
FONT_TAG_SIZES = {1: 8.0, 2: 10.0, 3: 12.0, 4: 14.0, 5: 18.0, 6: 24.0, 7: 36.0}
HEADINGS = {"h1": (20.0, True), "h2": (16.0, True), "h3": (14.0, True), "h4": (12.0, True), "h5": (11.0, True), "h6": (10.0, True)}
BLOCK_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "ul", "ol", "li", "table", "hr", "pre", "section", "article"}


def parse_style(value: Optional[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in (value or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def read_color(v: str) -> str:
    v = (v or "").strip().lower()
    if not v or v in ("transparent", "inherit", "initial", "none", "currentcolor"):
        return ""
    if v in NAMED_COLORS:
        return NAMED_COLORS[v]
    m = re.fullmatch(r"#([0-9a-f]{3})", v)
    if m:
        return "".join(c * 2 for c in m.group(1)).upper()
    m = re.fullmatch(r"#([0-9a-f]{6})", v)
    if m:
        return m.group(1).upper()
    m = re.fullmatch(r"rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)(?:[ ,/]+([\d.]+%?))?\s*\)", v)
    if m:
        alpha = m.group(4)
        if alpha is not None and float(alpha.rstrip("%")) / (100 if alpha.endswith("%") else 1) == 0:
            return ""
        r, g, b = (max(0, min(255, int(m.group(i)))) for i in (1, 2, 3))
        return f"{r:02X}{g:02X}{b:02X}"
    return ""


def read_length(v: str, base: float = BASE_SIZE) -> Optional[float]:
    """A CSS length in points (None when it cannot be read)."""
    v = (v or "").strip().lower()
    if not v:
        return None
    if v in SIZE_WORDS:
        return SIZE_WORDS[v]
    m = re.fullmatch(r"(-?[\d.]+)\s*(pt|px|em|rem|%|cm|mm|in|pc)?", v)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2) or "px"
    return {"pt": n, "px": n * 0.75, "em": n * base, "rem": n * BASE_SIZE, "%": n * base / 100.0,
            "cm": n * 28.3465, "mm": n * 2.83465, "in": n * 72.0, "pc": n * 12.0}[unit]


def read_background(v: str) -> str:
    """background / background-color: the whole value (it may be rgb(1, 2, 3)), else the first word of a shorthand."""
    v = (v or "").strip()
    return read_color(v) or read_color(v.split()[0] if v.split() else "")


def first_family(v: str) -> str:
    fam = (v or "").split(",")[0].strip().strip("'\"").strip()
    return "" if fam.lower() in ("inherit", "initial") else fam[:60]


def read_box(v: str) -> Tuple[float, float, float, float]:
    """margin / padding shorthand → (top, right, bottom, left) in points."""
    parts = [read_length(x) or 0.0 for x in (v or "").split()[:4]]
    if len(parts) == 1:
        parts = parts * 4
    elif len(parts) == 2:
        parts = [parts[0], parts[1], parts[0], parts[1]]
    elif len(parts) == 3:
        parts = [parts[0], parts[1], parts[2], parts[1]]
    return tuple(parts) if len(parts) == 4 else (0.0, 0.0, 0.0, 0.0)


# ── HTML → structure ───────────────────────────────────────────────────────────

def _apply_inline(st: RunStyle, tag: Tag) -> RunStyle:
    n = copy(st)
    name = tag.name
    if name in ("b", "strong"):
        n.bold = True
    elif name in ("i", "em", "cite", "dfn"):
        n.italic = True
    elif name in ("u", "ins"):
        n.underline = True
    elif name in ("s", "strike", "del"):
        n.strike = True
    elif name == "sup":
        n.sup, n.sub = True, False
    elif name == "sub":
        n.sub, n.sup = True, False
    elif name == "mark":
        n.bg = n.bg or "FFFF00"
    elif name == "font":
        if tag.get("face"):
            n.font = first_family(tag["face"])
        if tag.get("color"):
            n.color = read_color(tag["color"]) or n.color
        if str(tag.get("size", "")).strip().isdigit():
            n.size = FONT_TAG_SIZES.get(int(tag["size"]), n.size)
    css = parse_style(tag.get("style"))
    if css:
        if "font-family" in css:
            n.font = first_family(css["font-family"]) or n.font
        if "font-size" in css:
            n.size = read_length(css["font-size"], n.size or BASE_SIZE) or n.size
        if "color" in css:
            n.color = read_color(css["color"]) or n.color
        for key in ("background-color", "background"):
            if key in css and css[key].strip():
                val = css[key].strip().lower()
                n.bg = "" if val in ("transparent", "none") else (read_background(val) or n.bg)
        w = css.get("font-weight", "").lower()
        if w:
            n.bold = w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600)
        if "font-style" in css:
            n.italic = css["font-style"].lower() in ("italic", "oblique")
        deco = css.get("text-decoration", css.get("text-decoration-line", "")).lower()
        if deco:
            n.underline = "underline" in deco or (n.underline and "none" not in deco)
            n.strike = "line-through" in deco or (n.strike and "none" not in deco)
        va = css.get("vertical-align", "").lower()
        if va in ("super", "sup"):
            n.sup, n.sub = True, False
        elif va == "sub":
            n.sub, n.sup = True, False
    return n


def _clean_text(s: str) -> str:
    return re.sub(r"[ \t\r\n\f]+", " ", s)      # a non-breaking space stays as it is until _trim


def _inline_runs(parent: Tag, st: RunStyle, out: List[Run]) -> None:
    for ch in parent.children:
        if isinstance(ch, NavigableString):
            if type(ch).__name__ in ("Comment", "Doctype", "CData", "ProcessingInstruction", "Declaration"):
                continue
            t = _clean_text(str(ch))
            if t:
                out.append(Run(t, st))
        elif isinstance(ch, Tag):
            if ch.name in ("script", "style", "head", "title"):
                continue
            if ch.name == "br":
                out.append(Run("", st, br=True))
            elif ch.name in BLOCK_TAGS:
                continue
            else:
                _inline_runs(ch, _apply_inline(st, ch), out)


def _trim(runs: List[Run]) -> List[Run]:
    """Drop the line break contentEditable leaves at the end of a paragraph and the spaces at its two ends."""
    if runs and runs[-1].br:
        runs = runs[:-1]
    while runs and not runs[0].br and runs[0].text.strip() == "":
        runs = runs[1:]
    while runs and not runs[-1].br and runs[-1].text.strip() == "":
        runs = runs[:-1]
    if runs and not runs[0].br:
        runs[0] = Run(runs[0].text.lstrip(" "), runs[0].st)
    if runs and not runs[-1].br:
        runs[-1] = Run(runs[-1].text.rstrip(" "), runs[-1].st)
    # spaces written as &nbsp; are an indent someone typed, so they outlive the trimming above
    return [r if r.br else Run(r.text.replace("\xa0", " "), r.st) for r in runs]


def _has_block_child(tag: Tag) -> bool:
    return any(isinstance(c, Tag) and c.name in BLOCK_TAGS for c in tag.children)


@dataclass
class Ctx:
    align: str = ""
    left: float = 0.0
    st: RunStyle = field(default_factory=RunStyle)
    list_depth: int = 0


def _para_from(tag: Tag, ctx: Ctx, marker: str = "", extra_left: float = 0.0, first: float = 0.0) -> Para:
    css = parse_style(tag.get("style"))
    st = _apply_inline(ctx.st, tag)
    if tag.name in HEADINGS:
        size, bold = HEADINGS[tag.name]
        st.size = st.size or size
        st.bold = st.bold or bold
    runs: List[Run] = []
    _inline_runs(tag, st, runs)
    runs = _trim(runs)
    align = css.get("text-align", "").lower() or tag.get("align", "").lower() or ctx.align or "left"
    align = {"justify": "justify", "center": "center", "right": "right", "end": "right"}.get(align, "left")
    before = after = 0.0
    left = ctx.left + extra_left
    if "margin" in css:
        t, _r, b, l = read_box(css["margin"])
        before, after, left = t, b, left + l
    for key, attr in (("margin-top", "before"), ("margin-bottom", "after")):
        if key in css:
            v = read_length(css[key], st.size or BASE_SIZE)
            if v is not None:
                before, after = (v, after) if attr == "before" else (before, v)
    if "margin-left" in css:
        left = ctx.left + extra_left + (read_length(css["margin-left"]) or 0.0)
    if "padding-left" in css:
        left += read_length(css["padding-left"]) or 0.0
    if "text-indent" in css:
        first = read_length(css["text-indent"], st.size or BASE_SIZE) or first
    line = DEFAULT_LINE
    if css.get("line-height"):
        lh = css["line-height"].strip().lower()
        if re.fullmatch(r"[\d.]+", lh):
            line = float(lh)
        elif lh.endswith("%"):
            line = float(lh[:-1]) / 100.0
        elif lh != "normal":
            ln = read_length(lh, st.size or BASE_SIZE)
            if ln:
                line = ln / ((st.size or BASE_SIZE) * 1.17)
        line = max(0.8, min(line, 4.0))
    bg = ""
    for key in ("background-color", "background"):
        if key in css:
            bg = read_background(css[key]) or bg
    border = any(css.get(k, "").strip().lower() not in ("", "none", "0") for k in ("border", "border-top", "border-bottom", "border-left", "border-right"))
    keep = "avoid" in (css.get("page-break-after", "").lower(), css.get("break-after", "").lower())
    return Para(runs=runs, align=align, before=before, after=after, left=max(0.0, left), first=first, line=line, bg=bg, border=border,
                marker=marker, size=st.size, keep_next=keep)


def _blocks(parent: Tag, ctx: Ctx, out: List[Any], depth: int = 0) -> None:
    if depth > 40:
        return
    loose: List[Any] = []

    def flush():
        if not loose:
            return
        holder = BeautifulSoup("<p></p>", "html.parser").p
        for n in loose:
            holder.append(copy(n))
        p = _para_from(holder, ctx)
        if p.runs:
            out.append(p)
        loose.clear()

    for ch in parent.children:
        if isinstance(ch, NavigableString):
            if type(ch).__name__ in ("Comment", "Doctype"):
                continue
            if str(ch).strip():
                loose.append(ch)
            continue
        if not isinstance(ch, Tag) or ch.name in ("script", "style", "head", "title"):
            continue
        if ch.name not in BLOCK_TAGS:
            loose.append(ch)
            continue
        flush()
        name = ch.name
        css = parse_style(ch.get("style"))
        if name == "div" and ch.get("data-running-head") and depth == 0:
            head: List[Any] = []
            _blocks(ch, Ctx(align=ctx.align, left=ctx.left, st=ctx.st), head, depth + 1)
            out.append(RunningHead(head))
        elif name == "div" and "avoid" in (css.get("page-break-inside", "").lower(), css.get("break-inside", "").lower()):
            group: List[Any] = []
            _blocks(ch, Ctx(align=css.get("text-align", "").lower() or ctx.align, left=ctx.left, st=_apply_inline(ctx.st, ch)), group, depth + 1)
            for item in group[:-1]:
                if hasattr(item, "keep_next"):
                    item.keep_next = True
            if out and isinstance(out[-1], Table):
                out[-1].keep_tail = True
            out.extend(group)
        elif name == "hr":
            out.append(PageBreak() if ch.get("data-pb") or "pb" in (ch.get("class") or []) else Rule())
        elif name in ("ul", "ol"):
            _list(ch, ctx, out, depth)
        elif name == "table":
            out.append(_table(ch, ctx, depth))
        elif name == "blockquote":
            inner = Ctx(align=ctx.align, left=ctx.left + (read_length(css.get("margin-left", "")) or 30.0), st=ctx.st, list_depth=ctx.list_depth)
            _blocks(ch, inner, out, depth + 1)
        elif name in ("div", "section", "article", "li") and _has_block_child(ch):
            inner = Ctx(align=css.get("text-align", "").lower() or ctx.align, left=ctx.left, st=_apply_inline(ctx.st, ch), list_depth=ctx.list_depth)
            _blocks(ch, inner, out, depth + 1)
        elif name == "div" and ch.get("data-pb"):
            out.append(PageBreak())
        else:
            if name == "pre":
                ch = copy(ch)
            out.append(_para_from(ch, ctx))
    flush()


MARKERS = ["•", "–", "•"]

# The number / bullet styles of the editor's list library (frontend/.../wordEditor/lists.js uses the same ids).
NUMBER_STYLES = {
    "decimal": "{n}.", "tm-paren": "{n})", "tm-both": "({n})",
    "lower-alpha": "{a}.", "lower-latin": "{a}.", "tm-alpha-paren": "{a})", "tm-alpha-both": "({a})",
    "upper-alpha": "{A}.", "upper-latin": "{A}.", "lower-roman": "{r}.", "upper-roman": "{R}.",
}
BULLET_STYLES = {"disc": "•", "circle": "○", "square": "■", "tm-dash": "–", "tm-arrow": "→", "tm-check": "✓"}


def _alpha(n: int) -> str:
    """1 → a, 26 → z, 27 → aa (the way Word and the browser count past z)."""
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(97 + r) + out
    return out or "a"


def _roman(n: int) -> str:
    out = ""
    for value, sym in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out, n = out + sym, n - value
    return out or "i"


def _marker(ordered: bool, style: str, n: int, level: int) -> str:
    """The number or bullet written before an item. The list's own style wins; without one, level 0 is 1. 2. 3. and deeper levels a. b. c."""
    style = (style or "").strip().lower()
    if ordered:
        pattern = NUMBER_STYLES.get(style) or ("{n}." if level == 0 else "{a}.")
        return pattern.format(n=n, a=_alpha(n), A=_alpha(n).upper(), r=_roman(n), R=_roman(n).upper())
    return BULLET_STYLES.get(style) or MARKERS[level % 3]


def _pdf_marker(marker: str) -> str:
    """The standard PDF fonts cannot draw ○ ■ → ✓, so those bullets become the nearest plain sign."""
    swap = {"○": "o", "■": "•", "→": "›", "✓": "+"}
    return _pdf_text("".join(swap.get(c, c) for c in marker))


def _list(tag: Tag, ctx: Ctx, out: List[Any], depth: int) -> None:
    ordered = tag.name == "ol"
    level = ctx.list_depth
    n = int(tag["start"]) if str(tag.get("start", "")).isdigit() else 1
    css = parse_style(tag.get("style"))
    pad = (read_length(css["padding-left"]) if css.get("padding-left") else None) or 36.0
    for li in tag.find_all("li", recursive=False):
        marker = _marker(ordered, css.get("list-style-type") or css.get("list-style", ""), n, level)
        nested = [c for c in li.children if isinstance(c, Tag) and c.name in ("ul", "ol")]
        holder = copy(li)
        for sub in holder.find_all(["ul", "ol"], recursive=False):
            sub.decompose()
        inner = Ctx(align=ctx.align, left=ctx.left + pad + 36.0 * level, st=ctx.st, list_depth=level)
        p = _para_from(holder, inner, marker=marker)
        p.first = -18.0
        out.append(p)
        n += 1
        if li is tag.find_all("li", recursive=False)[-1] and level == 0:
            gap = read_box(css["margin"])[2] if css.get("margin") else (read_length(css.get("margin-bottom", "")) or 0.0)
            p.after += gap
        for sub in nested:
            _list(sub, Ctx(align=ctx.align, left=ctx.left, st=ctx.st, list_depth=level + 1), out, depth + 1)


def _table(tag: Tag, ctx: Ctx, depth: int) -> Table:
    if tag.get("data-form"):
        def cell_blocks(td: Tag) -> List[Any]:
            inner = Ctx(align=parse_style(td.get("style")).get("text-align", "").lower(), st=_apply_inline(RunStyle(), td))
            out: List[Any] = []
            _blocks(td, inner, out, depth + 1)
            return out
        return form_table.parse(tag, parse_style, read_length, read_box, cell_blocks)
    css = parse_style(tag.get("style"))
    border = bool(str(tag.get("border", "")).strip() not in ("", "0")) or css.get("border", "").strip().lower() not in ("", "none", "0")
    if not border:
        first_cell = tag.find(["td", "th"])
        if first_cell is not None:
            cc = parse_style(first_cell.get("style"))
            border = cc.get("border", "").strip().lower() not in ("", "none", "0")
    shaded = bool(tag.get("data-shade"))
    line_color = ""
    if shaded and border:
        line_color = read_color((css.get("border", "").split() or [""])[-1])
    rows: List[List[Cell]] = []
    widths: List[Optional[float]] = []
    for tr in tag.find_all("tr"):
        cells: List[Cell] = []
        for i, td in enumerate(tr.find_all(["td", "th"], recursive=False)):
            blocks: List[Any] = []
            inner = Ctx(align=parse_style(td.get("style")).get("text-align", "").lower(), left=0.0,
                        st=_apply_inline(RunStyle(bold=td.name == "th"), td), list_depth=0)
            _blocks(td, inner, blocks, depth + 1)
            fill = ""
            if shaded:
                own = parse_style(td.get("style"))
                fill = read_background(own.get("background-color") or own.get("background") or "")
            cells.append(Cell(blocks=blocks or [Para()], bg=fill))
            if len(rows) == 0:
                w = parse_style(td.get("style")).get("width", "") or str(td.get("width", ""))
                widths.append(float(w.rstrip("% ")) / 100 if w.strip().endswith("%") and w.rstrip("% ").replace(".", "").isdigit() else None)
        if cells:
            rows.append(cells)
    cols = max((len(r) for r in rows), default=0)
    for r in rows:
        while len(r) < cols:
            r.append(Cell(blocks=[Para()]))
    known = [w for w in widths if w]
    rest = max(0.0, 1.0 - sum(known))
    free = [i for i in range(cols) if i >= len(widths) or not widths[i]]
    share = [(widths[i] if i < len(widths) and widths[i] else (rest / len(free) if free else 1.0 / max(cols, 1))) for i in range(cols)]
    total = sum(share) or 1.0
    head_rows = 0
    for tr in tag.find_all("tr"):
        if tr.parent.name != "thead":
            break
        head_rows += 1
    margin = read_box(css["margin"])[2] if css.get("margin") else (read_length(css.get("margin-bottom", "")) or 0.0)
    return Table(rows=rows, widths=[x / total for x in share], border=border, head_rows=head_rows, after=margin, line_color=line_color)


def parse_html(html: str) -> List[Any]:
    if len(html or "") > MAX_PAGE_HTML:
        raise ValueError("A page is too large to export.")
    soup = BeautifulSoup(html or "", "html.parser")
    root = soup.body or soup
    out: List[Any] = []
    _blocks(root, Ctx(), out)
    for item, following in zip(out, out[1:]):       # "as follows:" stays with what it introduces
        if isinstance(item, Para) and isinstance(following, (Para, Table)) and "".join(r.text for r in item.runs).rstrip().endswith(":"):
            item.keep_next = True
    return _place_head(out)


def _place_head(items: List[Any]) -> List[Any]:
    """Only a letterhead that opens the document repeats, and only up to its closing line: anything typed after it
    (or a letterhead moved further down) stays where it is in the text."""
    start = next((i for i, x in enumerate(items) if not (isinstance(x, Para) and not x.runs)), None)
    flat: List[Any] = []
    head: List[Any] = []
    for i, item in enumerate(items):
        if not isinstance(item, RunningHead):
            flat.append(item)
            continue
        if i != start:
            flat.extend(item.blocks)
            continue
        rule = next((n for n, x in enumerate(item.blocks) if isinstance(x, Rule)), len(item.blocks) - 1)
        head = item.blocks[:rule + 1]
        flat.extend(item.blocks[rule + 1:])
    if not head:
        return flat
    return [RunningHead(head)] + flat[start:]


def parse_pages(pages: List[str], limit: int = 0, setups: Optional[List[Any]] = None) -> List[Any]:
    """Several pages in one flow, a page break between them. With `setups` (one PageOptions per page) each page
    keeps its own page setup in Word."""
    limit = limit or MAX_PAGES
    if len(pages) > limit:
        raise ValueError(f"At most {limit} documents can be exported at once.")
    flow: List[Any] = []
    parsed = [parse_html(html) for html in pages]
    if setups and len(parsed) > 1 and any(o.frame for o in setups):
        flow = []
        for items, setup in zip(parsed, setups):
            flow.append(NewSetup(setup))
            flow.extend(items)
        return flow
    headed = any(items and isinstance(items[0], RunningHead) for items in parsed)
    for i, items in enumerate(parsed):
        if headed:                      # each document starts with its own letterhead, or with none
            if not (items and isinstance(items[0], RunningHead)):
                items = [RunningHead()] + items
        elif i:
            flow.append(PageBreak())
        flow.extend(items)
    while flow and isinstance(flow[-1], PageBreak):
        flow.pop()
    return flow


# ── page options ───────────────────────────────────────────────────────────────

def _point(value: Any, default: Tuple[float, float]) -> Tuple[float, float]:
    try:
        x, y = (float(v) for v in value)
    except (TypeError, ValueError):
        return default
    return (min(max(x, 0.0), 1000.0), min(max(y, 0.0), 1400.0))

@dataclass
class PageOptions:
    paper: str = "A4"
    landscape: bool = False
    margins: str = "normal"
    page_numbers: bool = False
    base_font: str = BASE_FONT
    base_size: float = BASE_SIZE
    frame: bool = False        # a box round every page and "Page N of M" under it (the MCA forms)
    stamp: str = ""            # a line in the top margin of every page, such as that this is a draft
    page_no: Tuple[float, float] = (531.0, 774.8)    # where "Page N of M" starts on a framed form, from the top left
    top_cm: float = 0.0        # set by the server only: room kept for a letterhead stamped on afterwards
    bottom_cm: float = 0.0     # ... and for a footer; 0 = the margin setting

    @classmethod
    def read(cls, raw: Optional[Dict[str, Any]]) -> "PageOptions":
        raw = raw or {}
        paper = raw.get("paper") if raw.get("paper") in PAPERS else "A4"
        margins = raw.get("margins") if raw.get("margins") in MARGINS else "normal"
        try:
            size = float(raw.get("base_size") or BASE_SIZE)
        except (TypeError, ValueError):
            size = BASE_SIZE
        return cls(paper=paper, landscape=bool(raw.get("landscape")), margins=margins, page_numbers=bool(raw.get("page_numbers")),
                   base_font=first_family(str(raw.get("base_font") or "")) or BASE_FONT, base_size=max(8.0, min(size, 24.0)),
                   frame=bool(raw.get("frame")), stamp=" ".join(str(raw.get("stamp") or "").split())[:200],
                   page_no=_point(raw.get("page_no"), (531.0, 774.8)))

    def size_cm(self) -> Tuple[float, float]:
        w, h = PAPERS[self.paper]
        return (h, w) if self.landscape else (w, h)

    def margin_cm(self) -> Tuple[float, float]:
        return MARGINS[self.margins]

    def top_bottom_cm(self) -> Tuple[float, float]:
        both = self.margin_cm()[1]
        return self.top_cm or both, self.bottom_cm or both


# ── Word ───────────────────────────────────────────────────────────────────────

def make_docx(flow: List[Any], opt: PageOptions) -> bytes:
    from docx import Document
    from docx.enum.section import WD_ORIENT, WD_SECTION
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    from backend.docx_layout import keep_rows_with_next, rows_whole, set_widths

    setups = [item.opt for item in flow if isinstance(item, NewSetup)]
    if setups:
        opt = setups[0]
    doc = Document()

    def shape(section, o):
        w, h = o.size_cm()
        mlr, mtb = o.margin_cm()
        if o.landscape != (section.page_width > section.page_height):
            section.orientation = WD_ORIENT.LANDSCAPE if o.landscape else WD_ORIENT.PORTRAIT
        section.page_width, section.page_height = Cm(w), Cm(h)
        section.left_margin = section.right_margin = Cm(mlr)
        top, bottom = o.top_bottom_cm()
        section.top_margin, section.bottom_margin = Cm(top), Cm(bottom)
        return w - 2 * mlr

    sec = doc.sections[0]
    mtb = opt.margin_cm()[1]
    text_width_cm = shape(sec, opt)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = opt.base_font, Pt(opt.base_size)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), opt.base_font)
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.line_spacing = DEFAULT_LINE
    st.paragraph_format.widow_control = True
    ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}

    if opt.frame and not setups:
        _docx_frame(sec, opt)
    if opt.page_numbers and not opt.frame:
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = fp.add_run()
        for kind, text in (("begin", None), (None, " PAGE "), ("end", None)):
            if kind:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), kind)
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = text
            run._r.append(el)

    def shade(el_pr, fill):
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        el_pr.append(shd)

    def write_runs(par, runs, marker="", alone=False):
        if marker:
            r = par.add_run(marker + "\t")
        if in_cell[0]:                            # give each option button a run of its own
            runs = [replace(rn, text=piece) for rn in runs for piece in (re.split("([◉○✓☑☐])", rn.text) if rn.text else [""])
                    if piece or rn.br]
        for rn in runs:
            if rn.br:
                par.add_run().add_break()
                continue
            path = (form_table.radio_image(form_table.RADIOS[rn.text], (rn.st.color or "").lower() == "c00000")
                    if in_cell[0] and rn.text in form_table.RADIOS else "")
            if path:                              # the form's option button goes in as a picture
                button = par.add_run()
                across = Pt(round((rn.st.size or 10) * form_table.RADIO_PT / 10, 2))
                button.add_picture(path, width=across, height=across)
                for placed in button._r.iter(qn("wp:inline")):       # no gap beside it, or some readers push it aside
                    for side in ("distT", "distB", "distL", "distR"):
                        placed.set(side, "0")
                if not alone:
                    lowered = OxmlElement("w:position")
                    lowered.set(qn("w:val"), "-5")      # half points: centred on the words
                    button._r.get_or_add_rPr().append(lowered)
                continue
            r = par.add_run(rn.text)
            s = rn.st
            r.bold, r.italic = s.bold or None, s.italic or None
            r.underline = True if s.underline else None
            r.font.strike = True if s.strike else None
            if s.sup:
                r.font.superscript = True
            if s.sub:
                r.font.subscript = True
            if s.font:
                r.font.name = s.font
                r._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), s.font)
                r._r.get_or_add_rPr().rFonts.set(qn("w:cs"), s.font)
            if s.size:
                r.font.size = Pt(s.size)
            if s.color:
                r.font.color.rgb = RGBColor.from_string(s.color)
            if s.bg:
                shade(r._r.get_or_add_rPr(), s.bg)

    in_cell = [False]          # inside a form table

    def add_para(container, p: Para, break_before: bool):
        par = container.add_paragraph()
        pf = par.paragraph_format
        par.alignment = ALIGN.get(p.align, WD_ALIGN_PARAGRAPH.LEFT)
        pf.space_before, pf.space_after = Pt(p.before), Pt(p.after)
        pf.left_indent = Pt(p.left) if p.left else None
        if p.first:
            pf.first_line_indent = Pt(p.first)
        pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        pf.line_spacing = p.line / DEFAULT_LINE if in_cell[0] else p.line      # a form is set single, as it is printed
        words = "".join(r.text for r in p.runs).strip()
        alone = bool(in_cell[0] and words and set(words) <= set(form_table.SYMBOLS))
        if alone:
            pf.line_spacing = 1.0               # Word cuts off an option button or tick set closer than single
            mark = OxmlElement("w:rPr")         # and the line's own mark must not make it taller than the button
            small = OxmlElement("w:sz")
            small.set(qn("w:val"), str(int(min((r.st.size or 10) for r in p.runs if r.text.strip()) * 2)))
            mark.append(small)
            par._p.get_or_add_pPr().append(mark)
        if break_before:
            pf.page_break_before = True
        if p.keep_next:
            pf.keep_with_next = True
        if p.marker:
            pf.tab_stops.add_tab_stop(Pt(p.left or 36))
        pPr = par._p.get_or_add_pPr()
        if p.border:
            bd = OxmlElement("w:pBdr")
            for side in ("top", "left", "bottom", "right"):
                e = OxmlElement(f"w:{side}")
                for k, v in (("val", "single"), ("sz", "6"), ("space", "4"), ("color", "000000")):
                    e.set(qn(f"w:{k}"), v)
                bd.append(e)
            pPr.append(bd)
        if p.bg:
            shade(pPr, p.bg)
        write_runs(par, p.runs, p.marker, alone)
        if not p.runs and p.size:
            par.add_run().font.size = Pt(p.size)
        return par

    def add_rule(container, break_before: bool, keep: bool = False):
        par = container.add_paragraph()
        if keep:
            par.paragraph_format.keep_with_next = True
        par.paragraph_format.space_after = Pt(10)
        par.paragraph_format.line_spacing = Pt(4)          # a line, not an empty line of text above it
        if break_before:
            par.paragraph_format.page_break_before = True
        bd = OxmlElement("w:pBdr")
        e = OxmlElement("w:bottom")
        for k, v in (("val", "dashed"), ("sz", "4"), ("space", "1"), ("color", "808080")):
            e.set(qn(f"w:{k}"), v)
        bd.append(e)
        par._p.get_or_add_pPr().append(bd)

    def write_flow(container, items, width_cm):
        pending = False
        for it in items:
            if isinstance(it, PageBreak):
                pending = True
                continue
            if isinstance(it, Para):
                add_para(container, it, pending)
            elif isinstance(it, Rule):
                add_rule(container, pending, it.keep_next)
            elif isinstance(it, FormTable):
                was, in_cell[0] = in_cell[0], True
                form_table.write_docx(container, it, width_cm, write_flow, pending)
                in_cell[0] = was
            elif isinstance(it, Table):
                if pending:
                    bp = container.add_paragraph()
                    bp.paragraph_format.page_break_before = True
                    bp.paragraph_format.space_after = Pt(0)
                ncols = len(it.rows[0]) if it.rows else 0
                if not ncols:
                    pending = False
                    continue
                t = container.add_table(rows=len(it.rows), cols=ncols)
                if it.border:
                    t.style = "Table Grid"
                t.alignment = WD_TABLE_ALIGNMENT.CENTER
                set_widths(t, [width_cm * share for share in it.widths], borderless=not it.border)
                if it.border and it.line_color:
                    edges = OxmlElement("w:tblBorders")
                    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
                        e = OxmlElement(f"w:{side}")
                        for k, v in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", it.line_color)):
                            e.set(qn(f"w:{k}"), v)
                        edges.append(e)
                    later = next((t._tbl.tblPr.find(qn(f"w:{x}")) for x in ("shd", "tblLayout", "tblCellMar", "tblLook")
                                  if t._tbl.tblPr.find(qn(f"w:{x}")) is not None), None)
                    if later is not None:          # Word refuses table properties out of their order
                        later.addprevious(edges)
                    else:
                        t._tbl.tblPr.append(edges)
                for ri, row in enumerate(it.rows):
                    for ci, cell in enumerate(row):
                        c = t.rows[ri].cells[ci]
                        c.paragraphs[0]._p.getparent().remove(c.paragraphs[0]._p)
                        write_flow(c, cell.blocks, width_cm * it.widths[ci])
                        if not c.paragraphs:
                            c.add_paragraph()
                        if cell.bg:
                            shade(c._tc.get_or_add_tcPr(), cell.bg)
                rows_whole(t, it.head_rows)
                if len(it.rows) <= SHORT_TABLE:
                    for row in t.rows[:-1]:
                        for cell in row.cells:
                            for par in cell.paragraphs:
                                par.paragraph_format.keep_with_next = True
                if it.keep_next or it.keep_tail:
                    keep_rows_with_next(t, 0 if it.keep_next else 2)
                spacer = container.add_paragraph()
                spacer.paragraph_format.space_after = Pt(it.after)
                spacer.paragraph_format.line_spacing = Pt(2)
                if it.keep_next or it.keep_tail:
                    spacer.paragraph_format.keep_with_next = True
            pending = False

    def new_section():
        """A new page whose header can differ. No empty paragraph is left behind to spill onto a page of its own."""
        section = doc.add_section(WD_SECTION.NEW_PAGE)
        holders = [el for el in doc.element.body.iterchildren() if el.tag == qn("w:p") or el.tag == qn("w:tbl")]
        last, before = holders[-1], holders[-2] if len(holders) > 1 else None
        if before is not None and before.tag == qn("w:p") and not last.findall(qn("w:r")):
            own = last.pPr.find(qn("w:sectPr"))
            target = before.get_or_add_pPr()
            if own is not None and target.find(qn("w:sectPr")) is None:
                target.append(own)
                last.getparent().remove(last)
        return section

    def write_head(section, blocks):
        header = section.header
        header.is_linked_to_previous = False
        section.header_distance = Cm(min(1.27, mtb / 2))
        if not blocks:
            return
        first = header.paragraphs[0]._p
        write_flow(header, [x for x in blocks if isinstance(x, (Para, Rule))], text_width_cm)
        if len(header.paragraphs) > 1:
            first.getparent().remove(first)

    if setups:                  # each paper is a section of its own, numbered from 1
        groups: List[Tuple[Any, List[Any]]] = []
        for item in flow:
            if isinstance(item, NewSetup):
                groups.append((item.opt, []))
            elif groups:
                groups[-1][1].append(item)
        for i, (o, items) in enumerate(groups):
            section = new_section() if i else doc.sections[0]
            width = shape(section, o)
            section.header.is_linked_to_previous = section.footer.is_linked_to_previous = False
            for part in (section.header, section.footer):
                for par in part.paragraphs:
                    par.text = ""
            borders = section._sectPr.find(qn("w:pgBorders"))
            if borders is not None:
                section._sectPr.remove(borders)
            numbering = section._sectPr.find(qn("w:pgNumType"))
            if numbering is None:
                numbering = OxmlElement("w:pgNumType")
                anchor = section._sectPr.find(qn("w:cols"))
                if anchor is not None:
                    anchor.addprevious(numbering)
                else:
                    section._sectPr.append(numbering)
            numbering.set(qn("w:start"), "1")
            if o.frame:
                _docx_frame(section, o, total="SECTIONPAGES")
            else:
                section.header_distance = section.footer_distance = Cm(1.27)
            head = items[0] if items and isinstance(items[0], RunningHead) else None
            if head is not None:
                write_head(section, head.blocks)
                items = items[1:]
            write_flow(doc, items, width)
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    # one Word section for each document that has its own letterhead; otherwise the whole file is one section
    parts: List[Tuple[Optional[RunningHead], List[Any]]] = [(None, [])]
    for item in flow:
        if not isinstance(item, RunningHead):
            parts[-1][1].append(item)
        elif parts[-1] == (None, []):
            parts[-1] = (item, [])
        else:
            parts.append((item, []))
    for i, (head, items) in enumerate(parts):
        section = new_section() if i else doc.sections[0]
        if head is not None:
            write_head(section, head.blocks)
        write_flow(doc, items, text_width_cm)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _docx_frame(section: Any, opt: PageOptions, total: str = "NUMPAGES") -> None:
    """The box round the page, the draft line above it and "Page N of M" under it."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    borders = OxmlElement("w:pgBorders")
    borders.set(qn("w:offsetFrom"), "page")
    for side in ("top", "left", "bottom", "right"):
        line = OxmlElement(f"w:{side}")
        for key, value in (("val", "single"), ("sz", "4"), ("space", str(int(form_table.FRAME))), ("color", "000000")):
            line.set(qn(f"w:{key}"), value)
        borders.append(line)
    pr = section._sectPr
    after = next((pr.find(qn(t)) for t in ("w:lnNumType", "w:pgNumType", "w:cols", "w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg",
                                           "w:textDirection", "w:bidi", "w:rtlGutter", "w:docGrid") if pr.find(qn(t)) is not None), None)
    if after is not None:
        after.addprevious(borders)
    else:
        pr.append(borders)

    section.header_distance = section.footer_distance = Cm(0.15)
    head = section.header.paragraphs[0]
    head.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = head.add_run(opt.stamp)
    run.font.size, run.font.color.rgb = Pt(7), RGBColor(0xC0, 0, 0)

    foot = section.footer.paragraphs[0]
    foot.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if opt.margins == "eform":          # "Page N of M" starts where the form prints it, not at the margin
        room = (opt.size_cm()[0] - opt.margin_cm()[0]) / 2.54 * 72
        foot.paragraph_format.right_indent = Pt(max(0.0, room - opt.page_no[0] - 52))

    def field_of(name: str) -> None:
        run = foot.add_run()
        run.font.size = Pt(10)
        for kind, text in (("begin", None), (None, f" {name} "), ("separate", None), (None, None), ("end", None)):
            if kind:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), kind)
            elif text:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = text
            else:
                el = OxmlElement("w:t")
                el.text = "1"
            run._r.append(el)

    foot.add_run("Page ").font.size = Pt(10)
    field_of("PAGE")
    foot.add_run(" of ").font.size = Pt(10)
    field_of(total)


# ── PDF ────────────────────────────────────────────────────────────────────────

SERIF = ("cambria", "times", "georgia", "garamond", "book antiqua", "bookman", "palatino", "constantia", "baskerville", "calisto", "century schoolbook",
         "caladea", "liberation serif", "noto serif", "serif", "mangal", "sylfaen", "rockwell", "didot", "minion", "perpetua")
MONO = ("courier", "consolas", "lucida console", "monaco", "menlo", "monospace", "andale", "fixedsys", "terminal")
PDF_FACES = {
    "serif": ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic"),
    "sans": ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique"),
    "mono": ("Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"),
}
STANDARD = ("times new roman", "times", "arial", "helvetica", "courier new", "courier", "liberation serif", "liberation sans", "liberation mono")


def family_kind(name: str) -> str:
    n = (name or "").lower()
    if any(k in n for k in MONO):
        return "mono"
    if any(k in n for k in SERIF):
        return "serif"
    return "sans"


def pdf_face(name: str, bold: bool, italic: bool) -> str:
    faces = PDF_FACES[family_kind(name)]
    return faces[(2 if italic else 0) + (1 if bold else 0)]


def fonts_substituted(flow: List[Any], opt: PageOptions) -> List[str]:
    """Font names a PDF cannot carry (Word keeps them all)."""
    names = {opt.base_font}

    def walk(items):
        for it in items:
            if isinstance(it, Para):
                names.update(r.st.font for r in it.runs if r.st.font)
            elif isinstance(it, RunningHead):
                walk(it.blocks)
            elif isinstance(it, Table):
                for row in it.rows:
                    for c in row:
                        walk(c.blocks)

    walk(flow)
    return sorted(n for n in names if n and n.lower() not in STANDARD)


def _pdf_text(s: str) -> str:
    """The standard PDF fonts cover Western text; anything outside would print as a black box, so it becomes '?'."""
    return s.encode("cp1252", "replace").decode("cp1252")


def _numbered_canvas(page_height: float, at: Tuple[float, float]):
    """A canvas that writes "Page N of M", which needs every page made before the first is finished.
    `at` is where the words start, in points from the top left of the page, as measured on the form."""
    from reportlab.pdfgen.canvas import Canvas

    class Numbered(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for page in self._pages:
                self.__dict__.update(page)
                self.setFont(form_table.form_face(False, False), 10)
                self.drawString(at[0], page_height - at[1] - 7.5, f"Page {self._pageNumber} of {len(self._pages)}")
                super().showPage()
            super().save()

    return Numbered


def make_pdf(flow: List[Any], opt: PageOptions, title: str = "Trademark documents") -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, HRFlowable, KeepTogether, NextPageTemplate,
                                    PageBreak as RLBreak, PageTemplate, Paragraph, Spacer, Table as RLTable, TableStyle)
    from reportlab.lib.styles import ParagraphStyle

    w, h = opt.size_cm()
    mlr, mtb = opt.margin_cm()
    mt, mb = opt.top_bottom_cm()
    head_top = min(1.27, mtb / 2) * cm
    frame_w = (w - 2 * mlr) * cm
    AL = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT, "justify": TA_JUSTIFY}

    in_form = [False]          # inside a form table: set in the form's own face

    def markup(runs: List[Run]) -> Tuple[str, float]:
        out, biggest = [], 0.0
        for r in runs:
            if r.br:
                out.append("<br/>")
                continue
            s = r.st
            size = s.size or opt.base_size
            biggest = max(biggest, size)
            if s.sup or s.sub:
                size = size * 0.7
            if in_form[0]:
                t = form_table.with_symbols(_xml_escape("".join(c if c in form_table.SYMBOLS else _pdf_text(c) for c in r.text)),
                                            size, (s.color or "").lower() == "c00000")
            else:
                t = _xml_escape(_pdf_text(r.text))
            if s.underline:
                t = f"<u>{t}</u>"
            if s.strike:
                t = f"<strike>{t}</strike>"
            if s.sup:
                t = f"<super>{t}</super>"
            elif s.sub:
                t = f"<sub>{t}</sub>"
            face = form_table.form_face(s.bold, s.italic) if in_form[0] else pdf_face(s.font or opt.base_font, s.bold, s.italic)
            attrs = f'name="{face}" size="{size:.1f}"'
            if s.color:
                attrs += f' color="#{s.color}"'
            if s.bg:
                attrs += f' backColor="#{s.bg}"'
            out.append(f"<font {attrs}>{t}</font>")
        return "".join(out), biggest

    def para_flowable(p: Para, avail: float):
        body, biggest = markup(p.runs)
        size = biggest or p.size or opt.base_size
        base_face = form_table.form_face(False, False) if in_form[0] else pdf_face(opt.base_font, False, False)
        style = ParagraphStyle("p", fontName=base_face, fontSize=size, leading=size * (form_table.PITCH * p.line / DEFAULT_LINE if in_form[0] else 1.17 * p.line),
                               alignment=AL.get(p.align, TA_LEFT),
                               spaceBefore=p.before, spaceAfter=p.after, leftIndent=p.left, firstLineIndent=0 if p.marker else p.first,
                               bulletIndent=max(0.0, p.left - 18), bulletFontName=base_face, bulletFontSize=size,
                               backColor=HexColor("#" + p.bg) if p.bg else None, borderColor=HexColor("#000000") if p.border else None,
                               borderWidth=0.75 if p.border else 0, borderPadding=3 if p.border else 0, allowWidows=0, allowOrphans=0)
        if not body:
            body = "&nbsp;"
        return Paragraph(body, style, bulletText=_pdf_marker(p.marker) if p.marker else None)

    def flow_to_flowables(items, avail):
        out: List[Any] = []

        def add(flowable, keep: bool = False):
            flowable.keep_next = keep
            out.append(flowable)

        for it in items:
            if isinstance(it, PageBreak):
                add(RLBreak())
            elif isinstance(it, Rule):
                add(HRFlowable(width="100%", thickness=0.6, color=HexColor("#808080"), dash=(3, 2), spaceBefore=0, spaceAfter=10), it.keep_next)
            elif isinstance(it, Para):
                add(para_flowable(it, avail), it.keep_next)
            elif isinstance(it, FormTable):
                def cell_flow(blocks, width):
                    was, in_form[0] = in_form[0], True
                    made = flow_to_flowables(blocks, width)
                    in_form[0] = was
                    return made
                add(form_table.flowable(it, avail, cell_flow), it.keep_next)
                if it.after:
                    add(Spacer(1, it.after), it.keep_next)
            elif isinstance(it, Table) and it.rows:
                widths = [avail * x for x in it.widths]
                data = [[flow_to_flowables(c.blocks, widths[ci] - (8 if it.border else 0)) or [Spacer(1, 1)] for ci, c in enumerate(row)]
                        for row in it.rows]
                t = RLTable(data, colWidths=widths, repeatRows=it.head_rows if len(it.rows) > it.head_rows else 0)
                cmds = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4 if it.border else 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4 if it.border else 0), ("TOPPADDING", (0, 0), (-1, -1), 2 if it.border else 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2 if it.border else 0)]
                if it.border:
                    cmds.append(("GRID", (0, 0), (-1, -1), 0.5, HexColor("#" + (it.line_color or "000000"))))
                cmds.extend(("BACKGROUND", (ci, ri), (ci, ri), HexColor("#" + c.bg))
                            for ri, row in enumerate(it.rows) for ci, c in enumerate(row) if c.bg)
                t.setStyle(TableStyle(cmds))
                if len(it.rows) <= SHORT_TABLE and t.wrap(avail, h * cm)[1] < (h - mt - mb) * cm * 0.5:
                    t.splitByRow = 0                      # a short table moves to the next page whole
                add(t, it.keep_next)
                add(Spacer(1, max(it.after, 2)), it.keep_next)
        return out

    def together(items, width, height):
        """Headings and signature blocks stay on one page with what they belong to."""
        out, i = [], 0
        while i < len(items):
            chain = [items[i]]
            while chain[-1].keep_next and i + len(chain) < len(items) and not isinstance(items[i + len(chain)], (RLBreak, NextPageTemplate)):
                chain.append(items[i + len(chain)])
            i += len(chain)
            if len(chain) == 1:
                out.extend(chain)
                continue
            tall = sum(f.wrap(width, height)[1] + f.getSpaceBefore() + f.getSpaceAfter() for f in chain)
            if tall <= height * 0.6:
                out.append(KeepTogether(chain))
            else:                        # too long to move as one: only make sure it does not start at the very foot
                out.append(CondPageBreak(90))
                out.extend(chain)
        return out

    def head_of(blocks):
        items = flow_to_flowables(blocks, frame_w)
        tall = sum(f.wrap(frame_w, h * cm)[1] + f.getSpaceBefore() + f.getSpaceAfter() for f in items)
        return items, tall

    def painter(items):
        def paint(canvas, _doc):
            canvas.saveState()
            y = h * cm - head_top
            for f in items:
                _fw, fh = f.wrap(frame_w, h * cm)
                y -= f.getSpaceBefore()
                f.drawOn(canvas, mlr * cm, y - fh)
                y -= fh + f.getSpaceAfter()
            if opt.frame:
                canvas.setLineWidth(form_table.LINE)
                canvas.rect(form_table.FRAME, form_table.FRAME, w * cm - 2 * form_table.FRAME, h * cm - 2 * form_table.FRAME)
                if opt.stamp:
                    canvas.setFont(form_table.form_face(True, False), 7)
                    canvas.setFillColor(HexColor("#C00000"))
                    canvas.drawRightString(w * cm - form_table.FRAME, h * cm - 12, _pdf_text(opt.stamp))
            elif opt.page_numbers:
                canvas.setFont("Helvetica", 9)
                canvas.drawCentredString(w * cm / 2, mtb * cm / 2.2, str(canvas.getPageNumber()))
            canvas.restoreState()
        return paint

    templates: List[Any] = []

    def template(head_blocks) -> str:
        items, tall = head_of(head_blocks) if head_blocks else ([], 0.0)
        if tall > h * cm * 0.4:          # not a letterhead any more: leave it in the text
            items, tall = [], 0.0
        top = min((h - mt) * cm, h * cm - head_top - tall) if tall else (h - mt) * cm
        name = f"d{len(templates)}"
        frame = Frame(mlr * cm, mb * cm, frame_w, top - mb * cm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        templates.append(PageTemplate(id=name, frames=[frame], onPage=painter(items)))
        return name

    parts: List[Tuple[List[Any], List[Any]]] = [([], [])]
    for item in flow:
        if not isinstance(item, RunningHead):
            parts[-1][1].append(item)
        elif parts[-1] == ([], []):
            parts[-1] = (item.blocks, [])
        else:
            parts.append((item.blocks, []))
    story: List[Any] = []
    for i, (head, items) in enumerate(parts):
        name = template(head)
        if i:
            story.extend([NextPageTemplate(name), RLBreak()])
        frame_h = templates[-1].frames[0]._height
        story.extend(together(flow_to_flowables(items, frame_w), frame_w, frame_h))
    while story and isinstance(story[-1], RLBreak):
        story.pop()
    buf = io.BytesIO()
    pdf = BaseDocTemplate(buf, pagesize=(w * cm, h * cm), leftMargin=mlr * cm, rightMargin=mlr * cm, topMargin=mt * cm,
                          bottomMargin=mb * cm, title=title, author="", pageTemplates=templates)
    pdf.build(story or [Spacer(1, 1)], **({"canvasmaker": _numbered_canvas(h * cm, opt.page_no)} if opt.frame else {}))
    return buf.getvalue()
