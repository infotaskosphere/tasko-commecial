"""The draft of Form AOC-2, placed point for point as the MCA form is.

Every piece is put at its position on the form (points from the top left of a Letter page, measured on the form):
`Sheet` adds the space down to it and one row holding it. The national emblem is left off and every page says it
is a draft. Black is what the papers or the person said, highlighted yellow was worked out or assumed, an empty box does not apply.
"""
from __future__ import annotations

import html
import re
from typing import Any, Dict, List, Sequence, Tuple

from backend import form_table
from backend.roc_aoc4_forms import ans
from backend.roc_eform import C, box, grid, page

FORMS = ("aoc2_form",)

SETUP = {"margins": "eform", "page_no": [531.0, 774.8]}
MARGIN_LEFT, TEXT_WIDTH, MARGIN_TOP = 20.0, 572.0, 21.0      # the "eform" page set-up
PITCH = 1.24                                                  # as a line-height: the form's 12.95 pt at 10 pt
LEADING = 12.95


def X(x: float) -> float:
    """A position across the page, in the units `grid` takes (its 33…576 is spread over the text width)."""
    return 33.0 + (x - MARGIN_LEFT) * 543.0 / TEXT_WIDTH


def words(body: str, size: float = 10, bold: bool = False, italic: bool = False) -> str:
    if not body:
        return ""
    if bold:
        body = f"<b>{body}</b>"
    if italic:
        body = f"<i>{body}</i>"
    if size != 10:
        body = f'<span style="font-size:{size:g}pt">{body}</span>'
    return f'<p style="margin:0;line-height:{PITCH}">{body}</p>'


def at(body: str, text_top: float, row_top: float, left: float = 0, size: float = 10, **kw: Any) -> C:
    """Words without a box, the top of their first line at `text_top` in a row starting at `row_top`."""
    return C(words(body, size, **kw), pad=f"{max(0.0, text_top - row_top - size * 0.25):.2f}pt 0pt 0pt {left:.2f}pt")


class Sheet:
    """One page after another, filled from the top down."""

    def __init__(self) -> None:
        self.out: List[str] = []
        self.y = MARGIN_TOP

    def new_page(self) -> None:
        self.out.append(page())
        self.y = MARGIN_TOP

    def gap(self, to: float) -> None:
        if to - self.y > 0.2:
            self.out.append(grid([33, 576], [(to - self.y, [C(pad="0pt 0pt 0pt 0pt")])], after=0))
            self.y = to

    def row(self, top: float, bottom: float, items: Sequence[Tuple[float, float, C]], split: bool = False) -> None:
        """One band of the page: cells given as (from x, to x, cell); the space between them is left empty."""
        self.gap(top)
        edges, cells = [], []
        for x0, x1, cell in items:
            if not edges:
                edges.append(X(x0))
            elif X(x0) - edges[-1] > 0.05:
                edges.append(X(x0))
                cells.append(C(pad="0pt 0pt 0pt 0pt"))
            edges.append(X(x1))
            cells.append(cell)
        self.out.append(grid(edges, [(bottom - top, cells)], after=0, split=split))
        self.y = bottom

    def table(self, top: float, xs: Sequence[float], rows: Sequence[Tuple[float, Sequence[C]]]) -> None:
        self.gap(top)
        self.out.append(grid([X(x) for x in xs], list(rows), after=0))
        self.y = top + sum(h for h, _ in rows)

    def html(self) -> str:
        return "".join(self.out)


def _label(body: str, top: float = 6.4, left: float = 7.1) -> C:
    return C(words(body, bold=True), "all", pad=f"{max(0.0, top - 2.5):.2f}pt 2pt 0pt {left:.2f}pt")


def _value(body: str) -> C:
    return C(words(body), "all", pad="0pt 4pt 0pt 5.60pt", valign="middle")


def _pairs(rows: Sequence[Tuple[float, str, str]], head_top: float = 6.4) -> List[Tuple[float, List[C]]]:
    return [(height, [_label(label, head_top), _value(value)]) for height, label, value in rows]


def _title(s: Sheet) -> None:
    s.row(21, 62, [(26.1, 330, at("Form No. AOC-2", 46.4, 21, size=14, bold=True)),
                   (438.4, 560, at("Form language", 48.1, 21, size=12))])
    # each option button and its word share a cell, so that no reader clips the button in a narrow one
    english = C(words("◉ English"), pad="0pt 0pt 0pt 0pt")
    hindi = C(words("○Hindi"), pad="0pt 0pt 0pt 0pt")
    about = ("Form for disclosure of particulars of contracts/arrangements<br>entered into by the company with related parties referred to in"
             "<br>sub-section (1) of section 188 of the Companies Act, 2013<br>including certain arms length transactions under fourth proviso"
             "<br>thereto")
    s.row(70.3, 141.2, [(26.1, 330, at(about, 74.9, 70.3, bold=True)), (432.25, 500.6, english), (500.6, 560, hindi)])
    s.row(141.2, 181, [(25.6, 330, at("[Pursuant to clause (h) of sub-section (3) of section 134<br>of the Act and Rule 8(2) of the "
                                      "Companies (Accounts)<br>Rules, 2014]", 143.7, 141.2))])
    s.row(184.1, 200, [(28.8, 330, at("Refer instruction kit for filing the form", 186.6, 184.1, italic=True))])
    s.row(200.1, 216, [(28.0, 330, at("All fields marked in * are mandatory", 202.6, 200.1, italic=True))])
    s.row(226, 234, [(28.0, 568.0, C("", "bottom", pad="0pt 0pt 0pt 0pt"))])


