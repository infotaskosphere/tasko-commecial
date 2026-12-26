"""The building blocks of LexDraft's ready-made drafts.

A draft is text with named boxes: ``{monthly_rent}`` in a clause becomes a box "Monthly rent" on the screen and a
blank line on the page until it is filled. Only what changes from one office or client to another is a box; the rest
of the wording is fixed. ``{x_words}`` is written from ``{x}`` by itself (amounts in words).

The wording is our own. It is a starting draft, to be read against the facts and the law before anybody signs.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

BOX = re.compile(r"\{([a-z0-9_]+)\}")

# clauses most agreements share; a draft asks for one by name, "@disputes"
SHARED: Dict[str, str] = {
    "term": "Term|This Agreement comes into force on {start_date} and remains in force for {term_period}, unless it "
            "is ended earlier as provided in it. It may be renewed only by a written agreement signed by the parties.",
    "termination": "Termination|Either party may end this Agreement by giving the other {notice_days} days' written "
                   "notice. Either party may end it at once by written notice if the other commits a material breach and "
                   "does not remedy it within {cure_days} days of being called upon to do so, or becomes insolvent, or "
                   "stops carrying on business. Ending this Agreement does not affect rights and liabilities that have "
                   "already arisen, or provisions that by their nature continue.",
    "confidentiality": "Confidentiality|Each party shall keep confidential all information of a business, financial or "
                       "technical nature received from the other, use it only for this Agreement, and not disclose it "
                       "except to its own staff and advisers who need it and are bound to keep it confidential, or where "
                       "the law requires. This does not apply to information that is public otherwise than by breach of "
                       "this clause. This obligation continues for {secrecy_years} years after this Agreement ends.",
    "indemnity": "Indemnity|Each party shall indemnify the other against all claims, losses, damages, costs and "
                 "expenses arising from its breach of this Agreement, its negligence or wilful default, or its "
                 "contravention of any law.",
    "taxes": "Taxes|All amounts stated are exclusive of goods and services tax, which shall be paid in addition "
             "against a proper tax invoice. Tax shall be deducted at source wherever the law requires, and the party "
             "deducting it shall give the certificate for it within the time allowed by law.",
    "force": "Force majeure|Neither party is liable for delay or failure caused by events beyond its reasonable "
             "control, such as natural calamity, fire, epidemic, war, riot, strike not limited to its own staff, or an "
             "order of Government, if it informs the other promptly and resumes performance as soon as it can. If the "
             "event continues for more than {force_days} days, either party may end this Agreement by written notice.",
    "notices": "Notices|A notice under this document must be in writing and delivered by hand, speed post, "
               "registered post, courier or e-mail to the address of the other party given above, or another address "
               "that it has notified in writing.",
    "disputes": "Disputes|The parties shall first try to settle any dispute arising out of or connected with this "
                "document by discussion between their authorised representatives. A dispute not settled within thirty "
                "days shall be referred to arbitration by a sole arbitrator appointed by agreement of the parties, or "
                "failing agreement as the law provides, under the Arbitration and Conciliation Act, 1996. The seat of "
                "arbitration is {city} and the language is English. The award is final and binding.",
    "law": "Governing law and jurisdiction|This document is governed by the laws of India. Subject to the clause on "
           "disputes, the courts at {city} have exclusive jurisdiction.",
    "general": "General|This document contains the whole agreement of the parties on its subject and replaces earlier "
               "understandings. It may be changed only in writing signed by the parties. If any provision is found "
               "invalid, the rest continues in force. A delay in enforcing a right is not a waiver of it. No party may "
               "assign its rights or duties without the written consent of the others, except as stated here.",
    "relationship": "Relationship of the parties|The parties deal with each other on a principal-to-principal basis. "
                    "Nothing here creates a partnership, joint venture or employment between them, and neither may bind "
                    "the other except as expressly stated here.",
}

LABELS: Dict[str, str] = {
    "place": "Place of execution", "date": "Date of execution", "city": "City for arbitration and courts",
    "start_date": "Start date", "term_period": "Term (for example, 2 years)", "notice_days": "Notice to terminate (days)",
    "cure_days": "Days to remedy a breach", "secrecy_years": "Years confidentiality continues",
    "force_days": "Force majeure limit (days)",
    "price_amount": "Price (Rs.)", "monthly_amount": "Monthly amount (Rs.)", "tm_class": "Trade mark class",
    "residuary_name": "Who gets the rest of the property", "guardian_name": "Guardian for minor children",
    "agm_months": "AGM within (months of the year end)", "rera_number": "RERA registration number",
    "patent_no": "Patent number", "sanction_no": "Sanction letter number", "licence_no": "Licence number",
    "flat_no": "Flat number", "survey_no": "Survey / plot number", "serial_no": "Serial / chassis number",
    "registration_no": "Registration number", "guarantee_no": "Guarantee number", "policy_no": "Policy number",
    "certificate_no": "Certificate number",
}
# what a box holds, told from the end of its name
UNITS = {"_amount": " (Rs.)", "_rate": " (per cent)", "_days": " (days)", "_months": " (months)"}


def label_of(key: str) -> str:
    for end, unit in UNITS.items():
        if key.endswith(end):
            return key[:-len(end)].replace("_", " ").capitalize() + unit
    return key.replace("_", " ").capitalize()
DEFAULTS: Dict[str, str] = {"notice_days": "30", "cure_days": "30", "secrecy_years": "3", "force_days": "90"}

PARTY_TYPES = ["Individual", "Proprietorship", "Partnership firm", "Company", "LLP", "Trust", "Society"]


class Draft:
    """One ready-made document."""

    def __init__(self, key: str, group: str, title: str, *, style: str = "agreement", heading: str = "",
                 parties: Sequence[str] = (), recitals: Sequence[str] = (), clauses: Sequence[str] = (),
                 schedule: Sequence[str] = (), witnesses: bool = True, note: str = "",
                 labels: Optional[Dict[str, str]] = None, defaults: Optional[Dict[str, str]] = None,
                 intro: str = "", closing: str = ""):
        self.key, self.group, self.title, self.style = key, group, title, style
        self.heading = (heading or title).upper()
        # "seller:Vendor" — the key of the boxes and the name the party goes by in the wording
        self.parties: List[Tuple[str, str]] = [tuple(p.split(":", 1)) for p in parties]  # type: ignore[misc]
        self.recitals = list(recitals)
        self.clauses: List[Tuple[str, str]] = []
        for clause in clauses:
            text = SHARED[clause[1:]] if clause.startswith("@") else clause
            head, _, body = text.partition("|")
            self.clauses.append((head, body) if body else ("", head))
        self.schedule: List[Tuple[str, str]] = [tuple(row.split("|", 1)) for row in schedule]  # type: ignore[misc]
        self.witnesses, self.note = witnesses, note
        self.intro, self.closing = intro, closing
        self.labels, self.defaults = labels or {}, defaults or {}

    def texts(self) -> List[str]:
        out = [self.intro, *self.recitals]
        out += [body for _, body in self.clauses]
        out += [row[1] for row in self.schedule]
        out.append(self.closing)
        return out

    def boxes(self) -> List[Dict[str, str]]:
        """The boxes in the order they first appear, with their labels and usual values."""
        seen: List[str] = []
        opening = [] if self.style in ("clauses", "letter") or (self.style == "plain" and not self.witnesses) else ["place", "date"]
        for key in opening + [k for t in self.texts() for k in BOX.findall(t)]:
            if key.endswith("_words") and key[:-6]:
                key = key[:-6]
            if key not in seen:
                seen.append(key)
        return [{"key": k, "label": self.labels.get(k) or LABELS.get(k) or label_of(k),
                 "default": self.defaults.get(k, DEFAULTS.get(k, "")),
                 "kind": "date" if k == "date" or k.endswith("_date") else
                         "long" if k.endswith(("_list", "_details", "_property", "_description")) or k in ("property", "business")
                         else "text"}
                for k in seen]


def property_schedule(what: str = "property") -> List[str]:
    """The description every paper about land or a building ends with."""
    return [f"Description of the {what}|{{property}}", "Survey / City survey / Plot No.|{survey_no}",
            "Area|{area}", "Village / Town and District|{village_district}", "On the East|{east}", "On the West|{west}",
            "On the North|{north}", "On the South|{south}"]
