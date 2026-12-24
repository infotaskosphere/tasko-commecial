"""Is this company already saved? Judged on tax identity first, the name last.

Same GSTIN: the same registration. Same PAN: the same legal entity, unless the two carry different GSTINs (one
entity registered in two states). Same name: a duplicate only when neither PAN nor GSTIN tells the two apart, so
two real businesses with one name can both be saved.
"""
import re

_WORDS = (("private limited", "pvt ltd"), ("limited liability partnership", "llp"), ("limited", "ltd"), ("&", " and "))


def _name(value) -> str:
    text = str(value or "").lower()
    for long, short in _WORDS:
        text = text.replace(long, short)
    return re.sub(r"[^a-z0-9]", "", text)


def _code(value) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _ids(company) -> tuple:
    gstin = _code(company.get("gstin"))
    pan = _code(company.get("pan")) or (gstin[2:12] if len(gstin) == 15 else "")
    return gstin, pan


def duplicate_reason(new: dict, others: list) -> str | None:
    """Why ``new`` may not be saved beside ``others``, or None."""
    gstin, pan = _ids(new)
    name = _name(new.get("name"))
    for row in others:
        if new.get("id") and row.get("id") == new.get("id"):
            continue
        other_gstin, other_pan = _ids(row)
        label = f'"{row.get("name")}"'
        if gstin and gstin == other_gstin:
            return f"GSTIN {gstin} is already saved for {label}."
        different_gstin = bool(gstin and other_gstin and gstin != other_gstin)
        if pan and pan == other_pan and not different_gstin:
            return f"PAN {pan} is already saved for {label}. Another registration of it needs its own GSTIN on both."
        different_entity = different_gstin or bool(pan and other_pan and pan != other_pan)
        if name and name == _name(row.get("name")) and not different_entity:
            return (f"{label} is already saved. If this is a different business, enter its PAN or GSTIN "
                    "(the saved company needs one too).")
    return None