def _lines(text: str, width: float) -> int:
    """How many lines `text` takes in a box this wide: a box that grows must not push the rest of the page down."""
    from reportlab.pdfbase import pdfmetrics
    face, used, lines = form_table.form_face(False, False), 0.0, 1
    for word in re.sub(r"<[^>]+>", "", html.unescape(text)).split():
        wide = pdfmetrics.stringWidth(word + " ", face, 10)
        if used and used + wide > width:
            lines, used = lines + 1, 0.0
        used += wide
    return lines


def _number_row(s: Sheet, label: str, label_x: float, label_top: float, box_x: Tuple[float, float], top: float, value: str) -> None:
    s.row(top, top + 25.5, [(label_x, box_x[0], at(label, label_top, top)),
                            (box_x[0], box_x[1], box(words(value), pad="6pt 4pt 0pt 5.8pt"))])
    s.y += max(0.0, 6.0 + _lines(value, box_x[1] - box_x[0] - 9.8) * LEADING - 25.5)


def _beside(s: Sheet, top: float, label_x: float, box_x: Tuple[float, float], tall: float, label: C, value: str) -> None:
    """A box of the usual height with words beside it that run on below it, `tall` in all."""
    s.gap(top)
    label.rowspan = 2
    s.out.append(grid([X(label_x), X(box_x[0]), X(box_x[1])],
                      [(25.5, [label, box(words(value), pad="6pt 4pt 0pt 6.8pt")]), (tall - 25.5, [C(pad="0pt 0pt 0pt 0pt")])], after=0))
    s.y = top + tall


