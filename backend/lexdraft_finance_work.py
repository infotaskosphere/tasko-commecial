"""LexDraft: banking and finance, and employment and labour papers.

Employment drafts follow the four labour codes in force from 21 November 2025.
"""
from __future__ import annotations

from backend.lexdraft_kit import Draft

B = "Banking & Finance"
E = "Employment & Labour"
COMMON = ["@notices", "@disputes", "@law", "@general"]
CODES = ("The Code on Wages, 2019, the Industrial Relations Code, 2020, the Code on Social Security, 2020 and the "
         "Occupational Safety, Health and Working Conditions Code, 2020 apply to this employment, and prevail over any "
         "term here that gives less than they do.")


def loan(key, title, heading, asset_label, extra_note):
    return Draft(
        key, B, title, heading=heading, parties=["borrower:Borrower", "lender:Lender"],
        recitals=[f"The Borrower has asked the Lender for a loan to buy the {asset_label} described in the Schedule, and "
                  "the Lender has sanctioned it on the security of that asset."],
        clauses=[
            "Loan|The Lender lends Rs. {loan_amount} (Rupees {loan_amount_words} only), paid to the seller of the asset.",
            "Repayment|The Borrower repays it with interest at {interest_rate} per cent a year in {instalment_count} "
            "equated monthly instalments of Rs. {instalment_amount}, beginning {first_instalment_date}.",
            "Hypothecation|The Borrower hypothecates the asset to the Lender as first charge for all money due. The asset "
            "stays in the Borrower's possession as the Lender's security.",
            "Borrower's covenants|The Borrower shall insure the asset with the Lender's interest noted, keep it in good "
            "condition, pay taxes, not sell or re-charge it, and allow inspection.",
            "Default|An unpaid instalment carries additional charges of {penal_rate} per cent a year on the overdue sum. "
            "On default continuing {cure_days} days after notice, the whole loan becomes due and the Lender may take "
            "possession lawfully and sell the asset, returning any surplus. No force or unlawful recovery practice shall "
            "be used.",
            "Release|On full repayment the Lender releases the charge and gives a no-dues certificate.",
            *COMMON],
        schedule=["Asset|{asset_description}", "Make, model, engine/chassis/serial number|{serial_no}", "Seller|{seller_name}"],
        note=extra_note, defaults={"penal_rate": "2"})


