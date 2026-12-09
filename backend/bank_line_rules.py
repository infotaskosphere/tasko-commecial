"""Recognise the lines a bank writes by itself on a statement (charges, interest).

A line the bank originates has no invoice or bill to match, so before this module it was parked in
Suspense and had to be reclassified by hand every month. These are standing, unambiguous entries:

  * bank charges / fees              (debit)   -> expense head "Bank Charges"
  * interest credited by the bank    (credit)  -> income head "Interest Income"
  * interest / loan interest debited (debit)   -> expense head "Interest ..."  (suggested only)
  * GST on bank charges              (debit)   -> suggested only (input-credit treatment is the
                                                  company's choice, so it is never posted blindly)

Only the first two are posted automatically (and only when the company's chart of accounts has a
matching head); everything else stays a suggestion for a person to confirm.
Payments to a party (UPI / NEFT / IMPS / RTGS ... "school fee", "legal charges") are never treated
as bank-originated: those lines start with the transfer channel.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

_TRANSFER_PREFIX = re.compile(r"^\s*(upi|neft|imps|rtgs|ach|nach|ecs|mmt|bil|inb|ib|fund transfer|trf|tpt|by transfer|to transfer|clg|chq paid|cheque paid)\b", re.I)
_LOAN_WORDS = re.compile(r"\b(loan|emi|overdraft|\bod\b|cc a/c|cash credit|housing|mortgage)\b", re.I)

_CHARGE = re.compile(
    r"\b(chrgs?|chgs?|charges?|charged|fees?|penalty|penal|commission|service tax|sms alert|sms banking|"
    r"atm (wdl|withdrawal|txn|usage)|min(imum)?\.? ?(avg\.?|average)? ?bal|amc|folio|stop payment|"
    r"cheque (book|return)|chq (book|return|ret)|inward return|outward return|ecs return|nach return|"
    r"debit card (fee|annual)|annual (fee|maintenance)|locker rent|processing fee|non ?maintenance)\b", re.I)
_GST_ON_CHARGES = re.compile(r"\b(gst|igst|cgst|sgst|ugst|service tax|cess)\b", re.I)
_INT_CREDIT = re.compile(
    r"\b(int\.? ?(pd|paid|credit(ed)?|cr)|interest ?(paid|credit(ed)?|cr|on (sb|savings?|fd|deposit))|credit interest|"
    r"sb int|savings? (a/c )?int|int on (sb|savings?|fd)|quarterly int|qtr int)\b", re.I)
_INT_DEBIT = re.compile(
    r"\b(int\.? ?(coll(ected)?|debit(ed)?|dr|charged|recd)|interest ?(debit(ed)?|dr|charged|collected|on (od|loan|overdraft))|"
    r"od int|loan int|emi int)\b", re.I)


def classify_bank_line(description: str, debit: float, credit: float) -> Optional[Dict]:
    """Category of a bank-originated line, or None. See the module docstring for the rules."""
    text = re.sub(r"\s+", " ", str(description or "")).strip()
    if not text:
        return None
    is_debit = float(debit or 0) > 0 and not float(credit or 0) > 0
    is_credit = float(credit or 0) > 0 and not float(debit or 0) > 0
    if not (is_debit or is_credit):
        return None
    transfer = bool(_TRANSFER_PREFIX.match(text))

    if is_credit and not _LOAN_WORDS.search(text) and _INT_CREDIT.search(text) and not transfer:
        return {"category": "interest_income", "kind": "revenue", "label": "Bank interest credited",
                "head_keywords": ["interest income", "interest received", "interest on", "bank interest", "interest"],
                "auto": True}
    if is_debit and not transfer:
        if _INT_DEBIT.search(text):
            return {"category": "interest_expense", "kind": "expense", "label": "Interest debited by bank",
                    "head_keywords": ["interest expense", "interest paid", "interest on loan", "interest"], "auto": False}
        if _GST_ON_CHARGES.search(text) and re.search(r"\b(charges?|chgs?|chrgs?|fees?|on)\b", text, re.I):
            return {"category": "gst_on_charges", "kind": "expense", "label": "GST on bank charges",
                    "head_keywords": ["gst on bank", "input gst", "input tax", "bank charge"], "auto": False}
        if _CHARGE.search(text):
            return {"category": "bank_charges", "kind": "expense", "label": "Bank charges",
                    "head_keywords": ["bank charge", "bank fee", "bank service", "bank commission", "bank"], "auto": True}
    return None


def pick_head(rule: Dict, coa: List[dict]) -> Optional[dict]:
    """Best chart-of-accounts head for a rule: the first keyword (most specific first) found in a
    head's name; interest income must be an income head, charges/interest expense an expense head."""
    want = rule.get("kind")

    def _type_ok(c: dict) -> bool:
        t = str(c.get("type") or c.get("account_type") or c.get("category") or "").lower()
        if not t:
            return True
        if want == "revenue":
            return any(w in t for w in ("income", "revenue"))
        return any(w in t for w in ("expense", "cost"))

    for kw in rule.get("head_keywords", []):
        for c in coa:
            name = str(c.get("name") or "").lower()
            if kw in name and _type_ok(c) and str(c.get("code") or "") != "9998":
                return c
    return None
