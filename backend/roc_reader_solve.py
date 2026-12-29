"""Chooses the figures of a balance sheet and profit and loss account from several readings of the same pages.

One reading of a phone photo always slips somewhere: a 1 read as 4, a dash read as 7, a line's figures put on the line
below. Different readings slip in different places. So every reading offers what it saw, and the set kept is the one
that adds up the way the statements must: both sides of the balance sheet come to its total, and income less expenses
less tax comes to the profit. No web or database code here.
"""
from __future__ import annotations

import itertools
from typing import Any, Dict, List, Optional, Set, Tuple

TOLERANCE = 2.0
CONFIRMED = 92.0            # how sure a figure is once the statement's own arithmetic agrees with it
MAX_EACH = 4                # readings tried for one line
MAX_COMBINATIONS = 60_000
BEAM = 400

# statement lines that are often nil, so a tiny "figure" there is usually a dash or a note number misread
MAY_BE_NIL = {"other_income", "exceptional", "prior_period", "current_tax", "deferred_tax", "earlier_tax",
              "long_term_borrowings", "minority_interest", "deferred_tax_liability", "other_long_term_liabilities",
              "long_term_provisions",
              "short_term_borrowings", "payables_msme", "payables_other", "other_current_liabilities",
              "short_term_provisions", "intangibles", "cwip", "non_current_investments", "deferred_tax_asset",
              "long_term_loans", "other_non_current_assets", "current_investments", "inventories",
              "trade_receivables", "short_term_loans", "other_current_assets", "ppe"}

# (printed line, [(sign, line)]) in the order they are worked out
PROFIT = [("total_income", [(1, "revenue"), (1, "other_income")]),
          ("profit_before_tax", [(1, "total_income"), (-1, "total_expenses"), (-1, "exceptional"), (-1, "prior_period")]),
          ("profit_after_tax", [(1, "profit_before_tax"), (-1, "current_tax"), (-1, "deferred_tax"), (-1, "earlier_tax")])]


class Option:
    __slots__ = ("value", "found", "sources", "order", "score", "derived")

    def __init__(self, value: float, found: Any, order: int, derived: bool = False):
        self.value, self.found, self.order, self.derived = value, found, order, derived
        self.sources: Set[int] = set()
        self.score = 0.0


def choices(cands: List[Tuple[Any, int]], seen_on: Dict[float, Set[int]], typical: float, key: str) -> List[Option]:
    """`cands`: (Found, reading number) for one line of one year."""
    by_value: Dict[float, Option] = {}
    for order, (found, source) in enumerate(cands):
        value = round(float(found.value), 3)
        option = by_value.get(value)
        if option is None:
            option = by_value[value] = Option(value, found, order)
        elif found.conf > option.found.conf:
            option.found = found
        option.sources.add(source)
    for option in by_value.values():
        pages = len(seen_on.get(abs(option.value), ()))
        option.score = (2.0 * min(len(option.sources), 5) + (3.0 if pages >= 2 else 1.0 if pages else 0.0)
                        + option.found.conf / 100 + (0.5 if option.order == 0 else 0.0))
        if typical > 10_000 and 0 < abs(option.value) < 100:          # a dash or a note number
            option.score -= 8
    tiny = [o for o in by_value.values() if typical > 10_000 and 0 < abs(o.value) < 100]
    if tiny and key in MAY_BE_NIL and 0.0 not in by_value:
        nil = Option(0.0, tiny[0].found, len(cands))
        nil.score = 1.0
        by_value[0.0] = nil
    return sorted(by_value.values(), key=lambda o: (-o.score, o.order))[:MAX_EACH]


def _add_derived(options: Dict[str, List[Option]], key: str, value: float, seen_on: Dict[float, Set[int]], found: Any,
                 tolerance: float = TOLERANCE) -> None:
    """A figure worked out from the others is offered only if the document prints it somewhere."""
    value = round(value, 3)
    if not value or abs(value) not in seen_on or any(abs(o.value - value) <= tolerance for o in options.get(key, [])):
        return
    option = Option(value, found, 99, derived=True)
    option.score = 0.5 + (2.0 if len(seen_on[abs(value)]) >= 2 else 0.0)
    options.setdefault(key, []).append(option)


def _best_sum(keys: List[str], options: Dict[str, List[Option]], total: float,
              tolerance: float = TOLERANCE) -> Optional[Dict[str, Option]]:
    """The best scored choice of one reading for every line that comes to `total`."""
    keys = [k for k in keys if options.get(k)]
    if not keys:
        return None
    lists = [options[k] for k in keys]
    size = 1
    for row in lists:
        size *= len(row)
    depth = MAX_EACH
    while size > MAX_COMBINATIONS and depth > 1:
        depth -= 1
        lists = [row[:depth] for row in lists]
        size = 1
        for row in lists:
            size *= len(row)
    best, best_score = None, float("-inf")
    for pick in itertools.product(*lists):
        if abs(sum(o.value for o in pick) - total) <= tolerance:
            score = sum(o.score for o in pick)
            if score > best_score:
                best, best_score = pick, score
    return dict(zip(keys, best)) if best else None


