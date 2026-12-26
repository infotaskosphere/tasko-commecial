"""The full wording of every ready-made resolution of ROC Sphere, as it appears in a certified true copy.

Written from the Companies Act, 2013 and its Rules. {name} is a detail asked for on screen; one left empty prints as
a ruled blank. Check the Articles and the facts of the company before signing.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

BLANK = "__________"
ACT = "the Companies Act, 2013"


def _file(what: str = "the necessary e-forms and returns") -> str:
    return (f"RESOLVED FURTHER THAT any Director or the Company Secretary of the Company be and is hereby authorised to "
            f"sign and file {what} with the Registrar of Companies, to make the entries in the statutory registers, and "
            "to do all such acts, deeds and things as may be necessary to give effect to this resolution.")


DO = ("RESOLVED FURTHER THAT any Director or the Company Secretary of the Company be and is hereby authorised to do all "
      "such acts, deeds and things, and to sign all such documents, as may be necessary to give effect to this resolution.")


def _officer(role: str, rules: str, extra: str = "") -> List[str]:
    return [f"RESOLVED THAT pursuant to section 203 of {ACT} and {rules} of the Companies (Appointment and "
            f"Remuneration of Managerial Personnel) Rules, 2014, {{person_name}} be and is "
            f"hereby appointed as {role} of the Company, being a Key Managerial Personnel, with effect from "
            f"{{effective_date}}, at a remuneration of Rs. {{remuneration}} per annum and on the other terms placed before "
            f"the Board{extra}.",
            _file("Form DIR-12 and such other forms as are required")]


def _note(subject: str, verb: str = "be and is hereby noted and taken on record") -> str:
    return f"RESOLVED THAT {subject} {verb}."


# key: (heading of the resolution, paragraphs)
FORMATS: Dict[str, tuple] = {
    "routine_opening_bank_account": ("Opening of a {account_type} with {bank_name}", [
        "RESOLVED THAT a {account_type} be opened in the name of the Company with {bank_name}, {branch} Branch (the "
        "\"Bank\"), and that the Bank be and is hereby authorised to honour all cheques, bills of exchange, promissory "
        "notes and other negotiable instruments, and all instructions for the payment, transfer or withdrawal of funds, "
        "including instructions given through the Bank's internet banking or other electronic channels, signed, drawn, "
        "accepted, made or given on behalf of the Company by {operating_instruction} the following authorised "
        "signatories, whether the account is in credit or overdrawn:\n{authorised_signatories}",
        "RESOLVED FURTHER THAT {authorised_person}, be and is hereby authorised to sign and submit the account opening "
        "form and the other documents required by the Bank, to furnish the KYC documents of the Company and of the "
        "authorised signatories, to apply for internet banking and other banking services with user rights consistent "
        "with this resolution, and to do all such acts, deeds and things as may be necessary to give effect to this "
        "resolution.",
        "RESOLVED FURTHER THAT a copy of this resolution certified by any Director or the Company Secretary of the "
        "Company be furnished to the Bank, and that the Bank may act on it until it receives written notice of its "
        "modification or revocation signed by any Director or the Company Secretary of the Company."]),
    "appointment_md": ("Appointment of {person_name} as Managing Director", [
        f"RESOLVED THAT pursuant to sections 196, 197, 198 and 203 of {ACT}, read with Schedule V and rule 8 of the "
        "Companies (Appointment and Remuneration of Managerial Personnel) Rules, 2014, and subject to the Articles of "
        "Association, the approval of the members at the next general meeting and such other approvals as "
        "may be required, {person_name} (DIN: {din}) be and is hereby appointed as Managing Director of the Company for "
        "a period of {term} with effect from {effective_date}, at a remuneration of Rs. {remuneration} per annum and on "
        "the other terms placed before the Board.",
        _file("Form DIR-12, Form MR-1 where applicable and such other forms as are required")]),
    "reappointment_md": ("Re-appointment of {person_name} as Managing Director", [
        f"RESOLVED THAT pursuant to sections 196, 197, 198 and 203 of {ACT}, read with Schedule V and the Rules made "
        "thereunder, and subject to the approval of the members at the next general meeting, {person_name} (DIN: {din}) "
        "be and is hereby re-appointed as Managing Director of the Company for a further period of {term} with effect "
        "from {effective_date}, at a remuneration of Rs. {remuneration} per annum and on the other terms placed before "
        "the Board.",
        _file("Form MR-1 where applicable and such other forms as are required")]),
    "appointment_cfo": ("Appointment of {person_name} as Chief Financial Officer", _officer("Chief Financial Officer", "rule 8")),
    "appointment_cs": ("Appointment of {person_name} as Company Secretary", _officer(
        "Company Secretary", "rules 8 and 8A", ", the appointee holding membership number {membership_number} of the Institute of Company Secretaries of India")),
    "financial_statements": ("Approval of the financial statements for the year ended {fy_end}", [
        f"RESOLVED THAT pursuant to sections 129, 133 and 134 of {ACT} and the Rules made thereunder, the Balance Sheet "
        "as at {fy_end}, the Statement of Profit and Loss and the Cash Flow Statement, where applicable, for the year "
        "ended on that date, together with the notes forming part of them, placed before the Board, be and are hereby "
        "approved, and be initialled by the Chairman for identification.",
        "RESOLVED FURTHER THAT the financial statements be signed on behalf of the Board in accordance with section "
        "134(1) and be submitted to the Statutory Auditor for the report thereon.", DO]),
    "statutory_auditor_report": ("Statutory Auditor's Report for the year ended {fy_end}", [
        _note("the report of {auditor_name}, Statutory Auditor, on the financial statements of the Company for the "
              "financial year ended {fy_end}, placed before the Board,"),
        "RESOLVED FURTHER THAT the explanations of the Board on every qualification, reservation, adverse remark or "
        "disclaimer, if any, be included in the Board's Report under section 134(3)(f) of the Companies Act, 2013."]),
    "secretarial_auditor": ("Appointment of Secretarial Auditor for {financial_year}", [
        f"RESOLVED THAT pursuant to section 204 of {ACT} and rule 9 of the Companies (Appointment and Remuneration of "
        "Managerial Personnel) Rules, 2014, {auditor_name}, Company Secretary in practice, be and is hereby appointed as "
        "Secretarial Auditor of the Company for the financial year {financial_year}, at a remuneration of Rs. "
        "{remuneration} plus applicable taxes and out-of-pocket expenses.", _file("Form MGT-14 where applicable")]),
    "internal_auditor": ("Appointment of Internal Auditor for {financial_year}", [
        f"RESOLVED THAT pursuant to section 138 of {ACT} and rule 13 of the Companies (Accounts) Rules, 2014, "
        "{auditor_name} be and is hereby appointed as Internal Auditor of the Company for the financial year "
        "{financial_year}, at a remuneration of Rs. {remuneration} plus applicable taxes, and that the scope, "
        "periodicity and methodology of the internal audit be as placed before the Board.", DO]),
    "interim_dividend": ("Declaration of interim dividend", [
        f"RESOLVED THAT pursuant to section 123(3) of {ACT} and the Rules made thereunder, an interim dividend of Rs. "
        "{dividend_per_share} per equity share of Rs. {face_value} each, for the financial year {financial_year}, be and "
        "is hereby declared out of the profits available for distribution, payable to the members whose names appear in "
        "the Register of Members on {record_date}.",
        "RESOLVED FURTHER THAT a separate bank account be opened in the name of the Company with {bank_name}, {branch} "
        "Branch, that the amount of the dividend be deposited in it within five days from the date of this resolution, "
        "and that the dividend be paid within thirty days from that date.", DO]),
    "recommend_final_dividend": ("Recommendation of final dividend", [
        f"RESOLVED THAT pursuant to section 123 of {ACT} and the Rules made thereunder, a final dividend of Rs. "
        "{dividend_per_share} per equity share of Rs. {face_value} each for the financial year {financial_year} be and "
        "is hereby recommended for declaration by the members at the ensuing Annual General Meeting, payable to the "
        "members whose names appear in the Register of Members on {record_date}.", DO]),
    "csr1": ("Filing of Form CSR-1", [
        f"RESOLVED THAT pursuant to section 135 of {ACT} and rule 4 of the Companies (Corporate Social Responsibility "
        "Policy) Rules, 2014, the Company do apply for registration as an implementing agency for Corporate Social "
        "Responsibility activities by filing Form CSR-1.",
        "RESOLVED FURTHER THAT {authorised_person} be and is hereby authorised to sign and file Form CSR-1, with the "
        "documents required, and to do all such acts, deeds and things as may be necessary to give effect to this "
        "resolution."]),
    "csr_policy_adoption": ("Adoption of the Corporate Social Responsibility Policy", [
        f"RESOLVED THAT pursuant to section 135 of {ACT} and the Companies (Corporate Social Responsibility Policy) "
        "Rules, 2014, and on the recommendation of the CSR Committee where one is required, the Corporate Social "
        "Responsibility Policy placed before the Board be and is hereby approved and adopted with effect from "
        "{effective_date}.",
        "RESOLVED FURTHER THAT the contents of the policy be disclosed in the Board's Report and placed on the website "
        "of the Company, if any.", DO]),
    "csr_policy_amendment": ("Amendment of the Corporate Social Responsibility Policy", [
        f"RESOLVED THAT pursuant to section 135 of {ACT} and the Companies (Corporate Social Responsibility Policy) "
        "Rules, 2014, the amendments to the Corporate Social Responsibility Policy of the Company placed before the "
        "Board be and are hereby approved with effect from {effective_date}.",
        "RESOLVED FURTHER THAT the amended policy be disclosed in the Board's Report and placed on the website of the "
        "Company, if any.", DO]),
    "shareholders_agreement": ("Approval of the Shareholders' Agreement", [
        "RESOLVED THAT the draft Shareholders' Agreement to be entered into between the Company and {counterparty}, "
        "placed before the Board and initialled by the Chairman for identification, be and is hereby approved, subject "
        "to the approval of the members and such alterations of the Articles of Association as may be required.",
        "RESOLVED FURTHER THAT {authorised_person} be and is hereby authorised to negotiate, settle and execute the "
        "agreement and all connected documents on behalf of the Company.", DO]),
    "section_186_investment_loan_guarantee": ("{transaction_type} under section 186", [
        f"RESOLVED THAT pursuant to section 186 of {ACT} and the Rules made thereunder, consent of the Board, with all "
        "the directors present at the meeting agreeing, be and is hereby accorded to make a {transaction_type} of Rs. "
        "{amount} to or in favour of {recipient}, for the purpose of {purpose}, on the terms placed before the Board, "
        "the aggregate being within the limits laid down in section 186(2).",
        "RESOLVED FURTHER THAT the particulars be entered in the register in Form MBP-2 and disclosed in the financial "
        "statements.", DO]),
    "section_186_excess": ("Transaction exceeding the limits of section 186 - members' approval", [
        f"RESOLVED THAT subject to the approval of the members by a Special Resolution under section 186(3) of {ACT}, "
        "consent of the Board be and is hereby accorded to make a {transaction_type} of Rs. {amount} to or in favour of "
        "{recipient}, which together with those already made exceeds the limits laid down in section 186(2).",
        "RESOLVED FURTHER THAT the said proposal be placed before the members at a general meeting, and that the draft "
        "notice and explanatory statement placed before the Board be and are hereby approved.", DO]),
    "conversion_private": ("Conversion of the Company into a private company", [
        f"RESOLVED THAT pursuant to sections 13, 14 and 18 of {ACT} and the Rules made thereunder, and subject to the "
        "approval of the members by a Special Resolution and of the Regional Director, approval of the Board be and is "
        "hereby accorded to convert the Company from a public limited company into a private limited company, to change "
        "its name by inserting the word 'Private' before the word 'Limited', and to alter its Memorandum and Articles of "
        "Association accordingly.",
        _file("Form MGT-14, the application to the Regional Director and Form INC-27")]),
    "registered_office_shift": ("Shifting of the registered office", [
        f"RESOLVED THAT pursuant to section 12 of {ACT} and rules 25 and 27 of the Companies (Incorporation) Rules, 2014, "
        "the registered office of the Company be shifted from {old_address} to {new_address} with effect from "
        "{effective_date}, subject to the approval of the members and of any authority where the law requires it.",
        _file("Form INC-22 within thirty days, with the proof of the new address,")]),
    "borrowing_180": ("Borrowing under section 180(1)(c)", [
        f"RESOLVED THAT pursuant to sections 179(3)(d) and 180(1)(c) of {ACT}, and subject to the approval of the members "
        "by a Special Resolution where it applies to the Company, consent of the Board be and is hereby accorded to "
        "borrow from time to time, with or without security, sums which, together with the money already borrowed (apart "
        "from temporary loans obtained from the Company's bankers in the ordinary course of business), may exceed the "
        "aggregate of its paid-up share capital, free reserves and securities premium, provided that the total "
        "outstanding at any time shall not exceed Rs. {amount}.", _file("Form MGT-14 where applicable")]),
    "related_party_transaction": ("Related party transaction with {related_party}", [
        f"RESOLVED THAT pursuant to sections 177 and 188 of {ACT} and rule 15 of the Companies (Meetings of Board and "
        "its Powers) Rules, 2014, consent of the Board be and is hereby accorded to the Company to enter into the "
        "following transaction with {related_party}: {nature_of_transaction}, for a value of Rs. {amount} and a period "
        "of {term}, on an arm's length basis and on the terms placed before the Board.",
        "RESOLVED FURTHER THAT it is recorded that no interested director took part in the discussion or voting on this "
        "item, and that the particulars be entered in the register in Form MBP-4 and reported in Form AOC-2.", DO]),
    "policy_approval": ("Adoption of the {policy_name}", [
        "RESOLVED THAT the {policy_name} placed before the Board be and is hereby approved and adopted with effect from "
        "{effective_date}.",
        "RESOLVED FURTHER THAT {authorised_person} be and is hereby authorised to circulate and implement the policy.", DO]),
    "policy_amendment": ("Amendment of the {policy_name}", [
        "RESOLVED THAT the amendments to the {policy_name} placed before the Board be and are hereby approved with "
        "effect from {effective_date}, and that the amended policy supersede the earlier one.", DO]),
    "compliance_certificate": ("Compliance certificate for {period}", [
        _note("the compliance certificate for {period}, placed before the Board,"),
        "RESOLVED FURTHER THAT the action points arising from it be attended to by the officers concerned."]),
    "investments_borrowings_guarantees": ("Review of investments, borrowings, guarantees and application of funds", [
        _note("the statement of investments, borrowings, guarantees, securities given, sale of assets and sources and "
              "application of funds for {period}, placed before the Board,")]),
    "secretarial_compliance": ("Secretarial compliance review for {period}", [
        _note("the report on the statutory and secretarial compliance of the Company for {period}, placed before the Board,"),
        "RESOLVED FURTHER THAT the action points identified be followed up by the Company Secretary or the officer "
        "responsible."]),
    "share_transfer": ("Transfer of shares", [
        f"RESOLVED THAT pursuant to section 56 of {ACT} and the Articles of Association, the transfer of {{number_of_shares}} "
        "equity shares of Rs. {face_value} each, bearing distinctive numbers {distinctive_numbers}, from "
        "{transferor} to {transferee}, supported by the duly stamped instrument of transfer in Form SH-4, be and is "
        "hereby approved.",
        "RESOLVED FURTHER THAT the name of the transferee be entered in the Register of Members, that the share "
        "certificate be endorsed or issued in the name of the transferee within the time laid down, and that any "
        "Director or the Company Secretary be and is hereby authorised to sign it."]),
    "grant_leave": ("Leave of absence", [
        "RESOLVED THAT leave of absence be and is hereby granted to {person_name}, who has expressed inability to attend "
        "this meeting."]),
    "take_note_previous_minutes": ("Minutes of the previous meeting", [
        _note("the minutes of the meeting of the Board held on {previous_meeting_date}, circulated to the directors and "
              "signed by the Chairman,", "be and are hereby noted and taken on record")]),
    "director_interest_disclosure": ("Disclosure of interest by directors", [
        _note(f"the disclosures of concern or interest received from the directors in Form MBP-1 pursuant to section 184(1) "
              f"of {ACT} for the financial year {{financial_year}}, placed before the Board,", "be and are hereby noted and taken on record"),
        "RESOLVED FURTHER THAT the particulars be entered in the register kept under section 189.", _file("Form MGT-14 where applicable")]),
    "register_contracts": ("Register of contracts in which directors are interested", [
        _note(f"the register of contracts and arrangements in which directors are interested, kept in Form MBP-4 under "
              f"section 189 of {ACT} and placed before the meeting,"),
        "RESOLVED FURTHER THAT the register be signed by the directors present."]),
    "independent_director_declaration": ("Declaration of independence", [
        _note(f"the declaration given by {{person_name}}, Independent Director, under section 149(7) of {ACT} that the "
              "criteria of independence in section 149(6) are met,"),
        "RESOLVED FURTHER THAT the Board is of the opinion that the director fulfils those criteria and is independent "
        "of the management."]),
    "committee_minutes": ("Minutes of committee meetings", [
        _note("the minutes of the meetings of the {committee_name} held on {previous_meeting_date}, circulated to the "
              "directors,", "be and are hereby noted and taken on record")]),
    "circulation_resolution": ("Resolution passed by circulation", [
        _note(f"the resolution on {{subject}}, passed by circulation on {{resolution_date}} under section 175 of {ACT},",
              "be and is hereby noted and made part of the minutes of this meeting")]),
    "action_taken_report": ("Action taken report", [
        _note("the report of the action taken on the decisions of the earlier meetings, placed before the Board,"),
        "RESOLVED FURTHER THAT the pending action points be completed by the officers responsible and reported at the "
        "next meeting."]),
    "audited_financials_and_auditor_report": ("Audited financial statements and Auditor's Report for the year ended {fy_end}", [
        f"RESOLVED THAT pursuant to section 134 of {ACT}, the audited financial statements of the Company for the "
        "financial year ended {fy_end}, together with the report of {auditor_name}, Statutory Auditor, thereon, be and "
        "are hereby considered and taken on record.",
        "RESOLVED FURTHER THAT the financial statements be placed before the members at the Annual General Meeting and "
        "be filed with the Registrar of Companies in Form AOC-4 after their adoption.", DO]),
    "related_party_omnibus": ("Omnibus approval of related party transactions", [
        f"RESOLVED THAT pursuant to sections 177 and 188 of {ACT} and the Rules made thereunder, approval be and is "
        "hereby accorded to the transactions with {related_party} of the nature of {nature_of_transaction}, up to Rs. "
        "{amount} during the financial year {financial_year}, on an arm's length basis and in the ordinary course of "
        "business, subject to review every quarter.", DO]),
    "material_assets": ("{purchase_or_sale} of {asset_description}", [
        "RESOLVED THAT consent of the Board be and is hereby accorded for the {purchase_or_sale} of {asset_description} "
        "for a consideration of Rs. {amount} from or to {counterparty}, on the terms placed before the Board, subject to "
        "section 180(1)(a) of the Companies Act, 2013 where it applies.",
        "RESOLVED FURTHER THAT {authorised_person} be and is hereby authorised to negotiate and execute the agreements, "
        "deeds and other documents for the transaction.", DO]),
    "kmp_remuneration": ("Remuneration of {person_name}", [
        f"RESOLVED THAT pursuant to sections 197 and 203 of {ACT} and Schedule V, where applicable, and subject to such "
        "approval of the members as may be required, the remuneration of Rs. {remuneration} per annum payable to "
        "{person_name}, {designation}, with effect from {effective_date}, on the terms placed before the Board, be and "
        "is hereby approved.", _file()]),
    "any_other_business": ("{subject}", [
        "RESOLVED THAT with the permission of the Chairman and the consent of the majority of the directors present, the "
        "matter relating to {subject} be taken up, and that {decision}.", DO]),
    # ── General meetings ───────────────────────────────────────────────
    "members_adoption_financials": ("Adoption of financial statements (Ordinary Resolution)", [
        "RESOLVED THAT the audited financial statements of the Company for the financial year ended {fy_end}, together "
        "with the reports of the Board of Directors and of the Auditor thereon, be and are hereby received, considered "
        "and adopted."]),
    "agm_dividend": ("Declaration of dividend (Ordinary Resolution)", [
        f"RESOLVED THAT pursuant to section 123 of {ACT}, a dividend of Rs. {{dividend_per_share}} per equity share of Rs. "
        "{face_value} each for the financial year {financial_year}, as recommended by the Board, be and is hereby "
        "declared, payable to the members whose names appear in the Register of Members on {record_date}."]),
    "agm_retiring_director": ("Re-appointment of {person_name}, retiring by rotation (Ordinary Resolution)", [
        f"RESOLVED THAT pursuant to section 152(6) of {ACT}, {{person_name}} (DIN: {{din}}), who retires by rotation at "
        "this meeting and, being eligible, offers himself / herself for re-appointment, be and is hereby re-appointed as "
        "a Director of the Company."]),
    "agm_auditor_reappointment": ("Re-appointment of Statutory Auditor (Ordinary Resolution)", [
        f"RESOLVED THAT pursuant to sections 139 and 142 of {ACT} and the Companies (Audit and Auditors) Rules, 2014, "
        "{auditor_name}, Chartered Accountants (Firm Registration No. {firm_registration_number}), be and are hereby "
        "re-appointed as Statutory Auditors of the Company to hold office from the conclusion of this Annual General "
        "Meeting until the conclusion of the Annual General Meeting to be held in {end_year}, at a remuneration of Rs. "
        "{remuneration} plus applicable taxes and out-of-pocket expenses.", _file("Form ADT-1")]),
    "agm_appointment_director": ("Appointment of {person_name} as Director (Ordinary Resolution)", [
        f"RESOLVED THAT pursuant to sections 152 and 160 of {ACT} and the Rules made thereunder, {{person_name}} (DIN: "
        "{din}), who has given consent in Form DIR-2 and a declaration of not being disqualified, be and is hereby "
        "appointed as a Director of the Company with effect from {effective_date}.", _file("Form DIR-12")]),
    "agm_regularisation_additional_director": ("Appointment of {person_name} as Director (Ordinary Resolution)", [
        f"RESOLVED THAT pursuant to sections 152 and 161(1) of {ACT}, {{person_name}} (DIN: {{din}}), who was appointed "
        "by the Board as an Additional Director and holds office up to the date of this meeting, be and is hereby "
        "appointed as a Director of the Company.", _file("Form DIR-12")]),
    "agm_remuneration": ("Approval of managerial remuneration (Special Resolution)", [
        f"RESOLVED THAT pursuant to sections 196, 197 and 198 of {ACT}, read with Schedule V, consent of the members be "
        "and is hereby accorded to the payment of a remuneration of Rs. {remuneration} per annum to {person_name}, "
        "{designation}, with effect from {effective_date}, on the terms set out in the explanatory statement.", _file()]),
    "agm_special_business_authorisation": ("{business_description}", [
        "RESOLVED THAT consent of the members be and is hereby accorded to {business_description}, as set out in the "
        "notice of this meeting and the explanatory statement annexed to it.", DO]),
    "agm_alteration_articles": ("Alteration of the Articles of Association (Special Resolution)", [
        f"RESOLVED THAT pursuant to section 14 of {ACT} and the Rules made thereunder, the Articles of Association of the "
        "Company be and are hereby altered as follows: {alteration}.", _file("Form MGT-14 within thirty days")]),
    "agm_alteration_memorandum": ("Alteration of the Memorandum of Association (Special Resolution)", [
        f"RESOLVED THAT pursuant to section 13 of {ACT} and the Rules made thereunder, and subject to the approvals "
        "required by law, the Memorandum of Association of the Company be and is hereby altered as follows: "
        "{alteration}.", _file("Form MGT-14 within thirty days")]),
    "agm_related_party": ("Related party transaction with {related_party} (Ordinary Resolution)", [
        f"RESOLVED THAT pursuant to section 188 of {ACT} and rule 15 of the Companies (Meetings of Board and its Powers) "
        "Rules, 2014, consent of the members be and is hereby accorded to the transaction with {related_party}, being "
        "{nature_of_transaction}, for a value of Rs. {amount} and a period of {term}, on the terms set out in the "
        "explanatory statement.",
        "RESOLVED FURTHER THAT it is recorded that no member who is a related party to the transaction voted on this "
        "resolution where the law so requires.", DO]),
    "audit_committee_rpt_omnibus": ("Omnibus approval of related party transactions by the Audit Committee", [
        f"RESOLVED THAT pursuant to section 177(4)(iv) of {ACT} and rule 6A of the Companies (Meetings of Board and its "
        "Powers) Rules, 2014, omnibus approval of the Audit Committee be and is hereby granted to transactions with "
        "{related_party} of the nature of {nature_of_transaction}, up to Rs. {amount} during the financial year "
        "{financial_year}, the approval being valid for not more than one year.", DO]),
}

LABELS = {
    "account_type": "Type of account", "bank_name": "Name of the bank", "branch": "Branch",
    "operating_instruction": "How the signatories operate the account (e.g. any one of)",
    "authorised_signatories": "Authorised signatories (one per line, with designation)",
    "authorised_person": "Person authorised to act (name and designation)",
    "person_name": "Name of the person", "din": "DIN", "term": "Period (e.g. five years)",
    "effective_date": "Effective from", "remuneration": "Remuneration (Rs.)", "membership_number": "ICSI membership number",
    "fy_end": "Financial year ended (date)", "auditor_name": "Name of the auditor", "financial_year": "Financial year",
    "dividend_per_share": "Dividend per share (Rs.)", "face_value": "Face value per share (Rs.)", "record_date": "Record date",
    "counterparty": "Other party", "transaction_type": "Loan / guarantee / security / investment", "amount": "Amount (Rs.)",
    "recipient": "In favour of", "purpose": "Purpose", "old_address": "Present address", "new_address": "New address",
    "related_party": "Name of the related party", "nature_of_transaction": "Nature of the transaction",
    "policy_name": "Name of the policy", "period": "Period covered", "number_of_shares": "Number of shares",
    "distinctive_numbers": "Distinctive numbers", "transferor": "Transferor", "transferee": "Transferee",
    "previous_meeting_date": "Date of that meeting", "committee_name": "Name of the committee", "subject": "Subject",
    "resolution_date": "Date it was passed", "purchase_or_sale": "Purchase or sale", "asset_description": "The asset",
    "designation": "Designation", "decision": "What was decided", "firm_registration_number": "Firm registration number",
    "end_year": "AGM year the term ends", "business_description": "The business", "alteration": "The alteration",
}

_HOLE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def apply(templates: List[Dict[str, Any]]) -> None:
    """Put the full wording on the ready-made drafts."""
    for template in templates:
        found = FORMATS.get(template["key"])
        if not found:
            continue
        template["title"], template["resolution"] = found[0], "\n\n".join(found[1])
        holes = _HOLE.findall(template["title"] + " " + template["resolution"] + " " + template.get("agenda", ""))
        template["fields"] = {k: LABELS.get(k, k.replace("_", " ").capitalize()) for k in dict.fromkeys(holes)}


def paragraphs(text: str) -> List[str]:
    """A resolution as it is printed: one entry per paragraph, inside quotes, opening with RESOLVED THAT."""
    body = _HOLE.sub(BLANK, str(text or "")).strip().strip('“”"').strip()
    if not body:
        body = BLANK
    if not body.upper().startswith("RESOLVED"):
        body = f"RESOLVED THAT {body}"
    parts = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    if parts[-1][-1] not in ".:":
        parts[-1] += "."
    parts[0] = "“" + parts[0]
    parts[-1] += "”"
    return parts
