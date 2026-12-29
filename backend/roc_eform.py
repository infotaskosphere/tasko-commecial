"""The building blocks of an MCA e-form draft: the same boxes, circles, tables and page breaks as the form itself.

Positions are those of the MCA form, in points across a Letter page: the text runs from 33 to 576. What comes out is
plain HTML (`<table data-form="1">`), so it shows on screen, can be edited by hand and downloads as Word or PDF.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, Optional, Sequence, Tuple

LEFT, RIGHT = 33.0, 576.0
AOC_BOX = (417.0, 560.0)                    # the answer box of AOC-4; MGT-7A's starts a little further left
MGT_BOX = (410.0, 558.0)
MARK = "background-color:#ffff00"                     # worked out or assumed: highlighted yellow

# the page set-up of a draft form; the stamp is added for the company
SETUP = {"paper": "Letter", "margins": "form", "base_font": "Calibri", "base_size": 10, "frame": True, "page_numbers": False}


def setup(form: str, company: str, year: str) -> Dict[str, Any]:
    return {**SETUP, "stamp": f"DRAFT (not filed) · {form} · {company} · FY {year} · yellow = check before filing"}


@dataclass
class C:
    """One cell."""
    body: str = ""
    border: str = ""             # "all", or "top" for a line across
    align: str = "left"
    valign: str = "top"
    bold: bool = False
    italic: bool = False
    size: float = 0
    colspan: int = 1
    rowspan: int = 1
    pad: str = ""                # "top right bottom left" in points; the default is 2 4 2 4


def B(body: str = "", align: str = "center", **kw: Any) -> C:
    """A ruled cell of a table, its words in the middle."""
    kw.setdefault("valign", "middle")
    return C(body, "all", align, **kw)


def H(body: str, **kw: Any) -> C:
    """A heading cell of a table."""
    return B(body, bold=True, **kw)


def box(value: str, align: str = "left", **kw: Any) -> C:
    """An answer box: the words start near its top, as on the form."""
    kw.setdefault("pad", "6pt 5pt 3pt 7pt")
    return C(value, "all", align, **kw)


def _para(cell: C) -> str:
    if cell.body.startswith("<p") or cell.body.startswith("<table"):
        return cell.body
    if not cell.body:
        return ""
    style = "margin:0"
    if cell.align != "left":
        style += f";text-align:{cell.align}"
    body = f"<b>{cell.body}</b>" if cell.bold else cell.body
    body = f"<i>{body}</i>" if cell.italic else body
    if cell.size:
        body = f'<span style="font-size:{cell.size}pt">{body}</span>'
    return f'<p style="{style}">{body}</p>'


def _td(cell: C) -> str:
    # spaces at the start of a label are an indent: given as padding, which every reader keeps
    inset = 0
    while cell.body.startswith("&nbsp;"):
        cell, inset = replace(cell, body=cell.body[6:]), inset + 1
    if inset:
        top, right, bottom, left = (cell.pad or "2pt 4pt 2pt 4pt").split()
        cell = replace(cell, pad=f"{top} {right} {bottom} {float(left[:-2]) + inset * 2.6:g}pt")
    style = []
    if cell.border in ("all", "top right bottom left"):
        style.append("border:.5pt solid")
    elif cell.border:                                   # "top", or "bottom:3.6" for a heavier line
        style += [f"border-{name}:{weight or '.5'}pt solid"
                  for name, _, weight in (side.partition(":") for side in cell.border.split())]
    style.append(f"padding:{cell.pad or '2pt 4pt'}")
    if cell.valign != "top":
        style.append(f"vertical-align:{cell.valign}")
    span = (f' colspan="{cell.colspan}"' if cell.colspan > 1 else "") + (f' rowspan="{cell.rowspan}"' if cell.rowspan > 1 else "")
    return f'<td{span} style="{";".join(style)}">{_para(cell)}</td>'


def grid(xs: Sequence[float], rows: Sequence[Tuple[float, Sequence[C]]], after: float = 14, split: bool = False, head: int = 0,
         keep: bool = False) -> str:
    """A table whose column edges are at `xs` (points across the form's page). Each row is (least height, cells)."""
    edges = list(xs)
    lead = edges[0] > LEFT + 0.5
    tail = edges[-1] < RIGHT - 0.5
    if lead:
        edges.insert(0, LEFT)
    if tail:
        edges.append(RIGHT)
    first, last = edges[0], edges[-1]
    marked = ' data-split="1"' if split else ""
    kept = ";page-break-after:avoid" if keep else ""
    out = [f'<table data-form="1"{marked} style="width:100%;border-collapse:collapse;'
           f'table-layout:fixed;margin:0 0 {after}pt{kept}"><colgroup>']
    out += [f'<col style="width:{(b - a) * 100 / (last - first):.3f}%">' for a, b in zip(edges, edges[1:])]
    out.append("</colgroup>")
    empty = '<td style="padding:0"></td>'
    for n, (height, cells) in enumerate(rows):
        if n == 0 and head:
            out.append("<thead>")
        if n == head:
            out.append(("</thead>" if head else "") + "<tbody>")
        out.append(f'<tr style="height:{height}pt">' if height else "<tr>")
        out.append((empty if lead else "") + "".join(_td(c) for c in cells) + (empty if tail else ""))
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def line(body: str, x: float = 35, after: float = 14, bold: bool = False, italic: bool = False, size: float = 0,
         align: str = "left", to: float = RIGHT, keep: bool = False) -> str:
    """A paragraph starting at `x`."""
    return grid([x, to], [(0, [C(body, "", align, bold=bold, italic=italic, size=size, pad="0pt 0pt 0pt 0pt")])], after=after, keep=keep)


def head(body: str, x: float = 35, after: float = 14) -> str:
    """A heading: it goes to the next page with whatever it introduces."""
    return line(body, x, after, bold=True, keep=True)


def rule(after: float = 16, x1: float = 33, x2: float = 573) -> str:
    return grid([x1, x2], [(3, [C("", "top", pad="0pt 0pt 0pt 0pt")])], after=after)


def space(height: float) -> str:
    return grid([LEFT, RIGHT], [(height, [C(pad="0pt 0pt 0pt 0pt")])], after=0)


def page() -> str:
    return '<hr data-pb="1">'


def note(text: str) -> str:
    return f'<br><i><span style="font-size:8pt">{text}</span></i>'


def q(label: str, value: str, x: float = 35, edges: Tuple[float, float] = AOC_BOX, h: float = 26, after: float = 14,
      tall: float = 0, align: str = "left") -> str:
    """A question with its answer box on the right. `tall`: how far the label runs, when it is longer than the box."""
    label_cell = C(label, pad="2pt 8pt 0pt 0pt", rowspan=2 if tall > h else 1)
    rows = [(h, [label_cell, box(value, align)])]
    if tall > h:
        rows.append((tall - h, [C(pad="0pt 0pt 0pt 0pt")]))
    return grid([x, edges[0], edges[1]], rows, after=after)


def circle(text: str, on: bool, sure: bool = True) -> str:
    body = f"{'◉' if on else '○'} {text}"
    return body if sure else f'<span style="{MARK}">{body}</span>'


def radios(label: str, options: Sequence[Tuple[str, float]], picked: Optional[str], sure: bool = True, x: float = 35,
           h: float = 14, after: float = 18, to: float = 573) -> str:
    """A question answered by circles. `options` are (words, where the circle stands). `picked` None: nothing is known,
    so every choice is left open and highlighted yellow."""
    cells = [C(label, pad="0pt 6pt 0pt 0pt")]
    edges = [x] + [at for _words, at in options] + [to]
    for words, _at in options:
        cells.append(C(circle(words, picked is not None and picked == words, sure and picked is not None), pad="0pt 0pt 0pt 0pt"))
    if not label:                                        # the circles on a line of their own
        edges, cells = edges[1:], cells[1:]
    return grid(edges, [(h, cells)], after=after)
