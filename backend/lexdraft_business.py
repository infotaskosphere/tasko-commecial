"""LexDraft: business, trade, investment and joint venture agreements."""
from __future__ import annotations

from backend.lexdraft_kit import Draft

S = "Business & Trade"
I = "Investment & Joint Venture"

STAMP = "Pay stamp duty at the rate of the State where it is signed, before or at signing."

COMMON = ["@notices", "@disputes", "@law", "@general"]
FULL = ["@confidentiality", "@indemnity", "@force", *COMMON]


def _amc(key, title, service, specific):
    return Draft(
        key, S, title, heading=f"Annual maintenance contract for {service}",
        parties=["client:Client", "vendor:Contractor"],
        recitals=[f"The Client needs {service} at its premises at {{premises}}.",
                  f"The Contractor is in the business of providing {service}, holds the registrations and licences the "
                  "law requires for it, and has agreed to provide them on the terms below."],
        clauses=[
            f"Services|The Contractor shall provide {service} at the premises as described here: {{scope_details}}.",
            *specific,
            "Charges|The Client shall pay Rs. {monthly_amount} (Rupees {monthly_amount_words} only) a month, within "
            "{payment_days} days of receiving the invoice with proof that wages and statutory dues of the previous month "
            "have been paid.",
            "Staff and statutory compliance|The persons deployed are employees of the Contractor alone. The Contractor "
            "shall pay them not less than the minimum wages, by the due date, and comply with the Code on Wages, 2019, "
            "the Code on Social Security, 2020, the Occupational Safety, Health and Working Conditions Code, 2020, the "
            "Industrial Relations Code, 2020 and every other law that applies to them. The Client may withhold from the "
            "charges any amount it is made to pay because the Contractor did not.",
            "Conduct and supervision|The Contractor shall name a supervisor, deploy only persons whose identity and "
            "antecedents it has verified, and replace any person the Client reasonably objects to.",
            "Damage and loss|The Contractor shall make good loss or damage caused to the Client's property by its "
            "staff, and shall keep such insurance as is usual for this work.",
            "@term", "@termination", "@taxes", "@relationship", *FULL],
        note=STAMP + " A contractor deploying 50 or more workers needs a licence under the OSH Code, 2020.",
        labels={"monthly_amount": "Monthly charges (Rs.)", "premises": "Premises where the work is done",
                "scope_details": "Scope of work", "payment_days": "Days to pay an invoice"},
        defaults={"payment_days": "15"})


