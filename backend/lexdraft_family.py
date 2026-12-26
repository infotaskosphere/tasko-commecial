"""LexDraft: powers of attorney, wills and family papers, firms, trusts and societies, and dispute resolution."""
from __future__ import annotations

from backend.lexdraft_kit import Draft

A = "Power of Attorney"
W = "Wills & Family"
F = "Firm, Trust & Society"
R = "Dispute Resolution"
COMMON = ["@notices", "@disputes", "@law", "@general"]
POA_NOTE = ("Execute before a Notary; register where it authorises sale or other dealing in immovable property. A power "
            "of attorney does not itself transfer title.")


def poa(key, title, parties, powers, recitals=(), note=POA_NOTE, labels=None):
    return Draft(key, A, title, style="poa", heading=title if title.lower().startswith(("general", "special", "power")) else
                 f"Power of attorney: {title}", parties=parties, recitals=recitals, witnesses=True,
                 clauses=[*powers,
                          "To sign, verify and file applications, affidavits, declarations and receipts needed for any "
                          "of these purposes, and to appear before any authority.",
                          "I agree to ratify and confirm all lawful acts done by my Attorney under this power, which "
                          "remains in force until revoked in writing."], note=note, labels=labels or {})


def firm(key, title, heading, recitals, clauses, note, **kw):
    return Draft(key, F, title, style="deed", heading=heading, parties=["first:First Partner", "second:Second Partner",
                                                                       *kw.pop("extra_parties", [])],
                 recitals=recitals, clauses=clauses, note=note, **kw)


FIRM_STAMP = ("Stamp as a partnership instrument under the State Stamp Act. Register the change with the Registrar of "
              "Firms; an unregistered firm cannot sue on contracts (section 69, Partnership Act, 1932).")