def aoc2_form(d: Dict[str, Any]) -> str:
    def deals(group: str) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
        return [(party, deal) for party in d["related"][group] for deal in party["deals"]]

    other, arms = deals("other"), deals("arms")
    waiting = any(not deal["answered"] for _, deal in other + arms)

    def values(pair) -> Dict[str, str]:
        if pair is None:                     # nothing to report: the form still shows one empty block
            return {}
        party, deal = pair
        ok = deal["answered"]
        dash = lambda x: ans(x if x != "-" else "NA", ok)
        return {"cin": ans(party.get("cin"), ok), "name": ans(party["party"], ok), "relation": ans(party["relation"], ok),
                "nature": ans(deal["nature"], ok), "duration": dash(deal["duration"]),
                "amount": ans(re.sub(r"(?<=\d)/-$", "", deal["amount"]), ok),            # the form's box takes the figure alone
                "why": ans(deal["justification"], ok), "approval": ans(deal["approval"], ok), "advance": dash(deal["advance"]),
                "special": ans(deal["special"] if deal["special"] != "-" else "", ok) if deal.get("special") not in (None, "") else "",
                "srn": ""}

    def head_rows(v: Dict[str, str], number: str, first: float, label_top: float, left: float = 7.1) -> List[Tuple[float, List[C]]]:
        cin = ("Corporate identity number (CIN) or foreign company<br>registration number (FCRN) or Limited Liability Partnership<br>"
               "number (LLPIN) or Foreign Limited Liability Partnership number<br>(FLLPIN) or Permanent Account Number (PAN)/Passport for<br>"
               "individuals or any other registration number")
        rows = [(first, [_label(f"Block - {number}", label_top, left), _value("")]),
                (108.0, [_label(cin, 15.4, left), _value(v.get("cin", ""))])]
        return rows

    def middle_rows(v: Dict[str, str], heights: Sequence[float]) -> List[Tuple[float, List[C]]]:
        labels = (("Name(s) of the related party", "name"), ("Nature of relationship", "relation"),
                  ("Nature of contracts/ arrangements/ transactions", "nature"),
                  ("Duration of the contracts / arrangements/ transactions", "duration"),
                  ("Salient terms of the contracts or arrangements or transactions<br>including actual / expected contractual amount", "amount"))
        return _pairs([(h, label, v.get(key, "")) for h, (label, key) in zip(heights, labels)])

    s = Sheet()
    _title(s)
    _number_row(s, "*Name of the Company", 32.0, 278.1, (417.5, 560.7), 274.2, ans(d["name"]))

    # ── 1. not at arm's length ──
    s.row(316.6, 332, [(32.6, 420, at("1.Details of contracts or arrangements or transactions not at arm's length basis", 319.1, 316.6, bold=True))])
    _number_row(s, "*Number of contracts or arrangements or transactions not at arm’s length basis", 32.0, 344.5, (415.7, 559.0), 342.1,
                ans(str(len(other)), not waiting))
    xs = [30.1, 308.9, 573.9]
    for number, pair in enumerate(other or [None], 1):
        v = values(pair)
        label = str(number) if pair else ""
        first_page = number == 1
        if not first_page:
            s.gap(s.y + 16)
        top = 382.0 if first_page else s.y
        s.table(top, xs, head_rows(v, label, 26.3, 9.1) + middle_rows(v, (43.2, 43.2, 39.6, 39.6, 43.2)))
        why = "Justification for entering into such contracts or arrangements or"
        if first_page:                        # the form breaks this block over to page 2 in the middle of this label
            s.table(s.y, xs, [(16.5, [_label(why), _value(v.get("why", ""))]), (14.4, [C("", "all"), C("", "all")])])
            s.new_page()
            s.table(36.0, xs, _pairs([(27.5, "transactions", "")], head_top=1.0))
        else:
            s.table(s.y, xs, _pairs([(31.0, why + " transactions", v.get("why", ""))]))
        s.table(s.y, xs, _pairs([
            (39.6, "Date of approval by the Board (DD/MM/YYYY)", v.get("approval", "")),
            (39.6, "Amount paid as advances, if any", v.get("advance", "")),
            (57.6, "Date on which the resolution was passed in general meeting as<br>required under first proviso to section 188 "
                   "(DD/MM/YYYY)", v.get("special", "")),
            (39.6, "SRN of MGT-14", v.get("srn", ""))]))
        s.table(s.y, xs, [(14.4, [C("", "all"), C("", "all")])])

    # ── 2. at arm's length ──
    top = s.y + 16.8
    s.row(top - 2.5, top + 13.4, [(27.2, 420, at("2.Details of material contracts or arrangements or transactions at arm's length basis",
                                           top, top - 2.5, bold=True))])
    _number_row(s, "Number of material contracts or arrangements or transactions at arm’s length basis", 29.4, s.y + 5.3,
                (427.1, 570.4), s.y, ans(str(len(arms)), not waiting))
    xs = [30.1, 308.9, 565.3]
    for number, pair in enumerate(arms or [None], 1):
        v = values(pair)
        label = str(number) if pair else ""
        s.table(s.y + 24.9 if number == 1 else s.y + 16, xs,
                head_rows(v, label, 32.5, 12.3, 1.4) + middle_rows(v, (34.9, 39.5, 34.1, 37.9, 42.6))
                + _pairs([(38.8, "Date of approval by the Board (DD/MM/YYYY)", v.get("approval", "")),
                          (27.9, "Amount paid as advances, if any", v.get("advance", ""))]))

    # ── attachments and declaration ──
    s.new_page()
    s.row(46.7, 64, [(28.4, 200, at("Attachments", 49.2, 46.7, bold=True))])
    s.row(72.0, 126.0, [(32.9, 378.0, at("Optional Attachment", 74.2, 72.0)), (378.0, 585.0, C("", "all"))])
    s.row(128.0, 135.0, [(35.0, 573.0, C("", "bottom", pad="0pt 0pt 0pt 0pt"))])
    s.row(142.5, 158, [(35.1, 200, at("Declaration", 145.0, 142.5, bold=True))])
    number = ans(d["aoc"].get("resolution_no"))
    dated = ans(d["aoc"].get("resolution_date"))
    s.row(162.0, 181.3, [(35.1, 378.6, at("I am authorised by the Board of Directors of the Company vide resolution number*", 168.3, 162.0)),
                         (378.6, 521.9, box(words(number), pad="3pt 4pt 0pt 5.8pt")),
                         (533.0, 580, at("dated*", 168.3, 162.0))])
    s.row(189.0, 205.8, [(35.1, 178.3, box(words(dated), pad="1.7pt 4pt 0pt 5.7pt")),
                         (185.3, 590, at("to sign this form and declare that all the requirements of Companies Act, 2013 and the rules",
                                         192.9, 189.0))])
    s.row(212.6, 228, [(35.1, 590, at("made thereunder in respect of the subject matter of this form and matters incidental thereto have "
                                      "been compiled with.", 215.1, 212.6))])
    signer = d["sign1"]
    s.row(250.1, 283.2, [(27.6, 427.5, at("* To be digitally signed by", 250.4, 250.1, bold=False)), (427.5, 570.8, C("", "all"))])
    note = words("(Director/Manager/Secretary/CEO/CFO/Interim Resolution Professional (IRP)/ Resolution<br>Professional (RP)/Liquidator)",
                 size=8, italic=True)
    designation = C(words("*Designation") + note, pad="0pt 0pt 0pt 0pt")
    _beside(s, 297.6, 25.7, (426.3, 568.9), 42.4, designation, ans("Director" if signer.get("name") else ""))
    din = at("Director identification number of the director; or PAN of the manager or CEO<br>or CFO. or Interim Resolution "
             "Professional (IRP) or Resolution Professional<br>(RP) or Liquidator; or Membership number of the secretary", 363.2, 360.4)
    _beside(s, 360.4, 25.7, (426.3, 568.9), 41.8, din, ans(signer.get("din")))
    s.row(408.0, 414.8, [(21.0, 558.0, C("", "bottom", pad="0pt 0pt 0pt 0pt"))])
    return s.html()