DRAFTS = [
    Draft("sole_selling_agency", S, "Sole selling agency agreement",
          parties=["principal:Manufacturer", "agent:Sole Selling Agent"],
          recitals=["The Manufacturer makes and sells {products}.",
                    "The Sole Selling Agent has the organisation to promote and sell those goods, and the Manufacturer "
                    "has agreed to appoint it as its sole selling agent for the territory described below."],
          clauses=[
              "Appointment|The Manufacturer appoints the Agent as its sole selling agent for {products} in {territory}. "
              "The Manufacturer shall not appoint another agent for the same goods in that territory while this "
              "Agreement lasts.",
              "Duties of the Agent|The Agent shall use its best efforts to sell the goods, sell only at the prices and on "
              "the terms fixed by the Manufacturer, maintain an adequate sales staff, send a monthly statement of "
              "orders, sales and stock, and not deal in competing goods without written consent.",
              "Duties of the Manufacturer|The Manufacturer shall supply the goods of the agreed quality against orders "
              "with reasonable promptness, furnish price lists and sales material, and pass on to the Agent enquiries "
              "received from the territory.",
              "Sales target|The Agent shall achieve sales of not less than Rs. {target_amount} in each year. A shortfall "
              "for two successive years entitles the Manufacturer to end the sole agency.",
              "Commission|The Manufacturer shall pay commission at {commission_rate} per cent on the net invoice value "
              "of goods sold in the territory, excluding taxes, freight and returns, within {payment_days} days after "
              "the price is received.",
              "Expenses|The Agent bears its own establishment and travelling expenses unless the Manufacturer agrees "
              "otherwise in writing.",
              "@term", "@termination", "@taxes", "@relationship", *FULL],
          note=STAMP + " A sole selling agent of a company's goods may also need approval under company law.",
          defaults={"payment_days": "30"}),
    Draft("agency", S, "Agency agreement", parties=["principal:Principal", "agent:Agent"],
          recitals=["The Principal carries on the business of {business}.",
                    "The Agent has agreed to act as the Principal's agent for the purpose set out below."],
          clauses=[
              "Appointment|The Principal appoints the Agent, not exclusively, to solicit orders for {products} in "
              "{territory} on the terms of this Agreement.",
              "Authority|The Agent may only solicit and forward orders. It has no authority to accept an order, give "
              "credit, collect money or give any warranty unless the Principal permits it in writing.",
              "Duties|The Agent shall act honestly and with diligence, follow the Principal's lawful instructions, keep "
              "proper accounts, pay over to the Principal without delay any money received for it, and disclose any "
              "interest of its own in a transaction.",
              "Commission|The Agent is entitled to commission of {commission_rate} per cent on orders procured by it that "
              "the Principal accepts and is paid for, payable monthly.",
              "@term", "@termination", "@taxes", "@relationship", *FULL],
          note=STAMP),
    Draft("advertising_agency", S, "Advertising agency agreement", parties=["client:Advertiser", "agency:Agency"],
          recitals=["The Advertiser wishes to promote {products}, and the Agency carries on the business of an "
                    "advertising agency."],
          clauses=[
              "Appointment and services|The Advertiser appoints the Agency to plan, create and place advertising for "
              "{products}, including: {scope_details}.",
              "Approval|No advertisement shall be released, and no expense above Rs. {approval_amount} incurred, without "
              "the Advertiser's written approval of the copy, medium, schedule and cost.",
              "Fees and media cost|The Advertiser shall pay a fee of Rs. {fee_amount} a month, and media and production "
              "costs at actuals with an agency commission of {commission_rate} per cent, within {payment_days} days of "
              "invoice. Discounts and rebates received from media shall be passed on to the Advertiser.",
              "Standards|All advertising shall be truthful and comply with the law, including the Consumer Protection "
              "Act, 2019 and the guidelines against misleading advertisements, and with the code of the Advertising "
              "Standards Council of India.",
              "Ownership of work|All work created for the Advertiser becomes its property on payment, and the Agency "
              "assigns the copyright in it to the Advertiser. The Agency warrants that the work does not infringe the "
              "rights of any person.",
              "@term", "@termination", "@taxes", "@relationship", *FULL],
          note=STAMP, defaults={"payment_days": "30"}),
    Draft("publisher_advertising", S, "Publisher and advertising agency agreement",
          heading="Agreement between a publisher and an advertising agency",
          parties=["publisher:Publisher", "agency:Agency"],
          recitals=["The Publisher publishes {publication_name}, and the Agency books advertising space for its clients."],
          clauses=[
              "Accreditation|The Publisher accepts the Agency as an agency entitled to book advertising in "
              "{publication_name} at the published card rates.",
              "Commission and credit|The Publisher shall allow a commission of {commission_rate} per cent on the card "
              "rate. The Agency shall pay every bill within {payment_days} days of its date, whether or not its client "
              "has paid it, with interest at {interest_rate} per cent a year on delay.",
              "Release orders|Every booking shall be by a written release order stating the size, date and position. A "
              "cancellation must reach the Publisher at least {cancel_days} days before publication.",
              "Content|The Agency is responsible for the content of its advertisements and shall indemnify the Publisher "
              "against claims arising from them. The Publisher may refuse an advertisement that it considers unlawful "
              "or objectionable.",
              "Errors|For an error of the Publisher that materially affects an advertisement, the only remedy is a "
              "repeat insertion without charge.",
              "@term", "@termination", "@taxes", "@relationship", *COMMON],
          note=STAMP, defaults={"payment_days": "45", "interest_rate": "18", "cancel_days": "3"}),
    _amc("amc_housekeeping", "AMC for housekeeping", "housekeeping services", [
        "Materials|Cleaning materials and equipment are supplied by {materials_by}. Materials used shall be safe and of "
        "standard quality."]),
    _amc("amc_security", "AMC for security services", "security services", [
        "Licence and guards|The Contractor holds a licence under the Private Security Agencies (Regulation) Act, 2005. It "
        "shall post {guard_count} trained and verified guards in each shift, in uniform, and maintain registers of entry, "
        "exit and incidents. It shall not post a person to two shifts running."]),
    _amc("amc_courier", "AMC for courier services", "courier services", [
        "Pick-up and delivery|The Contractor shall collect consignments at the agreed times, deliver them within the "
        "time promised for each destination, give proof of delivery, and bear the value of a lost or damaged consignment "
        "up to Rs. {liability_amount}. It shall not carry anything the law forbids."]),
    _amc("amc_canteen", "AMC for canteen services", "canteen services", [
        "Food and hygiene|The Contractor holds a licence under the Food Safety and Standards Act, 2006. It shall serve "
        "the menu and at the rates agreed, use wholesome material, keep the kitchen and serving areas clean, and allow "
        "the Client to inspect them at any time."]),
    Draft("asset_purchase", S, "Asset purchase agreement", parties=["seller:Seller", "buyer:Purchaser"],
          recitals=["The Seller owns the assets listed in the Schedule, used in its business of {business}.",
                    "The Seller has agreed to sell those assets, and the Purchaser to buy them, on the terms below."],
          clauses=[
              "Sale of assets|The Seller sells and the Purchaser buys the assets listed in the Schedule, free from all "
              "charges, liens and claims. No liability of the Seller passes to the Purchaser unless listed here.",
              "Price|The price is Rs. {price_amount} (Rupees {price_amount_words} only), payable as follows: "
              "{payment_details}.",
              "Completion|Completion shall take place on {completion_date} at {place}, when the Seller shall deliver "
              "possession of the assets, the invoices, title papers, transfer forms and releases of any charge, and the "
              "Purchaser shall pay the price due.",
              "Warranties|The Seller warrants that it is the sole owner of the assets and entitled to sell them, that "
              "they are free from encumbrance and dispute, that taxes and dues on them have been paid, and that the "
              "information given about them is true.",
              "Risk and title|Risk and title pass to the Purchaser on delivery against payment.",
              "Conditions|Completion is subject to the consents and approvals required by law or contract having been "
              "obtained, and to no material adverse change in the assets.",
              "@taxes", "@indemnity", "@confidentiality", *COMMON],
          schedule=["Assets sold|{asset_list}", "Place where they are kept|{asset_location}"],
          note=STAMP + " Sale of goods attracts GST; sale of a whole business as a going concern is treated differently.",
          labels={"asset_list": "Assets sold (one per line)"}),
    Draft("simple_bond", S, "Simple money bond", style="bond", heading="Money bond",
          parties=["obligor:Borrower", "obligee:Lender"], witnesses=True,
          clauses=[
              "I am bound to pay the Lender the sum of Rs. {loan_amount} (Rupees {loan_amount_words} only), which I "
              "have received today, with interest at {interest_rate} per cent a year from today until payment.",
              "I shall repay the whole sum with interest on or before {repayment_date}. If I fail, the Lender may recover "
              "it from me and my estate with costs.",
              "Payments made shall be adjusted first towards interest and then towards principal."],
          note="A bond needs stamp duty under the State Stamp Act on the amount secured."),
    Draft("surety_bond", S, "Money bond with surety", style="bond", heading="Money bond with surety",
          parties=["obligor:Borrower", "surety:Surety", "obligee:Lender"],
          clauses=[
              "We, the Borrower and the Surety, are jointly and severally bound to pay the Lender the sum of Rs. "
              "{loan_amount} (Rupees {loan_amount_words} only), received by the Borrower today, with interest at "
              "{interest_rate} per cent a year until payment.",
              "The sum with interest shall be repaid on or before {repayment_date}.",
              "The Surety's liability is co-extensive with the Borrower's. The Lender may proceed against either of us "
              "without first proceeding against the other, and time or indulgence given to the Borrower does not "
              "release the Surety, who waives the rights of a surety to that extent."],
          note="Stamp duty as on a bond. The surety's consent should be signed in the presence of witnesses."),
    Draft("indemnity_bond", S, "Indemnity bond", style="bond", parties=["obligor:Indemnifier", "obligee:Indemnified"],
          clauses=[
              "At my request the Indemnified has agreed to {act_details}.",
              "In consideration of it, I bind myself to indemnify and keep indemnified the Indemnified, its officers and "
              "successors, against every claim, demand, proceeding, loss, cost and expense that may arise from it, up "
              "to Rs. {limit_amount} (Rupees {limit_amount_words} only).",
              "I shall pay on the first written demand, without requiring the Indemnified first to contest the claim.",
              "This bond continues in force until the Indemnified releases it in writing and binds my heirs, successors "
              "and legal representatives."],
          note="Stamp as an indemnity bond under the State Stamp Act; notarise if the receiving office asks for it.",
          labels={"act_details": "What is being done at your request", "limit_amount": "Limit of indemnity (Rs.)"}),
    Draft("consultancy", S, "Consultancy agreement", parties=["client:Client", "consultant:Consultant"],
          recitals=["The Client requires advice and services in {field_of_work}, and the Consultant has the skill and "
                    "experience to provide them."],
          clauses=[
              "Engagement and scope|The Client engages the Consultant to provide: {scope_details}.",
              "Deliverables and time|The Consultant shall deliver the following within the time stated: "
              "{deliverable_details}.",
              "Fees and expenses|The Client shall pay Rs. {fee_amount} (Rupees {fee_amount_words} only) "
              "{fee_basis}, within {payment_days} days of invoice. Out-of-pocket expenses approved in advance are "
              "reimbursed at actuals.",
              "Independent contractor|The Consultant works as an independent contractor, not as an employee, and is "
              "responsible for his or her own taxes and statutory dues.",
              "Intellectual property|All reports, designs, software and other work made under this Agreement belong to "
              "the Client on payment, and the Consultant assigns all rights in them to the Client. Tools and know-how the "
              "Consultant had before remain the Consultant's, with a perpetual licence to the Client to use them as part "
              "of the work.",
              "Standard of care and conflict|The Consultant shall act with reasonable skill and care and disclose any "
              "conflict of interest.",
              "@term", "@termination", "@taxes", *FULL],
          note=STAMP, labels={"fee_basis": "Fee basis (per month / for the assignment)"},
          defaults={"payment_days": "15"}),
    Draft("distributor", S, "Distributor agreement", parties=["supplier:Supplier", "distributor:Distributor"],
          recitals=["The Supplier makes or markets {products}, and the Distributor wishes to buy them for resale."],
          clauses=[
              "Appointment|The Supplier appoints the Distributor as its {exclusivity} distributor of {products} in "
              "{territory}. The Distributor buys and resells on its own account.",
              "Orders and supply|Supplies are made against written orders at the Supplier's price list in force on the "
              "date of the order. Payment is due within {payment_days} days of invoice, with interest at "
              "{interest_rate} per cent a year on delay.",
              "Stock and target|The Distributor shall keep a stock of not less than {stock_details} and purchase goods "
              "worth not less than Rs. {target_amount} a year.",
              "Marketing|The Distributor shall promote the goods with diligence, may use the Supplier's trade marks only "
              "for that purpose and as directed, and shall not alter the goods or their packing.",
              "Defects and returns|The Supplier shall replace goods found defective on delivery if informed within "
              "{complaint_days} days. Product warranties to customers are as stated by the Supplier.",
              "Competition law|Each party fixes its own prices; a suggested retail price is a recommendation only, and "
              "nothing here is to be read contrary to the Competition Act, 2002.",
              "On termination|The Distributor shall stop using the Supplier's marks; the Supplier may buy back unsold "
              "saleable stock at the invoice price.",
              "@term", "@termination", "@taxes", "@relationship", *FULL],
          note=STAMP, labels={"exclusivity": "Exclusive or non-exclusive"},
          defaults={"exclusivity": "non-exclusive", "payment_days": "30", "interest_rate": "18", "complaint_days": "15"}),
    Draft("dealership", S, "Dealership agreement", parties=["company:Company", "dealer:Dealer"],
          recitals=["The Company manufactures or markets {products}, and the Dealer has premises and staff suitable for "
                    "their retail sale and service."],
          clauses=[
              "Appointment|The Company appoints the Dealer as its authorised dealer for {products} for the area of "
              "{territory}, to be sold from {premises}.",
              "Security deposit|The Dealer shall deposit Rs. {deposit_amount} (Rupees {deposit_amount_words} only) as "
              "security, refundable without interest after termination and adjustment of dues.",
              "Dealer's duties|The Dealer shall keep the showroom and service facility to the Company's standards, "
              "employ trained staff, keep adequate stock and spare parts, honour warranties as instructed, keep records "
              "of customers and sales, and not move the premises without consent.",
              "Supply and payment|Goods are supplied against payment, or on credit of {payment_days} days where "
              "sanctioned in writing.",
              "Trade marks|The Dealer may display the Company's marks only as an authorised dealer and acquires no right "
              "in them.",
              "@term", "@termination", "@taxes", "@relationship", *FULL],
          note=STAMP, defaults={"payment_days": "15"}),
    Draft("franchise", S, "Franchise agreement", parties=["franchisor:Franchisor", "franchisee:Franchisee"],
          recitals=["The Franchisor has developed a system of carrying on the business of {business} under the name "
                    "and mark {brand_name}.",
                    "The Franchisee wishes to run that business at its own cost and risk under that system."],
          clauses=[
              "Grant|The Franchisor grants the Franchisee a non-transferable licence to run one outlet at {premises} "
              "under the mark {brand_name} using the Franchisor's system, for the territory of {territory}.",
              "Fees|The Franchisee shall pay a one-time franchise fee of Rs. {fee_amount} and a royalty of "
              "{royalty_rate} per cent of gross sales every month by the {royalty_day} of the following month.",
              "Franchisor's support|The Franchisor shall give initial and continuing training, the operating manual, "
              "approved designs and suppliers, and marketing support.",
              "Franchisee's duties|The Franchisee shall follow the operating manual and quality standards, buy approved "
              "supplies, obtain all licences, keep true books, submit monthly sales statements and allow inspection and "
              "audit.",
              "Intellectual property|The marks, manuals and know-how remain the Franchisor's. All goodwill from their "
              "use accrues to the Franchisor.",
              "No competition|During this Agreement the Franchisee shall not engage in a competing business. After it "
              "ends, the Franchisee shall not use the system, the marks or any look-alike of them, or the Franchisor's "
              "confidential information.",
              "@term", "@termination", "@taxes", "@relationship", *FULL],
          note=STAMP + " Record the licensed trade mark as a registered user with the Trade Marks Registry if wanted.",
          defaults={"royalty_day": "7th"}),
    Draft("hire_purchase", S, "Hire purchase agreement", parties=["owner:Owner", "hirer:Hirer"],
          recitals=["The Owner owns the goods described in the Schedule, and the Hirer wishes to take them on hire "
                    "with an option to buy."],
          clauses=[
              "Hire|The Owner lets and the Hirer takes on hire the goods described in the Schedule from {start_date}.",
              "Payments|The cash price is Rs. {price_amount}. The Hirer shall pay Rs. {down_amount} now and "
              "{instalment_count} monthly instalments of Rs. {instalment_amount} on or before the {due_day} of each "
              "month.",
              "Option to purchase|On paying every instalment and other dues the goods become the Hirer's property. Until "
              "then they remain the Owner's.",
              "Hirer's duties|The Hirer shall keep the goods in good condition at {asset_location}, insure them in the "
              "joint names, pay taxes on them, and not sell, pledge or part with them.",
              "Return and default|The Hirer may end the hiring at any time by returning the goods and paying the dues up "
              "to the date of return. If an instalment remains unpaid for {cure_days} days after written notice, the "
              "Owner may end the hiring and take back the goods by lawful means, after accounting fairly for what has "
              "been paid.",
              *COMMON],
          schedule=["Goods|{asset_description}", "Make, model and serial number|{serial_no}"],
          note=STAMP, defaults={"due_day": "5th"}),
    Draft("mou", S, "Memorandum of understanding", style="agreement", heading="Memorandum of understanding",
          parties=["first:First Party", "second:Second Party"],
          recitals=["The First Party is engaged in {first_business}, and the Second Party in {second_business}.",
                    "They wish to record their understanding about {purpose}."],
          clauses=[
              "Purpose|The parties intend to work together on {purpose}.",
              "Roles|The First Party shall: {first_role_details}. The Second Party shall: {second_role_details}.",
              "Costs|Each party bears its own costs unless agreed otherwise in writing.",
              "Effect|This memorandum records intention only and does not oblige either party to enter into a final "
              "contract. The clauses on confidentiality, costs, disputes and governing law are binding.",
              "Duration|This memorandum lasts for {term_period} from the date above, or until a definitive agreement "
              "replaces it. Either party may withdraw by {notice_days} days' written notice.",
              "@confidentiality", *COMMON],
          note=STAMP),
    Draft("assign_development_rights", S, "Assignment of development rights", style="deed",
          heading="Deed of assignment of development rights", parties=["assignor:Assignor", "assignee:Assignee"],
          recitals=["By a development agreement dated {original_date} with {land_owner}, the Assignor holds the right to "
                    "develop the property described in the Schedule.",
                    "The Assignor has agreed to assign that right to the Assignee, with the consent of the owner where "
                    "the development agreement requires it."],
          clauses=[
              "Assignment|The Assignor assigns to the Assignee all its rights, title and interest under the development "
              "agreement, including the right to develop, to sell the permitted units and to receive the sale proceeds, "
              "subject to the owner's share.",
              "Consideration|The consideration is Rs. {price_amount} (Rupees {price_amount_words} only), payable: "
              "{payment_details}.",
              "Assignor's assurances|The development agreement is subsisting and not breached, the Assignor has not "
              "charged or assigned its rights to anyone else, and no litigation is pending about them.",
              "Obligations|The Assignee takes over the Assignor's obligations under the development agreement from this "
              "date and shall comply with the Real Estate (Regulation and Development) Act, 2016, including approval of "
              "two-thirds of allottees where a registered project is transferred.",
              "Papers and possession|The Assignor has handed over the plans, permissions, title papers and possession.",
              "@indemnity", *COMMON],
          schedule=["Property|{property}", "Survey / Plot No.|{survey_no}", "Area|{area}"],
          note="Transfer of development rights in immovable property should be stamped and registered."),
    Draft("assign_goodwill", S, "Assignment of goodwill", style="deed", heading="Deed of assignment of goodwill",
          parties=["assignor:Assignor", "assignee:Assignee"],
          recitals=["The Assignor has carried on the business of {business} under the name {brand_name} and has built "
                    "up goodwill in it."],
          clauses=[
              "Assignment|In consideration of Rs. {price_amount} (Rupees {price_amount_words} only), received by the "
              "Assignor, the Assignor assigns to the Assignee the goodwill of the business, with the exclusive right to "
              "carry it on under that name and to represent itself as successor to it.",
              "Records|The Assignor shall hand over lists of customers and suppliers and the records that go with the "
              "goodwill.",
              "Restraint|The Assignor shall not carry on a similar business within {territory} so long as the Assignee "
              "carries on the business, which is a restraint permitted on a sale of goodwill under section 27 of the "
              "Indian Contract Act, 1872, within reasonable limits.",
              "Debts|Debts and liabilities up to the date of this deed remain the Assignor's.",
              "@indemnity", *COMMON],
          note=STAMP),
    Draft("assign_insurance_policy", S, "Assignment of insurance policy", style="deed",
          heading="Assignment of life insurance policy as security", parties=["assignor:Assignor", "assignee:Assignee"],
          recitals=["The Assignor holds life insurance policy No. {policy_no} issued by {insurer_name} for Rs. "
                    "{sum_assured_amount}.",
                    "The Assignee has agreed to lend the Assignor Rs. {loan_amount} against assignment of the policy."],
          clauses=[
              "Assignment|The Assignor assigns the policy, all money payable under it and all bonuses to the Assignee as "
              "security for the loan and interest at {interest_rate} per cent a year.",
              "Premium|The Assignor shall pay the premiums on time and give the receipts to the Assignee, who may pay an "
              "unpaid premium and add it to the debt.",
              "Re-assignment|On repayment of everything due, the Assignee shall re-assign the policy to the Assignor at "
              "the Assignor's cost.",
              "Notice to insurer|The assignment shall be endorsed on the policy or made by a separate instrument and "
              "notified to the insurer under section 38 of the Insurance Act, 1938.",
              *COMMON],
          note="Give written notice to the insurer and get the assignment registered in its books."),
    Draft("producer_distributor", S, "Film producer and distributor agreement",
          heading="Film distribution agreement", parties=["producer:Producer", "distributor:Distributor"],
          recitals=["The Producer owns the rights in the {language} film titled {film_name}."],
          clauses=[
              "Grant of rights|The Producer grants the Distributor the {exclusivity} right to distribute and exhibit the "
              "film in {territory} through {media_details}, for {term_period} from its release.",
              "Consideration|The Distributor shall pay a minimum guarantee of Rs. {price_amount}, and the net "
              "collections beyond recovery of it and of distribution expenses shall be shared {producer_share} per cent "
              "to the Producer and the balance to the Distributor.",
              "Delivery|The Producer shall deliver the film with censor certificate, publicity material and technical "
              "elements by {delivery_date}.",
              "Accounts|The Distributor shall give a statement of collections and expenses every month and allow the "
              "Producer to audit its records.",
              "Warranties|The Producer warrants clear title to all rights in the film, including the story, music and "
              "performances, and shall indemnify the Distributor against claims about them.",
              "Release|The Distributor shall release the film on or before {release_date} in the number of screens "
              "agreed and incur publicity expenses as agreed in writing.",
              "@termination", "@taxes", *FULL],
          note=STAMP, defaults={"exclusivity": "exclusive"}),
    Draft("retainership", S, "Retainership agreement", parties=["client:Client", "retainer:Retainer"],
          recitals=["The Client wishes to retain the professional services of the Retainer in {field_of_work}."],
          clauses=[
              "Retainership|The Client retains the Retainer to provide: {scope_details}, including being available for "
              "consultation during working hours on reasonable notice.",
              "Retainer fee|The Client shall pay Rs. {monthly_amount} a month, by the {due_day} of the following month. "
              "Work outside the agreed scope is charged separately as agreed in advance.",
              "Status|The Retainer is not an employee of the Client and has no claim to salary, provident fund, gratuity "
              "or other employee benefits.",
              "Professional duty|The Retainer shall act according to the standards of the profession and shall not act "
              "for another person against the Client in a matter on which it has advised.",
              "@term", "@termination", "@taxes", "@confidentiality", *COMMON],
          note=STAMP, defaults={"due_day": "7th"}),
    Draft("deed_of_indemnity", S, "Deed of indemnity", style="deed", parties=["indemnifier:Indemnifier", "indemnified:Indemnified"],
          recitals=["The Indemnified has, at the request of the Indemnifier, agreed to {act_details}."],
          clauses=[
              "Indemnity|The Indemnifier shall indemnify and keep indemnified the Indemnified against all claims, "
              "actions, losses, damages, penalties, costs and expenses that the Indemnified may suffer by reason of it.",
              "Claims|The Indemnified shall inform the Indemnifier of a claim promptly and give it an opportunity to "
              "defend it. The Indemnifier shall pay within {payment_days} days of written demand.",
              "Limit|The liability under this deed does not exceed Rs. {limit_amount}.",
              "Continuance|This indemnity is continuing and binds the heirs and successors of the Indemnifier.",
              *COMMON],
          note=STAMP, defaults={"payment_days": "15"}),

    Draft("shareholders", I, "Shareholders' agreement", parties=["investor:Investor", "promoter:Promoter", "company:Company"],
          recitals=["The Company carries on the business of {business}.",
                    "The Investor and the Promoter hold or will hold shares in the Company and wish to record how it will "
                    "be run and how its shares may be dealt with."],
          clauses=[
              "Shareholding|After completion the Investor will hold {investor_share} per cent and the Promoter "
              "{promoter_share} per cent of the fully diluted share capital.",
              "Board|The Board shall have {board_size} directors, of whom the Investor may nominate {investor_seats}.",
              "Reserved matters|The following need the Investor's prior written consent: alteration of the Memorandum or "
              "Articles, issue or buy-back of securities, borrowing beyond the approved budget, related party "
              "transactions, sale of a material asset or undertaking, change of business, and winding up.",
              "Information|The Company shall give the Investor audited accounts within {accounts_days} days of the year "
              "end, quarterly accounts and the annual budget.",
              "Transfer restrictions|The Promoter shall not transfer shares for {lock_in_period} without the Investor's "
              "consent. After that, a shareholder wishing to sell shall first offer the shares to the other at the same "
              "price and terms. The Investor may join a sale by the Promoter on the same terms in proportion to its "
              "holding.",
              "Pre-emption on new issue|Each shareholder may subscribe to a new issue in proportion to its holding.",
              "Non-compete|The Promoter shall devote such time as is needed to the Company and shall not compete with "
              "its business while holding shares.",
              "Deadlock|A deadlock not resolved by the senior representatives within thirty days may be referred by "
              "either side to mediation, and failing that shall be dealt with under the clause on disputes.",
              "Articles|The Company's Articles shall be amended to include these provisions; as between the "
              "shareholders this Agreement prevails to the extent the law permits.",
              "@confidentiality", "@termination", "@indemnity", *COMMON],
          note=STAMP + " Put the transfer restrictions into the Articles so that they bind the company.",
          defaults={"accounts_days": "120"}),
    Draft("share_purchase", I, "Share purchase agreement", parties=["seller:Seller", "buyer:Purchaser"],
          recitals=["The Seller holds {share_count} equity shares of Rs. {face_value} each in {target_company} (the "
                    "company).",
                    "The Seller has agreed to sell and the Purchaser to buy those shares."],
          clauses=[
              "Sale of shares|The Seller sells and the Purchaser buys {share_count} shares free from all encumbrances, "
              "with every right attached to them from completion.",
              "Price|The price is Rs. {price_amount} (Rupees {price_amount_words} only), which the parties state is not "
              "less than the fair market value where the law so requires, payable through banking channels: "
              "{payment_details}.",
              "Conditions precedent|Completion is subject to: {condition_details}.",
              "Completion|On {completion_date} the Seller shall deliver the duly stamped instrument of transfer (Form "
              "SH-4) with share certificates, or give the delivery instruction for dematerialised shares, and the "
              "Purchaser shall pay the price. The company shall record the transfer.",
              "Warranties|The Seller warrants title to the shares and capacity to sell, that the company is validly "
              "incorporated, that its accounts give a true and fair view, that taxes have been paid, and that there is "
              "no undisclosed liability or litigation.",
              "Liability|A warranty claim must be made within {claim_period} and the Seller's total liability does not "
              "exceed the price received.",
              "@confidentiality", "@indemnity", *COMMON],
          note="Stamp duty on transfer of shares applies. Check FEMA pricing and reporting if a non-resident is involved."),
    Draft("business_acquisition", I, "Business acquisition agreement", parties=["seller:Transferor", "buyer:Transferee"],
          recitals=["The Transferor carries on the business of {business} (the Business) and has agreed to transfer it "
                    "as a going concern on a slump sale basis."],
          clauses=[
              "Transfer|The Transferor transfers the Business as a going concern with all its assets, contracts, "
              "licences, employees, records and goodwill, and the liabilities listed here: {liability_details}, for a "
              "lump sum without assigning values to individual assets.",
              "Price|The lump sum is Rs. {price_amount} (Rupees {price_amount_words} only), payable: {payment_details}.",
              "Employees|Employees of the Business shall be taken over without interruption of service and on terms not "
              "less favourable, subject to their rights under the Industrial Relations Code, 2020.",
              "Contracts and licences|Both parties shall obtain the consents needed to transfer contracts, leases and "
              "licences; until then the Transferor holds them for the Transferee.",
              "Completion|Completion shall be on {completion_date}, from which the Business is run for the Transferee's "
              "account.",
              "Warranties|The Transferor warrants its title, the correctness of the accounts of the Business, payment of "
              "taxes and dues, and absence of undisclosed litigation.",
              "No competition|The Transferor shall not carry on a similar business within {territory} for "
              "{restraint_period}.",
              "@confidentiality", "@indemnity", *COMMON],
          note=STAMP + " A company transferring an undertaking needs a special resolution under section 180(1)(a)."),
    Draft("joint_venture", I, "Joint venture agreement", parties=["first:First Venturer", "second:Second Venturer"],
          recitals=["The parties wish to carry on together the business of {business}."],
          clauses=[
              "Joint venture|The parties shall carry on the venture as {venture_form} under the name {venture_name}, with "
              "its office at {premises}.",
              "Contributions|The First Venturer contributes: {first_role_details}. The Second Venturer contributes: "
              "{second_role_details}.",
              "Sharing|Profits and losses are shared {first_share} per cent to the First Venturer and {second_share} per "
              "cent to the Second Venturer. Further funds are contributed in the same proportion when both agree.",
              "Management|A committee of {committee_size} members, equally nominated unless agreed otherwise, manages the "
              "venture. Borrowing, new business, admission of a party and disposal of major assets need both parties' "
              "consent.",
              "Accounts|Separate books and a separate bank account shall be kept, audited every year, and open to both.",
              "Intellectual property|Each party keeps what it had before; what is created by the venture belongs to it.",
              "Exit|A party may not transfer its interest without first offering it to the other. On termination the "
              "assets are realised, liabilities paid and the balance shared in the profit ratio.",
              "@term", "@termination", *FULL],
          note=STAMP, labels={"venture_form": "Form (contractual venture / partnership / LLP / company)"}),
    Draft("foreign_collaboration", I, "Foreign collaboration agreement",
          parties=["foreign:Foreign Collaborator", "indian:Indian Company"],
          recitals=["The Foreign Collaborator has technology and international experience in {field_of_work}, and the "
                    "Indian Company wishes to manufacture {products} in India with its collaboration."],
          clauses=[
              "Collaboration|The parties shall collaborate for the manufacture and marketing of {products} in India.",
              "Equity participation|The Foreign Collaborator shall invest Rs. {investment_amount} for {investor_share} "
              "per cent of the equity, subject to the Foreign Exchange Management Act, 1999, the FDI policy and its "
              "sectoral caps, pricing guidelines and reporting.",
              "Technology|The Foreign Collaborator shall furnish designs, specifications, know-how and training as "
              "follows: {technology_details}.",
              "Payments|The Indian Company shall pay a lump sum fee of Rs. {fee_amount} and royalty of {royalty_rate} "
              "per cent on net ex-factory sales, subject to tax deduction at source and exchange control rules.",
              "Export and territory|The Indian Company may sell in {territory}.",
              "Approvals|This Agreement is subject to such approvals of the Government of India and the Reserve Bank of "
              "India as the law requires, including approval for investment from a country sharing a land border.",
              "Arbitration|Disputes shall be settled by arbitration under the rules of {arbitration_institution}, seated "
              "at {city}.",
              "@term", "@termination", "@confidentiality", "@indemnity", "@force", "@notices",
              "Governing law|This Agreement is governed by the laws of India.", "@general"],
          note="Check FDI route (automatic or approval) and file the reports with the Reserve Bank."),
    Draft("technical_collaboration", I, "Technical collaboration agreement",
          parties=["licensor:Technology Provider", "licensee:Licensee"],
          recitals=["The Technology Provider possesses technical know-how for making {products}, and the Licensee wishes "
                    "to use it."],
          clauses=[
              "Licence|The Technology Provider grants the Licensee a {exclusivity} licence to use the know-how to make "
              "{products} at {premises} and to sell them in {territory}.",
              "Technical assistance|The Technology Provider shall supply: {technology_details}, depute experts and train "
              "the Licensee's staff.",
              "Fees|The Licensee shall pay a technical fee of Rs. {fee_amount} and royalty of {royalty_rate} per cent on "
              "net sales, quarterly, with a statement certified by its auditor.",
              "Improvements|Each party shall tell the other of improvements it makes; improvements belong to the party "
              "that made them, with a licence to the other for the term.",
              "Performance guarantee|Products made as instructed shall meet the agreed specification; if they do not, "
              "the Technology Provider shall correct the know-how at its own cost.",
              "Secrecy|The know-how remains the property of the Technology Provider and shall be kept secret.",
              "@term", "@termination", "@taxes", "@confidentiality", *COMMON],
          note="Remittances to a foreign provider follow FEMA rules; withhold tax as per law or treaty.",
          defaults={"exclusivity": "non-exclusive"}),
    Draft("factory_collaboration", I, "Collaboration to establish a factory",
          heading="Collaboration agreement to establish a factory", parties=["owner:Promoter", "collaborator:Collaborator"],
          recitals=["The Promoter proposes to set up a factory at {premises} to manufacture {products}, and the "
                    "Collaborator has experience in planning, erecting and running such plants."],
          clauses=[
              "Scope|The Collaborator shall prepare the project report and layout, specify the plant and machinery, "
              "supervise erection and commissioning, and train the staff.",
              "Promoter's part|The Promoter shall provide land, buildings, finance, utilities, licences and staff.",
              "Time|The factory is to be commissioned by {completion_date}. Delay by the Collaborator beyond {grace_days} "
              "days carries damages of Rs. {damages_amount} a week, not exceeding one tenth of the fee.",
              "Fee|The fee is Rs. {fee_amount} (Rupees {fee_amount_words} only), payable in stages: {payment_details}.",
              "Guarantee|The Collaborator guarantees an output of not less than {capacity_details} on the trial run.",
              "@confidentiality", "@termination", "@force", "@taxes", "@indemnity", *COMMON],
          note=STAMP, defaults={"grace_days": "30"}),
]