DRAFTS = [
    loan("loan_vehicle", "Vehicle loan cum hypothecation", "Loan cum hypothecation agreement for a vehicle", "vehicle",
         "Note the hypothecation on the registration certificate (Form 34, Motor Vehicles Act). A company borrower must "
         "file the charge in CHG-1."),
    loan("hypothecation_machinery", "Hypothecation of machinery", "Deed of hypothecation of machinery", "machinery",
         "A company borrower must file the charge with the Registrar in CHG-1 within 30 days; register with CERSAI."),
    Draft("bank_guarantee", B, "Bank guarantee", style="letter", heading="Bank guarantee", witnesses=False,
          intro="Guarantee No. {guarantee_no} dated {guarantee_date}\n\nTo,\n{beneficiary_name},\n{beneficiary_address}",
          clauses=[
              "In consideration of your agreeing with {applicant_name} (the Applicant) under {contract_reference}, we, "
              "{bank_name}, {branch_name} branch, irrevocably and unconditionally guarantee payment to you of any amount "
              "not exceeding Rs. {guarantee_amount} (Rupees {guarantee_amount_words} only).",
              "We shall pay on your first written demand stating that the Applicant has failed to perform, without demur "
              "and without your having to prove the default or first proceed against the Applicant.",
              "Our liability is not affected by any change in the contract, time given, or change in the constitution of "
              "the Applicant, you or us.",
              "This guarantee is valid until {expiry_date}. A claim must be received by us on or before {claim_date}. "
              "Thereafter our liability ceases.",
              "Courts at {city} have jurisdiction.",
          ],
          closing="For {bank_name}\n\n\n____________________\nAuthorised signatory",
          note="Issued by the bank on stamp paper; a claim period shorter than one year after the event of default is "
               "open to challenge under section 28 of the Contract Act."),
    Draft("promissory_note", B, "Promissory note", style="note", heading="Promissory note",
          parties=["obligor:Maker", "obligee:Payee"], witnesses=False,
          clauses=[
              "On demand, I promise to pay {payee_order} the sum of Rs. {loan_amount} (Rupees {loan_amount_words} only) "
              "with interest at {interest_rate} per cent a year from today until payment, for value received in cash "
              "or by transfer.",
          ],
          note="Affix revenue stamp as required by the Stamp Act and sign across it. A claim is normally barred after "
               "three years.", labels={"payee_order": "Payee's name (and 'or order')"}),
    Draft("personal_guarantee", B, "Personal guarantee", style="deed", heading="Deed of personal guarantee",
          parties=["surety:Guarantor", "lender:Lender"],
          recitals=["The Lender has agreed to grant {borrower_name} (the Borrower) facilities of up to Rs. "
                    "{loan_amount} on the Guarantor's personal guarantee."],
          clauses=[
              "Guarantee|The Guarantor guarantees to the Lender payment of all money due from the Borrower under the "
              "facilities, up to Rs. {limit_amount} with interest and costs, on first written demand.",
              "Continuing guarantee|This is a continuing guarantee and is not discharged by part payment or a temporary "
              "credit in the account.",
              "Co-extensive|The Guarantor's liability is co-extensive with the Borrower's, and the Lender may proceed "
              "against the Guarantor without first proceeding against the Borrower or the securities.",
              "Variation|The Guarantor consents to renewal, time and variation of the facilities, and waives the rights "
              "of a surety under sections 133 to 141 of the Indian Contract Act, 1872 to the extent the law allows.",
              "Revocation|The Guarantor may revoke the guarantee for future advances by written notice; liability for "
              "money already due continues.",
              "@notices", "@law",
          ],
          note="A guarantee by a director for the company's loan needs the company's approval under section 185/186 where "
               "relevant."),
    Draft("loan_agreement", B, "Loan agreement with a bank", heading="Loan agreement", parties=["borrower:Borrower", "lender:Bank"],
          recitals=["The Borrower has applied for a loan for {purpose}, and the Bank has sanctioned it by letter No. "
                    "{sanction_no} dated {sanction_date}."],
          clauses=[
              "Facility|The Bank grants a {facility_type} of Rs. {loan_amount} (Rupees {loan_amount_words} only).",
              "Interest|Interest is {interest_rate} per cent a year, linked to the Bank's benchmark, charged monthly on "
              "daily balances; changes are notified.",
              "Repayment|Repayment is: {repayment_details}. Prepayment charges, if any, follow the Reserve Bank's "
              "directions.",
              "Security|The facility is secured by: {security_details}.",
              "Covenants|The Borrower shall use the money only for the stated purpose, give accounts and stock "
              "statements, insure the security, and tell the Bank of any material change.",
              "Events of default|Non-payment, breach, false statement, insolvency or diminution of security make the "
              "whole amount due on demand.",
              "Credit information|The Borrower consents to the Bank sharing credit information as the law permits.",
              *COMMON],
          note="Use the bank's sanctioned terms; stamp as per the State and register any mortgage."),
    Draft("composition_deed", B, "Composition deed with creditors", style="deed", heading="Deed of composition with creditors",
          parties=["debtor:Debtor", "trustee:Trustee for Creditors"],
          recitals=["The Debtor is unable to pay the debts in full and the creditors listed in the Schedule have agreed "
                    "to accept a composition."],
          clauses=[
              "Composition|The creditors accept {composition_rate} paise in the rupee in full satisfaction of their "
              "debts, payable: {payment_details}.",
              "Assets|The Debtor conveys to the Trustee for distribution: {asset_list}.",
              "Forbearance|So long as payments are made, no creditor who signs shall sue or enforce the debt.",
              "Default|On default the creditors revert to their original rights, giving credit for money received.",
              "Release|On full payment the Debtor is discharged from the debts so compounded.",
              "Parties bound|Only creditors who sign this deed are bound. It does not affect proceedings under the "
              "Insolvency and Bankruptcy Code, 2016.",
          ],
          schedule=["Creditors and amounts|{creditor_list}"], note="Stamp as a composition deed; each creditor signs."),
    Draft("employment", E, "Employment agreement", parties=["employer:Employer", "employee:Employee"],
          recitals=["The Employer wishes to employ the Employee, who accepts on these terms. This agreement also serves as "
                    "the letter of appointment required by law."],
          clauses=[
              "Appointment|The Employee is employed as {designation} from {start_date} at {work_location}.",
              "Probation|The Employee is on probation for {probation_months} months, after which the appointment is "
              "confirmed in writing.",
              "Remuneration|The monthly wages are Rs. {monthly_amount} with the break-up: {salary_details}, paid by the "
              "{due_day} of the following month, after statutory deductions. Wages as defined in the Code on Wages shall "
              "not be less than half of total remuneration for statutory computations.",
              "Hours and leave|Working hours are {work_hours}, not exceeding 48 a week, with a weekly day off, holidays "
              "and leave as the law and the Employer's policy provide. Overtime is paid at twice the wage rate.",
              "Benefits|Provident fund, employees' state insurance, gratuity and maternity benefit apply as the law "
              "provides.",
              "Duties and confidentiality|The Employee shall devote full time to the job, follow lawful instructions and "
              "policies, and keep the Employer's information confidential during and after employment.",
              "Intellectual property|Work created in the course of employment belongs to the Employer.",
              "Workplace conduct|The Employer's policy under the Sexual Harassment of Women at Workplace (Prevention, "
              "Prohibition and Redressal) Act, 2013 applies.",
              "Termination|After probation either side may end the employment by {notice_days} days' notice or wages in "
              "lieu; during probation by {probation_notice_days} days. Dismissal for proven misconduct follows a fair "
              "inquiry. Full and final dues are paid within the time the Code on Wages requires.",
              "Statutory rights|" + CODES,
              "@disputes", "@law", "@general"],
          note="Give the employee a signed copy. A clause stopping work for a competitor after employment is void under "
               "section 27 of the Contract Act.",
          defaults={"probation_months": "6", "due_day": "7th", "probation_notice_days": "15",
                    "work_hours": "9.30 a.m. to 6.30 p.m., six days a week"}),
    Draft("nda_employee", E, "Employee non-disclosure agreement", parties=["employer:Employer", "employee:Employee"],
          recitals=["In the course of employment the Employee receives confidential information of the Employer."],
          clauses=[
              "Confidential information|It includes trade secrets, customer and supplier lists, prices, financial data, "
              "software, designs, plans, and personal data handled for the Employer.",
              "Obligation|The Employee shall not use or disclose it except for the job, and shall protect it with care, "
              "during employment and for {secrecy_years} years after, and trade secrets for as long as they stay secret.",
              "Exceptions|Information already public, lawfully known before, or required to be disclosed by law is "
              "excluded. Nothing restricts a report to an authority of unlawful conduct.",
              "Return|On leaving, the Employee returns all papers and devices and deletes copies.",
              "Non-solicitation|For {restraint_months} months after leaving the Employee shall not use confidential "
              "information to solicit the Employer's customers or staff.",
              "Remedies|The Employer may seek an injunction and damages for breach.",
              *COMMON],
          note="Stamp as an agreement.", defaults={"restraint_months": "12"}),
    Draft("compensation_agreement", E, "Compensation agreement", heading="Memorandum of agreement for compensation",
          parties=["employer:Employer", "employee:Employee or Dependant"],
          recitals=["On {incident_date} {incident_details}, in the course of employment."],
          clauses=[
              "Compensation|The Employer shall pay Rs. {price_amount} (Rupees {price_amount_words} only) as compensation "
              "for the injury, worked out as the Code on Social Security, 2020 provides.",
              "Payment|It is paid through the competent authority where the law requires, otherwise: {payment_details}.",
              "Medical expenses|The Employer also bears medical expenses of Rs. {medical_amount}.",
              "Registration|The agreement shall be sent to the competent authority for registration; it does not take "
              "away any right the law gives that cannot be waived.",
          ],
          note="Where the employee is covered by ESI, the claim lies with ESIC. A settlement below the statutory amount "
               "is not binding."),
    Draft("collective_bargaining", E, "Collective bargaining agreement",
          heading="Memorandum of settlement (collective bargaining)", parties=["employer:Management", "union:Workers' Union"],
          recitals=["The Union, being the negotiating union or council recognised under the Industrial Relations Code, "
                    "2020, placed a charter of demands dated {demand_date}, and the parties have negotiated a settlement."],
          clauses=[
              "Coverage|The settlement covers {coverage_details}.",
              "Wages and allowances|{wage_details}.",
              "Other conditions|{condition_details}.",
              "Productivity and discipline|The workers shall maintain normal production and discipline.",
              "No strike or lock-out|During the settlement neither side shall resort to strike or lock-out on matters "
              "settled here.",
              "Duration|The settlement operates from {start_date} for {term_period} and continues until ended by two "
              "months' written notice.",
              "Disputes on meaning|Differences about interpretation go to the grievance redressal committee and then to "
              "the authority under the Code.",
          ],
          note="Send copies to the conciliation officer and the appropriate Government within the time the Code and Rules "
               "prescribe.", labels={"wage_details": "Wage revision agreed", "condition_details": "Other terms agreed",
                                      "coverage_details": "Which workers and establishments"}),
    Draft("wage_agreement", E, "Wage agreement", parties=["employer:Employer", "union:Workers' Representatives"],
          recitals=["The parties have discussed revision of wages for {coverage_details}."],
          clauses=[
              "Revised wages|The revised wage structure from {start_date} is: {wage_details}.",
              "Allowances|{allowance_details}.",
              "Minimum wages|No worker shall be paid less than the minimum wage fixed under the Code on Wages, 2019, or "
              "the national floor wage.",
              "Arrears|Arrears are paid by {arrears_date}.",
              "Bonus|Bonus is payable as the Code on Wages provides.",
              "Duration|This agreement lasts {term_period}; no further wage demand is raised during it.",
              "@law", "@general"],
          note="Record it as a settlement under the Industrial Relations Code if it is to bind all workers."),
    Draft("employment_abroad", E, "Employment abroad agreement",
          heading="Agreement between employer and employee going abroad", parties=["employer:Employer", "employee:Employee"],
          recitals=["The Employer deputes the Employee to work in {country_name}."],
          clauses=[
              "Posting|The Employee serves as {designation} in {country_name} for {term_period} from {start_date}.",
              "Pay and allowances|Salary is {salary_details}, with overseas allowances: {allowance_details}.",
              "Travel and visa|The Employer pays visa, travel and return passage, and medical insurance abroad.",
              "Local law|The Employee follows the law of the host country; benefits are not less than it requires.",
              "Bond|The Employee shall serve the Employer for {service_months} months after return; on leaving earlier the "
              "Employee repays a proportionate part of the actual training and relocation cost, not more than Rs. "
              "{limit_amount}.",
              "Emigration|Where the Emigration Act, 1983 applies, clearance is obtained before departure.",
              "Repatriation|The Employer brings the Employee home on illness, war or end of service.",
              "@termination", *COMMON],
          note="A service bond is enforced only to the extent of reasonable loss.", defaults={"service_months": "24"}),
    Draft("arbitration_employees", E, "Employer and workers reference to arbitration",
          heading="Agreement to refer an industrial dispute to arbitration",
          parties=["employer:Employer", "union:Workers' Representatives"],
          recitals=["A dispute exists between the parties about: {dispute_details}."],
          clauses=[
              "Reference|The parties agree to refer the dispute to the voluntary arbitration of {arbitrator_name} under "
              "section 42 of the Industrial Relations Code, 2020.",
              "Terms of reference|The matters for decision are: {reference_details}.",
              "Representation|The Employer is represented by {employer_representative} and the workers by "
              "{worker_representative}.",
              "Award|The award is made within {award_months} months and is binding on both.",
              "Status quo|Neither side resorts to strike or lock-out while the reference is pending.",
          ],
          note="The agreement is signed in the prescribed form and a copy sent to the appropriate Government.",
          defaults={"award_months": "3"}),
    Draft("contract_labour", E, "Contract labour agreement", parties=["client:Principal Employer", "vendor:Contractor"],
          recitals=["The Principal Employer needs workers for {scope_details}, and the Contractor holds the licence "
                    "required by the Occupational Safety, Health and Working Conditions Code, 2020, No. {licence_no}."],
          clauses=[
              "Supply of work|The Contractor shall carry out the work at {premises} with about {worker_count} workers who "
              "are its employees.",
              "Core activity|The work is not a core activity of the establishment, or falls within the exceptions the "
              "Code allows.",
              "Wages and benefits|The Contractor pays wages through banks by the due date, provides ESI, provident fund, "
              "gratuity and welfare facilities, and gives appointment letters.",
              "Principal employer's liability|The Principal Employer may pay unpaid wages and dues and recover them from "
              "the Contractor's bills.",
              "Charges|The charges are Rs. {monthly_amount} a month plus statutory costs, paid on proof of compliance.",
              "Safety|Both observe the safety and health standards of the Code.",
              "Records|The Contractor keeps registers and returns and shows them on demand.",
              "@term", "@termination", "@taxes", "@indemnity", *COMMON],
          note="The principal employer registers the establishment; the contractor must be licensed for 50 or more workers."),
    Draft("ojt", E, "On-the-job training agreement", parties=["employer:Company", "employee:Trainee"],
          recitals=["The Company offers on-the-job training in {field_of_work}."],
          clauses=[
              "Training|The Trainee is trained for {training_months} months from {start_date} at {work_location}.",
              "Stipend|The stipend is Rs. {monthly_amount} a month.",
              "Status|The training does not promise employment. If the arrangement is in substance employment, the labour "
              "codes apply.",
              "Conduct|The Trainee follows safety rules and keeps information confidential.",
              "Certificate|A certificate is given on satisfactory completion.",
              "Ending|Either side may end the training by {notice_days} days' notice.",
              *COMMON],
          note="Apprentices under the Apprentices Act, 1961 need a registered apprenticeship contract instead.",
          defaults={"training_months": "6", "notice_days": "15"}),
]