DRAFTS = [
    poa("poa_general", "General power of attorney", ["principal:Principal", "attorney:Attorney"], [
        "To manage, let and maintain my properties, collect rents and pay taxes and charges.",
        "To operate my bank accounts, deposit and withdraw money and sign cheques, as my banker permits.",
        "To deal with income-tax, GST, municipal, electricity and other authorities in my name.",
        "To institute, defend and compromise legal proceedings and engage advocates.",
        "To enter into contracts in the ordinary course of my affairs: {powers_details}."],
        labels={"powers_details": "Other powers, if any"}),
    poa("poa_sale", "Special power of attorney to execute a sale deed", ["principal:Principal", "attorney:Attorney"], [
        "To execute a sale deed of my property, {property}, in favour of {buyer_name} for Rs. {price_amount}, and to "
        "present it for registration and admit its execution.",
        "To receive the sale price only by cheque or bank transfer payable to me.",
        "To hand over possession and original papers on receipt of the full price."],
        note=POA_NOTE + " A power to sell must be registered in several States."),
    poa("poa_firm", "Power of attorney by a firm to its manager", ["principal:Partnership Firm", "attorney:Manager"], [
        "To carry on the day-to-day business of the firm, buy and sell goods and sign invoices and orders.",
        "To operate the firm's bank accounts up to Rs. {limit_amount} at a time.",
        "To appear before tax, labour and other authorities and file returns.",
        "To recover debts, issue notices and conduct cases for the firm."],
        recitals=["All partners of the firm have agreed to this appointment."]),
    poa("poa_branch_manager", "Power of attorney by a company to its branch manager",
        ["principal:Company", "attorney:Branch Manager"], [
            "To manage the Company's branch at {premises}, employ junior staff within the sanctioned strength and grant "
            "leave.",
            "To sign quotations, orders, invoices and contracts up to Rs. {limit_amount} each.",
            "To operate the branch bank account as authorised by the Board.",
            "To represent the Company before local authorities and courts and sign pleadings."],
        recitals=["The Board of the Company authorised this power by its resolution dated {resolution_date}."]),
    poa("poa_court", "Power of attorney for a court case", ["principal:Principal", "attorney:Attorney"], [
        "To conduct the case {case_number} before {court_name} on my behalf.",
        "To sign and verify pleadings, petitions, applications and affidavits, and to file documents.",
        "To engage and instruct advocates, sign vakalatnamas, give evidence of facts within the attorney's knowledge, "
        "and receive copies and money under a decree.",
        "To compromise the case only with my written consent."],
        note="An attorney cannot depose to facts known only to the principal. Stamp and notarise."),
    poa("poa_company_agent", "Power of attorney by a company to its agent", ["principal:Company", "attorney:Agent"], [
        "To do, for the Company, the following: {powers_details}.",
        "To sign documents and receive papers in connection with it, up to Rs. {limit_amount}."],
        recitals=["The Board of the Company authorised this power by its resolution dated {resolution_date}."]),
    poa("poa_development", "Power of attorney for development of property", ["principal:Owner", "attorney:Developer"], [
        "To apply for and obtain sanction of plans and all permissions for developing {property}.",
        "To engage architects and contractors, and apply for water, electricity and drainage connections.",
        "To execute agreements for sale of only the developer's share under the development agreement dated "
        "{original_date}.",
        "To register the project under RERA and appear before the authorities."],
        note=POA_NOTE + " It should be read with and limited to the development agreement."),
    Draft("poa_revocation", A, "Revocation of power of attorney", style="deed", heading="Deed of revocation of power of attorney",
          parties=["principal:Principal", "attorney:Attorney"],
          recitals=["By a power of attorney dated {original_date}, {registration_details}, the Principal appointed the "
                    "Attorney for {purpose}."],
          clauses=[
              "Revocation|The Principal revokes and cancels the said power with effect from today. The Attorney has no "
              "authority to act under it from the time this revocation is communicated.",
              "Return|The Attorney shall return the original power and all papers and give an account of acts done.",
              "Past acts|Acts lawfully done before the revocation remain valid.",
          ],
          note="Serve it on the Attorney, give public notice, and register it if the power was registered. A power "
               "coupled with an interest cannot be revoked to the attorney's prejudice (section 202, Contract Act)."),
    poa("poa_substitute", "Appointment of a replacement attorney", ["principal:Principal", "attorney:New Attorney"], [
        "To do all that was authorised to {earlier_attorney} by my power of attorney dated {original_date}, which stands "
        "revoked from today.", "To act on these powers: {powers_details}."]),

    Draft("will", W, "Last will and testament", style="will", heading="Last will and testament", parties=["testator:Testator"],
          clauses=[
              "I revoke all earlier wills and codicils. This is my last will.",
              "I appoint {executor_name} as the executor, and {alternate_executor} if the first cannot act.",
              "My debts, funeral expenses and taxes shall be paid first out of my estate.",
              "I give the following: {bequest_details}.",
              "I give all the rest of my property, wherever it is, to {residuary_name}.",
              "If any of my children is a minor when the gift takes effect, I appoint {guardian_name} as guardian.",
              "I make this will of my own free will, in sound health and mind, without any pressure.",
          ],
          note="Sign before two witnesses who are not beneficiaries; both sign in your presence (section 63, Indian "
               "Succession Act, 1925). Registration is optional. A medical certificate of capacity helps for an elderly "
               "testator.", labels={"bequest_details": "Specific gifts (who receives what)"}),
    Draft("codicil", W, "Codicil (substituting a trustee or executor)", style="will", heading="Codicil",
          parties=["testator:Testator"],
          clauses=[
              "This is a codicil to my will dated {original_date}.",
              "In place of {earlier_attorney}, named in that will as executor or trustee, I appoint {new_trustee_name}, "
              "who has all the powers and duties given to the person replaced.",
              "I make the following other changes: {change_details}.",
              "In all other respects I confirm my will.",
          ],
          note="Sign and attest exactly as a will.",
          labels={"earlier_attorney": "Person being replaced", "change_details": "Other changes (or 'none')"},
          defaults={"change_details": "none"}),
    Draft("will_muslim", W, "Will under Muslim law", style="will", heading="Will (wasiyat)", parties=["testator:Testator"],
          clauses=[
              "I am a Muslim governed by Muslim personal law, and this is my will.",
              "My funeral expenses and debts, including any unpaid mehr of Rs. {mehr_amount}, shall be paid first.",
              "Out of not more than one-third of what remains, I give: {bequest_details}.",
              "The rest of my estate shall devolve on my heirs according to the law of inheritance that applies to me.",
              "A bequest exceeding one-third, or to an heir, takes effect only as far as my heirs consent as the law "
              "requires.",
              "I appoint {executor_name} as executor.",
          ],
          note="Rules differ between Sunni and Shia law; have it checked for the testator's school."),
    Draft("adoption_deed", W, "Adoption deed (Hindu law)", style="deed", heading="Deed of adoption",
          parties=["natural:Natural Parents or Guardian", "adoptive:Adoptive Parents"],
          recitals=["{child_name}, born on {birth_date}, is the {child_relation} of the Natural Parents.",
                    "The Adoptive Parents are Hindus capable of adopting, and the giving and taking in adoption took "
                    "place on {adoption_date} with the ceremonies usual to them."],
          clauses=[
              "Giving and taking|The Natural Parents have given and the Adoptive Parents have taken the child in adoption, "
              "with intent to transfer the child from the family of birth to the adoptive family.",
              "Status|From the date of adoption the child is the child of the Adoptive Parents for all purposes, subject "
              "to section 12 of the Hindu Adoptions and Maintenance Act, 1956.",
              "No payment|No payment or reward has been given or received for the adoption (section 17).",
              "Consent|The consent of every person whose consent is needed, including the spouse, has been obtained.",
              "Property|Property already vested in the child remains the child's, subject to obligations attached to it.",
          ],
          note="Only for Hindus, Buddhists, Jains and Sikhs under the 1956 Act. Register the deed. Other adoptions go "
               "through CARA under the Juvenile Justice Act, 2015."),
    Draft("maintenance_agreement", W, "Maintenance agreement (husband and wife)", parties=["husband:Husband", "wife:Wife"],
          recitals=["The parties were married on {marriage_date} and are living separately by mutual consent since "
                    "{separation_date}."],
          clauses=[
              "Maintenance|The {payer} shall pay Rs. {monthly_amount} a month to the other by the {due_day}, rising by "
              "{increase_rate} per cent every year.",
              "Children|The children {child_details} live with {custody_name}; the other may meet them as agreed: "
              "{visitation_details}. Their education and medical costs are borne: {expense_details}.",
              "Property|Household articles and jewellery are divided as follows: {asset_list}.",
              "Rights of the court|This agreement does not take away any right or power of a court to grant or change "
              "maintenance or custody, in the interest of the child above all.",
              "Reconciliation|If the parties live together again this agreement ends.",
              "@notices", "@law", "@general"],
          note="Attest and notarise; it can be filed in a mutual consent petition.",
          labels={"payer": "Who pays (Husband / Wife)", "child_details": "Children (names and ages, or 'none')"},
          defaults={"payer": "Husband", "due_day": "5th", "increase_rate": "5"}),
    Draft("family_settlement", W, "Family settlement among heirs", style="deed", heading="Deed of family settlement",
          parties=["first:First Party", "second:Second Party", "third:Third Party"],
          recitals=["{owner_name} died on {death_date} leaving the parties as heirs and the property described in the "
                    "Schedule.",
                    "To keep peace in the family and avoid litigation the parties have settled their claims."],
          clauses=[
              "Settlement|The property is held and divided as follows: {allotment_details}.",
              "Release|Each party gives up every claim to what is allotted to another.",
              "Acknowledgement|The parties have settled this freely, after full disclosure.",
              "Mutation|All shall sign what is needed to record the property in the names of those who take it.",
          ],
          schedule=["Property of the deceased|{property_list}"],
          note="A deed that itself divides immovable property needs registration; a memorandum recording an earlier oral "
               "settlement may not. Take advice on stamp duty."),

    firm("partnership_deed", "Partnership deed", "Deed of partnership", [
        "The parties have agreed to carry on business in partnership on the terms below."],
        [
            "Name and business|The firm is {firm_name} and carries on the business of {business} at {premises}.",
            "Commencement and duration|The partnership begins on {start_date} and is at will.",
            "Capital|The First Partner contributes Rs. {first_capital_amount} and the Second Partner Rs. "
            "{second_capital_amount}. Interest on capital is {interest_rate} per cent a year, within the limit the "
            "income-tax law allows.",
            "Profit and loss|Profits and losses are shared {first_share} per cent and {second_share} per cent.",
            "Remuneration|Working partners {working_partners} receive remuneration within the limits allowed by the "
            "income-tax law, computed as: {remuneration_details}.",
            "Management and banking|Both partners manage the business. Bank accounts are operated by {operation_terms}.",
            "Accounts|Books are kept at the place of business and closed on 31 March.",
            "Restrictions|No partner shall without the other's consent borrow in the firm's name, give a guarantee, admit "
            "a partner, sell firm property or compete with the firm.",
            "Retirement and death|A partner may retire on {notice_days} days' notice. Death or retirement does not dissolve "
            "the firm if others continue; the outgoing partner's share is valued on the books with goodwill as agreed.",
            "Dissolution|On dissolution the assets are applied in the order section 48 of the Indian Partnership Act, "
            "1932 sets out.",
            "@disputes", "@law", "@general"],
        FIRM_STAMP, defaults={"interest_rate": "12", "operation_terms": "either partner singly", "notice_days": "90",
                              "working_partners": "(both partners)"}),
    firm("partnership_amendment", "Deed modifying partnership", "Deed of amendment of partnership", [
        "The parties carry on {firm_name} under a partnership deed dated {original_date}.", "They wish to change its terms."],
        [
            "Amendment|From {effective_date} the deed is changed as follows: {change_details}.",
            "Other terms|All other terms of the original deed continue.",
            "Registration|The change shall be notified to the Registrar of Firms."], FIRM_STAMP),
    firm("partnership_admission", "Deed admitting a new partner", "Deed of admission of a partner", [
        "The First and Second Partners carry on {firm_name} under a deed dated {original_date}.",
        "They have agreed to admit the Incoming Partner."],
        [
            "Admission|The Incoming Partner is admitted from {effective_date}.",
            "Capital|The Incoming Partner brings capital of Rs. {capital_amount}.",
            "New shares|Profits and losses are shared: {share_details}.",
            "Earlier liabilities|The Incoming Partner is not liable for acts of the firm before admission.",
            "Goodwill|Goodwill is treated as follows: {goodwill_terms}.",
            "Other terms|The original deed applies to all three, as changed here."], FIRM_STAMP,
        extra_parties=["incoming:Incoming Partner"]),
    firm("partnership_retirement", "Deed of retirement", "Deed of retirement from partnership", [
        "The parties carried on {firm_name} under a deed dated {original_date}.", "The First Partner wishes to retire."],
        [
            "Retirement|The First Partner retires from {effective_date}, and the others continue the business.",
            "Settlement|The share of the retiring partner is settled at Rs. {price_amount} (Rupees {price_amount_words} "
            "only), payable: {payment_details}.",
            "Release|The retiring partner has no further claim in the firm, its assets or name.",
            "Indemnity|The continuing partners indemnify the retiring partner against liabilities of the firm, except "
            "those listed: {liability_details}.",
            "Public notice|Public notice of retirement shall be given as section 32 of the Partnership Act requires, "
            "failing which liability to third parties continues."], FIRM_STAMP,
        defaults={"liability_details": "none"}),
    firm("partnership_dissolution", "Deed of dissolution", "Deed of dissolution of partnership", [
        "The parties carried on {firm_name} under a deed dated {original_date}, and have agreed to dissolve it."],
        [
            "Dissolution|The firm stands dissolved from {effective_date}.",
            "Accounts|Accounts are drawn up to that date and audited if either partner asks.",
            "Winding up|Assets are realised and applied to debts, partners' loans and capital, and the balance shared in "
            "the profit ratio.",
            "Division|The assets taken over by each partner are: {allotment_details}.",
            "Authority|A partner may act for the firm only to wind up its affairs.",
            "Books|The books are kept by {custodian_name} and open to the other.",
            "Public notice|Public notice of dissolution shall be given under section 45."], FIRM_STAMP),
    Draft("aop_agreement", F, "Association of persons agreement", heading="Agreement of association of persons",
          parties=["first:First Member", "second:Second Member"],
          recitals=["The members wish to execute together {purpose} as an association of persons."],
          clauses=[
              "Name and object|The association is {association_name}, formed for {purpose}.",
              "Shares|Income, expenses and losses are shared {first_share} per cent and {second_share} per cent, which are "
              "determinate.",
              "Contributions|{contribution_details}.",
              "Management|The members act through {custodian_name} as manager, with limits agreed in writing.",
              "Accounts and tax|The association keeps separate books, obtains its own PAN and files its returns.",
              "Ending|It ends on completion of the object, or by agreement.",
              "@disputes", "@law", "@general"],
          note="Tax treatment differs from a partnership; take advice before signing."),
    Draft("trust_charitable", F, "Public charitable trust deed", style="deed", heading="Deed of trust",
          parties=["settlor:Settlor", "trustee:Trustees"],
          recitals=["The Settlor wishes to create a public charitable trust and has set apart Rs. {corpus_amount} for it."],
          clauses=[
              "Creation|The Settlor transfers Rs. {corpus_amount} (Rupees {corpus_amount_words} only) to the Trustees to "
              "hold on the trusts of this deed.",
              "Name and office|The trust is {trust_name}, with its office at {premises}.",
              "Objects|The objects are: {object_details}. The benefit is for the public without distinction of religion, "
              "caste or creed, and no part is for private profit.",
              "Trustees|There shall be between {min_trustees} and {max_trustees} trustees. A vacancy is filled by the "
              "continuing trustees.",
              "Powers|The Trustees may receive donations, invest as the income-tax law permits, buy, lease and sell "
              "property for the objects, employ staff and open bank accounts.",
              "Meetings|The Trustees meet at least {meeting_count} times a year; decisions are by majority.",
              "Accounts|Proper accounts are kept and audited every year and returns filed.",
              "Irrevocable|The trust is irrevocable. No trustee takes remuneration except reimbursement of expenses or "
              "fair payment for professional work.",
              "Amendment|The objects may not be changed except as the law and the income-tax conditions of registration "
              "permit, and with the permission of the competent authority where needed.",
              "Dissolution|On dissolution the property goes to a trust with similar objects, never to the Settlor or "
              "Trustees."],
          note="Register the deed; register the trust under the State Public Trusts Act where one applies, and apply for "
               "income-tax registration (12A / 80G or their current equivalent).",
          defaults={"min_trustees": "3", "max_trustees": "7", "meeting_count": "4"}),
    Draft("trust_temple", F, "Religious trust deed (temple)", style="deed", heading="Trust deed for a temple",
          parties=["settlor:Settlor", "trustee:Trustees"],
          recitals=["The Settlor wishes to establish and maintain a temple of {deity_name} at {premises}."],
          clauses=[
              "Endowment|The Settlor dedicates to the trust the property: {property}, and Rs. {corpus_amount}.",
              "Purpose|The income is used to build and maintain the temple, perform worship and festivals, and for "
              "charity connected with it: {object_details}.",
              "Worship|Worship follows the custom of {custom_name}; the public may offer worship.",
              "Trustees|The Trustees manage the trust; succession to a vacancy is: {succession_details}.",
              "Priest|The Trustees appoint and may remove the priest for good cause.",
              "Accounts|Offerings are recorded, accounts audited yearly.",
              "Inalienability|The endowed immovable property shall not be sold or mortgaged except for necessity and with "
              "such sanction as the law requires."],
          note="State religious endowment or public trust laws may require registration."),
    Draft("trust_private", F, "Private family trust deed", style="deed", heading="Deed of private trust",
          parties=["settlor:Settlor", "trustee:Trustees"],
          recitals=["The Settlor wishes to provide for the beneficiaries named below."],
          clauses=[
              "Trust property|The Settlor transfers to the Trustees: {asset_list}.",
              "Beneficiaries and shares|The beneficiaries are: {beneficiary_details}.",
              "Application|The Trustees apply income and capital for the beneficiaries as follows: {distribution_details}.",
              "Powers|The Trustees have the powers of the Indian Trusts Act, 1882 and may invest, sell and re-invest.",
              "Revocability|The trust is {revocable_terms}.",
              "Duration|The trust ends {end_terms}, when the property goes to the beneficiaries.",
              "Trustees' duties|They act with the care of a prudent person, keep accounts and give them to beneficiaries."],
          note="A trust of immovable property must be registered (section 5, Indian Trusts Act). Take tax advice.",
          defaults={"revocable_terms": "irrevocable"}),
    Draft("society_moa", F, "Charitable society: memorandum of association", style="plain",
          heading="Memorandum of association of a society", witnesses=True,
          clauses=[
              "Name|The name of the society is {society_name}.",
              "Office|Its registered office is at {premises}.",
              "Objects|The objects are: {object_details}. The income and property are applied only to the objects; no "
              "part is paid as dividend or profit to members.",
              "Governing body|The first governing body, with names, addresses, occupations and posts, is: {member_list}.",
              "Desire to be registered|We, the undersigned, desire to form a society under the Societies Registration Act, "
              "1860 (or the State law) in pursuance of this memorandum: {subscriber_list}.",
          ],
          note="At least seven members sign. File with the Registrar of Societies along with the rules.",
          labels={"member_list": "Governing body (one per line)", "subscriber_list": "Subscribers (one per line)"}),
    Draft("society_rules", F, "Charitable society: rules and regulations", style="plain",
          heading="Rules and regulations of the society", witnesses=False,
          clauses=[
              "Name|These are the rules of {society_name}.",
              "Membership|Any person above 18 who accepts the objects may apply; the governing body admits members on "
              "payment of the subscription of Rs. {subscription_amount} a year.",
              "Cessation|Membership ends on death, resignation, non-payment for a year, or removal for conduct against the "
              "society after a hearing.",
              "General body|It meets once a year within {agm_months} months of the year end on {notice_days} days' notice; "
              "quorum is {quorum_count} members.",
              "Governing body|It has {board_size} members elected for {term_years} years, with a President, Secretary and "
              "Treasurer.",
              "Meetings|The governing body meets at least once a quarter.",
              "Powers and duties|The Secretary keeps records and calls meetings; the Treasurer keeps accounts.",
              "Funds|Money is kept in a bank in the society's name, operated by any two of the three officers.",
              "Audit|Accounts are audited every year and filed as required.",
              "Suits|The society sues and is sued in the name of the President or Secretary.",
              "Amendment|The rules may be amended by three-fifths of members at a special general meeting.",
              "Dissolution|It may be dissolved as section 13 of the Act provides; surplus goes to a similar society, not "
              "to members.",
          ],
          note="Three members certify the copy filed with the Registrar.",
          defaults={"agm_months": "6", "notice_days": "14", "board_size": "7", "term_years": "3", "quorum_count": "one third of"}),

    Draft("arbitration_sole", R, "Reference to a sole arbitrator", heading="Agreement of reference to a sole arbitrator",
          parties=["first:First Party", "second:Second Party"],
          recitals=["Disputes have arisen between the parties about {dispute_details}."],
          clauses=[
              "Reference|The disputes are referred to {arbitrator_name} as sole arbitrator under the Arbitration and "
              "Conciliation Act, 1996.",
              "Disclosure|The arbitrator shall give the written disclosure section 12 requires.",
              "Procedure|The arbitrator decides the procedure after hearing both; the seat is {city} and the language "
              "English.",
              "Time|The award is to be made within twelve months from completion of pleadings, extendable as section 29A "
              "allows.",
              "Fees|Fees of Rs. {fee_amount} and costs are shared equally unless the award says otherwise.",
              "Award|The award is final and binding, subject to section 34.",
          ],
          note="Stamp as an agreement. The arbitrator must not have a disqualifying relationship (Seventh Schedule)."),
    Draft("arbitration_panel", R, "Reference to a panel of arbitrators", heading="Agreement of reference to arbitrators",
          parties=["first:First Party", "second:Second Party"],
          recitals=["Disputes have arisen between the parties about {dispute_details}."],
          clauses=[
              "Reference|The First Party appoints {first_arbitrator} and the Second Party {second_arbitrator} as "
              "arbitrators, who shall appoint a third to preside within thirty days.",
              "Procedure|The tribunal decides by majority. The seat is {city} and the language English.",
              "Time and fees|The award is made within the time section 29A allows. Each party bears its arbitrator's fee "
              "and half the presiding arbitrator's.",
              "Award|The award is final and binding, subject to section 34.",
          ],
          note="Stamp as an agreement."),
    Draft("arbitration_clause", R, "Model arbitration clauses", style="clauses", heading="Model arbitration clauses",
          witnesses=False,
          clauses=[
              "Ad hoc, sole arbitrator|Any dispute arising out of or in connection with this contract shall be settled by "
              "arbitration by a sole arbitrator appointed by agreement, under the Arbitration and Conciliation Act, 1996. "
              "The seat of arbitration is {city}; the language is English.",
              "Ad hoc, three arbitrators|Any dispute shall be decided by three arbitrators: one appointed by each party "
              "and the third by those two, under the Arbitration and Conciliation Act, 1996, seated at {city}.",
              "Institutional|Any dispute shall be referred to arbitration administered by {arbitration_institution} under "
              "its rules in force, seated at {city}.",
              "Fast track|The parties agree that the arbitration shall follow the fast track procedure of section 29B.",
          ],
          note="Name the seat clearly; it decides which court supervises."),
    Draft("conciliation_clause", R, "Model conciliation clauses", style="clauses", heading="Model conciliation clauses",
          witnesses=False,
          clauses=[
              "Conciliation first|A dispute arising out of this contract shall first be referred to conciliation by a "
              "conciliator agreed by the parties. If it is not settled within {conciliation_days} days, either party may "
              "go to arbitration under this contract.",
              "Confidentiality|Views expressed and proposals made in conciliation shall not be used in any later "
              "proceeding.",
          ],
          note="Conciliation is now covered largely by the Mediation Act, 2023 as it comes into force.",
          defaults={"conciliation_days": "60"}),
    Draft("mediation_clause", R, "Model mediation clauses", style="clauses", heading="Model mediation clauses",
          witnesses=False,
          clauses=[
              "Mediation before proceedings|Before starting arbitration or a suit, a party shall refer the dispute to "
              "mediation by {arbitration_institution} under the Mediation Act, 2023. If it is not settled within "
              "{conciliation_days} days, either party may proceed.",
              "Urgent relief|This does not stop a party from seeking urgent interim relief from a court or tribunal.",
          ],
          note="The Mediation Act, 2023 is being brought into force in parts; check which provisions apply.",
          defaults={"conciliation_days": "60"}, labels={"arbitration_institution": "Mediation service provider"}),
    Draft("mediation_agreement", R, "Mediation agreement", parties=["first:First Party", "second:Second Party"],
          recitals=["A dispute exists about {dispute_details}, and the parties wish to resolve it by mediation."],
          clauses=[
              "Appointment|The parties appoint {arbitrator_name} as mediator.",
              "Role|The mediator helps the parties reach their own settlement and imposes none.",
              "Good faith|The parties attend with authority to settle and take part in good faith.",
              "Confidentiality|What is said or produced in the mediation is confidential and not evidence elsewhere.",
              "Time and fees|The mediation is completed within {conciliation_days} days. The fee of Rs. {fee_amount} is "
              "shared equally.",
              "Settlement|A settlement is put in writing, signed by the parties and authenticated by the mediator.",
              "Rights|A party may leave after the first two sessions, and keeps the right to go to court or arbitration.",
          ],
          note="Stamp as an agreement. See the Mediation Act, 2023 for enforcement of mediated settlements.",
          defaults={"conciliation_days": "120"}, labels={"arbitrator_name": "Mediator"}),
]