def balance(options: Dict[str, List[Option]], totals: List[Option], sides: List[List[str]],
            seen_on: Dict[float, Set[int]], labelled: Set[str], places: Dict[str, Any], tolerance: float = TOLERANCE,
            exact: Set[str] = frozenset()):
    """Returns (chosen line readings, chosen total or None, the sides that add up). `exact`: lines read from printed
    text, not from a picture; nothing is worked out in place of those."""
    top = lambda k: options[k][0].value if options.get(k) else 0.0
    for total in list(totals[:3]):                    # a line read wrongly, or not at all, worked out from the total
        for keys in sides:
            for key in keys:
                if key not in exact and (options.get(key) or key in labelled):
                    found = options[key][0].found if options.get(key) else places.get(key)
                    if found is not None:
                        rest = total.value - sum(top(k) for k in keys if k != key)
                        whole = abs(rest - total.value) <= tolerance        # "this one line is the whole side": it is not
                        if (rest > 0 or key == "reserves") and not whole:       # nothing else on a balance sheet is printed below nil
                            _add_derived(options, key, rest, seen_on, found, tolerance)
    best = None
    for total in totals[:4]:
        picks = [_best_sum(keys, options, total.value, tolerance) for keys in sides]
        matched = sum(p is not None for p in picks)
        rank = (matched, total.score + sum(o.score for p in picks if p for o in p.values()))
        if best is None or rank > best[0]:
            best = (rank, total, picks)
    chosen = {k: v[0] for k, v in options.items() if v and not v[0].derived}
    if not best or not best[0][0]:
        return chosen, totals[0] if totals else None, []
    _, total, picks = best
    agreed = []
    for keys, pick in zip(sides, picks):
        if pick:
            chosen.update(pick)
            agreed.append(keys)
    return chosen, total, agreed


def profit(options: Dict[str, List[Option]], seen_on: Dict[float, Set[int]], labelled: Set[str], places: Dict[str, Any],
           tolerance: float = TOLERANCE, exact: Set[str] = frozenset()):
    """Returns (chosen line readings, the lines that an identity agrees with)."""
    top = lambda k: options[k][0].value if options.get(k) else None

    def found_for(key):
        return options[key][0].found if options.get(key) else places.get(key)

    # a tax credit is often printed without its brackets or minus sign, so either sign of these lines may be meant;
    # the one the printed profit agrees with is taken
    for key in ("deferred_tax", "earlier_tax"):
        read = options.get(key) or []
        for option in [o for o in read if o.value]:
            if all(o.value != -option.value for o in options[key]):
                other = Option(-option.value, option.found, option.order)
                other.score, other.sources = option.score - 0.25, set(option.sources)
                options[key] = options[key] + [other]

    for _ in range(2):
        for result, parts in PROFIT:
            names = [result] + [k for _, k in parts]
            for key in names:
                if key in exact or not (options.get(key) or key in labelled) or found_for(key) is None:
                    continue
                if key == result:
                    if any(top(k) is None for _, k in parts[:2] if k != "exceptional"):
                        continue
                    rest = sum(sign * (top(k) or 0.0) for sign, k in parts[1:])
                    for first in options[parts[0][1]]:      # it may have two readings: one with its minus sign lost
                        _add_derived(options, key, first.value + rest, seen_on, found_for(key), tolerance)
                    continue
                else:
                    sign = next(s for s, k in parts if k == key)
                    total = top(result)
                    if total is None:
                        continue
                    value = sign * (total - sum(s * (top(k) or 0.0) for s, k in parts if k != key))
                _add_derived(options, key, value, seen_on, found_for(key), tolerance)

    order = [k for k in ("revenue", "other_income", "total_income", "total_expenses", "exceptional", "prior_period",
                         "profit_before_tax", "current_tax", "deferred_tax", "earlier_tax", "profit_after_tax")
             if options.get(k)]

    def holds(pick: Dict[str, Option], result: str, parts) -> Optional[bool]:
        """None when the statement does not print enough of this sum to test it."""
        value = lambda k: pick[k].value if k in pick else 0.0
        if result not in pick:
            return None
        if result == "total_income" and "revenue" not in pick:
            return None
        if result == "profit_before_tax":
            if "total_expenses" not in pick:
                return None
            income = value("total_income") if "total_income" in pick else value("revenue") + value("other_income")
            return abs(pick[result].value - (income - value("total_expenses") - value("exceptional") - value("prior_period"))) <= tolerance
        if result == "profit_after_tax" and "profit_before_tax" not in pick:
            return None
        return abs(pick[result].value - sum(s * value(k) for s, k in parts)) <= tolerance

    def rank(pick):
        return (sum(holds(pick, r, p) is True for r, p in PROFIT), sum(o.score for o in pick.values()))

    beam: List[Dict[str, Option]] = [{}]
    for key in order:
        beam = [{**pick, key: option} for pick in beam for option in options[key]]
        if len(beam) > BEAM:
            beam.sort(key=lambda pick: (-sum(holds(pick, r, p) is False for r, p in PROFIT if r in pick and all(
                k in pick or k not in order for _, k in p)), sum(o.score for o in pick.values())), reverse=True)
            beam = beam[:BEAM]
    best = max(beam, key=rank) if beam else {}
    agreed: Set[str] = set()
    for result, parts in PROFIT:
        if holds(best, result, parts):
            agreed.add(result)
            agreed.update(k for _, k in parts)        # one not read at all is nil, or the sum would not hold
            if result == "profit_before_tax" and "total_income" not in best:
                agreed.update(k for k in ("revenue", "other_income") if k in best)
    return best, agreed