def _nda(key, title, parties, recital, giving):
    return Draft(
        key, "Business & Trade", title, heading="Non-disclosure agreement", parties=parties, recitals=[recital],
        clauses=[
            "Confidential information|It means all technical, business, financial and customer information, data, "
            "software, designs, prices and plans " + giving + ", in any form, that is marked confidential or would "
            "reasonably be understood to be so, including the fact and content of these discussions.",
            "Use and protection|The receiving party shall use it only for the purpose stated above, protect it with at "
            "least reasonable care, and share it only with its employees and advisers who need it and are bound to keep "
            "it secret. It is responsible for any breach by them.",
            "Exceptions|This does not apply to information that is or becomes public without breach, was already known "
            "to the receiving party, is received lawfully from another without restriction, or is developed "
            "independently. A disclosure required by law or a court may be made after notice, where notice is permitted.",
            "Personal data|Personal data received is handled as the data protection law requires.",
            "No licence or commitment|No licence or ownership passes, no warranty is given about the information, and "
            "neither party is bound to enter into any further contract.",
            "Return|On written request, or when the discussions end, the receiving party returns or destroys the "
            "information and confirms it in writing, keeping only what the law requires.",
            "Period|This agreement covers disclosures made for {term_period} from its date. The duty of secrecy continues "
            "for {secrecy_years} years after that, and for trade secrets as long as they remain secret.",
            "Remedies|A breach may cause harm that money cannot make good, so the disclosing party may seek an injunction "
            "besides damages.",
            "@notices", "@disputes", "@law", "@general"],
        note="Stamp as an agreement.", defaults={"term_period": "one year"},
        labels={"purpose": "Purpose of the disclosure"})


DRAFTS += [
    _nda("nda_mutual", "Non-disclosure agreement (mutual)", ["first:First Party", "second:Second Party"],
         "The parties wish to exchange confidential information for the purpose of {purpose}.",
         "that either party discloses to the other"),
    _nda("nda_one_way", "Non-disclosure agreement (one-way)", ["discloser:Disclosing Party", "recipient:Receiving Party"],
         "The Disclosing Party is willing to give the Receiving Party confidential information for the purpose of "
         "{purpose}.", "that the Disclosing Party discloses"),
]
