"""Journal lines for the reports.

The trial balance, balance sheet and income split each read much of one book's ledger, and the Finix dashboard asks for
all of them (and four AI panels) at once. Here they share one read of the whole book, kept until the ledger changes,
and pick their own lines out of it.
"""
from __future__ import annotations

from backend import client_list_cache as read_cache

_RANGE = {"$gte": lambda a, b: a >= b, "$lte": lambda a, b: a <= b, "$gt": lambda a, b: a > b, "$lt": lambda a, b: a < b}


def _picker(query: dict):
    """A test for one line, or None when the query asks for something this module does not understand."""
    tests = []
    for field, want in query.items():
        if field == "company_id" and isinstance(want, str) and want:
            continue
        if field == "account_id" and isinstance(want, dict) and set(want) == {"$in"}:
            wanted = set(want["$in"])
            tests.append(lambda line, wanted=wanted: line.get("account_id") in wanted)
        elif field == "entry_date" and isinstance(want, dict) and set(want) <= set(_RANGE) and all(
                isinstance(v, str) for v in want.values()):
            for op, limit in want.items():
                tests.append(lambda line, op=op, limit=limit: isinstance(line.get("entry_date"), str)
                             and _RANGE[op](line["entry_date"], limit))
        else:
            return None
    if not (isinstance(query.get("company_id"), str) and query["company_id"]):
        return None
    return lambda line: all(test(line) for test in tests)


async def journal_lines(db, query: dict) -> list:
    pick = _picker(query)
    if pick is None:                    # "All companies" and anything unusual: ask the database as before
        return await read_cache.rows(db, "journal_lines", query, {"_id": 0})
    book = await read_cache.rows(db, "journal_lines", {"company_id": query["company_id"]}, {"_id": 0})
    return [line for line in book if pick(line)]
