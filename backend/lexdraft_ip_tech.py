"""LexDraft: intellectual property and information technology agreements."""
from __future__ import annotations

from backend.lexdraft_kit import Draft

P = "Intellectual Property"
T = "IT & Internet"
COMMON = ["@notices", "@disputes", "@law", "@general"]
STAMP = "Stamp under the State Stamp Act."

DRAFTS = [
    Draft("knowhow_sale", P, "Sale of technical know-how", heading="Agreement for sale of technical know-how",
          parties=["seller:Seller", "buyer:Purchaser"],
          recitals=["The Seller has developed and owns technical know-how for {technology_details}."],
          clauses=[
              "Sale|The Seller sells to the Purchaser the know-how, including drawings, formulae, process sheets and "
              "data, for use {exclusivity}.",
              "Price|The price is Rs. {price_amount} (Rupees {price_amount_words} only), payable: {payment_details}.",
              "Delivery and training|The documents are delivered by {delivery_date} and the Seller trains the "
              "Purchaser's staff for {training_days} days.",
              "Warranties|The know-how is the Seller's own, does not infringe any right, and if followed gives the "
              "agreed result.",
              "Secrecy|The Seller shall not use or disclose the know-how after the sale, except as agreed.",
              "@taxes", "@indemnity", *COMMON],
          note=STAMP, defaults={"training_days": "15", "exclusivity": "exclusively by the Purchaser"}),
    Draft("copyright_assignment", P, "Assignment of copyright", style="deed", heading="Deed of assignment of copyright",
          parties=["assignor:Assignor", "assignee:Assignee"],
          recitals=["The Assignor is the author and first owner of the copyright in the work: {work_description}."],
          clauses=[
              "Assignment|The Assignor assigns to the Assignee the copyright in the work, namely the rights of "
              "{rights_assigned}, for {term_period} and for {territory}.",
              "Consideration|The consideration is Rs. {price_amount} (Rupees {price_amount_words} only){royalty_terms}.",
              "Section 19|The work, rights, duration, territory and consideration are specified here as section 19 of "
              "the Copyright Act, 1957 requires. The assignment does not lapse if the Assignee does not exercise the "
              "rights within one year.",
              "Author's rights|The Assignor retains the special rights of an author under section 57, and, for a "
              "literary or musical work in a film or sound recording, the royalty the Act reserves.",
              "Warranty|The work is original, not previously assigned and infringes no right.",
              "@indemnity", *COMMON],
          note=STAMP + " The assignment must be in writing and signed by the assignor.",
          defaults={"territory": "the whole world", "term_period": "the full term of copyright"},
          labels={"royalty_terms": "Royalty, if any (begin with ' and ')"}),
    Draft("patent_sale", P, "Agreement to sell patent rights", parties=["seller:Patentee", "buyer:Purchaser"],
          recitals=["The Patentee holds Patent No. {patent_no} dated {patent_date} for the invention titled "
                    "{invention_title}."],
          clauses=[
              "Agreement|The Patentee shall sell and the Purchaser shall buy the patent and all rights in it for Rs. "
              "{price_amount} (Rupees {price_amount_words} only), of which Rs. {earnest_amount} is paid now.",
              "Completion|A deed of assignment shall be executed within {completion_days} days against the balance.",
              "Assurances|The patent is in force, renewal fees are paid, it is not licensed or charged, and no "
              "revocation or infringement proceeding is pending.",
              "Assistance|The Patentee shall give the information needed to work the invention.",
              "@taxes", *COMMON],
          note=STAMP, defaults={"completion_days": "30"}),
    Draft("patent_mortgage", P, "Mortgage of patent", heading="Agreement for mortgage of patent",
          parties=["mortgagor:Mortgagor", "mortgagee:Mortgagee"],
          recitals=["The Mortgagor holds Patent No. {patent_no}, and the Mortgagee has agreed to lend Rs. {loan_amount} "
                    "on its security."],
          clauses=[
              "Mortgage|The Mortgagor mortgages the patent to the Mortgagee as security for the loan and interest at "
              "{interest_rate} per cent a year, repayable by {repayment_date}.",
              "Upkeep|The Mortgagor shall pay renewal fees on time, defend the patent and not assign or license it "
              "without consent.",
              "Default|On default the Mortgagee may sell the patent after {notice_days} days' notice.",
              "Re-assignment|On repayment the security is released.",
              *COMMON],
          note="An interest in a patent is valid only when in writing and registered with the Controller (section 68, "
               "Patents Act, 1970)."),
    Draft("patent_assignment", P, "Assignment of patent", style="deed", heading="Deed of assignment of patent",
          parties=["assignor:Assignor", "assignee:Assignee"],
          recitals=["The Assignor is the registered proprietor of Patent No. {patent_no} dated {patent_date} for "
                    "{invention_title}."],
          clauses=[
              "Assignment|In consideration of Rs. {price_amount} (Rupees {price_amount_words} only), received, the "
              "Assignor assigns to the Assignee the patent and all rights in it, including the right to sue for past "
              "infringement.",
              "Warranty|The patent is subsisting and free from encumbrance.",
              "Further assurance|The Assignor shall sign every paper needed to record the Assignee with the Controller.",
          ],
          note="Apply to register the assignment in Form 16 with the Patent Office (sections 68 and 69)."),
    Draft("author_publisher", P, "Author and publisher agreement", parties=["author:Author", "publisher:Publisher"],
          recitals=["The Author has written a work titled {work_title} and the Publisher wishes to publish it."],
          clauses=[
              "Grant|The Author grants the Publisher the exclusive licence to publish the work in book form and as an "
              "e-book in {language} in {territory} for {term_period}.",
              "Manuscript|The Author delivers the complete manuscript by {delivery_date} and corrects proofs in time.",
              "Publication|The Publisher shall publish within {publication_months} months at its own cost and decide "
              "format and price.",
              "Royalty|The Publisher pays royalty of {royalty_rate} per cent of the net receipts, with a statement every "
              "six months, and an advance of Rs. {advance_amount} against royalty.",
              "Copies|The Author receives {author_copies} free copies.",
              "Rights and warranty|Copyright remains with the Author. The Author warrants the work is original and not "
              "defamatory or infringing.",
              "Reversion|If the work stays out of print for {reversion_months} months, the rights return to the Author.",
              "@indemnity", *COMMON],
          note=STAMP, defaults={"territory": "India", "language": "English", "publication_months": "12",
                                "author_copies": "10", "reversion_months": "12"}),
    Draft("author_new_publisher", P, "Author and new publisher agreement",
          parties=["author:Author", "publisher:New Publisher"],
          recitals=["The work titled {work_title} was earlier published by {earlier_publisher}, whose rights have ended "
                    "and reverted to the Author by {reversion_details}."],
          clauses=[
              "Grant|The Author grants the New Publisher the exclusive licence to publish a new edition in {language} in "
              "{territory} for {term_period}.",
              "Earlier stock|Copies lawfully printed by the earlier publisher may be sold off only as their agreement "
              "allowed.",
              "Revision|The Author shall deliver the revised manuscript by {delivery_date}.",
              "Royalty|Royalty is {royalty_rate} per cent of net receipts, with half-yearly statements.",
              "Warranty|The Author confirms no one else holds publication rights.",
              "@indemnity", *COMMON],
          note=STAMP, defaults={"territory": "India", "language": "English"}),
    Draft("trademark_use", P, "Permitted use of trade mark", heading="Agreement for use of trade mark",
          parties=["owner:Proprietor", "user:User"],
          recitals=["The Proprietor owns the trade mark {brand_name}, registration or application No. "
                    "{registration_no}, class {tm_class}."],
          clauses=[
              "Licence|The Proprietor permits the User to use the mark, {exclusivity}, on {products} in {territory} for "
              "{term_period}.",
              "Royalty|The User pays royalty of {royalty_rate} per cent of net sales every quarter.",
              "Quality control|The User shall make goods to the Proprietor's specification, submit samples and permit "
              "inspection. The Proprietor controls how the mark is used.",
              "Ownership and goodwill|The mark and all goodwill from its use belong to the Proprietor. The User shall not "
              "register or imitate it, and shall report infringement.",
              "After termination|All use stops and unsold stock is disposed of within {sell_off_days} days.",
              "@termination", "@taxes", "@indemnity", *COMMON],
          note="Use by a permitted user counts as use by the proprietor (section 2(1)(r), Trade Marks Act, 1999).",
          defaults={"exclusivity": "non-exclusively", "sell_off_days": "60"}),
    Draft("trademark_manufacturer", P, "Trade mark owner and manufacturer agreement",
          heading="Agreement between trade mark owner and manufacturer", parties=["owner:Proprietor", "maker:Manufacturer"],
          recitals=["The Proprietor owns the trade mark {brand_name} and wishes the Manufacturer to make {products} for "
                    "it bearing the mark."],
          clauses=[
              "Contract manufacture|The Manufacturer shall make the goods only against the Proprietor's orders and "
              "supply them only to the Proprietor.",
              "Specification and quality|The goods shall meet the specification: {scope_details}. Rejected goods are "
              "replaced at the Manufacturer's cost and never sold.",
              "Price|The price is as per the purchase order; payment is within {payment_days} days of acceptance.",
              "Mark and packaging|Labels and packing bearing the mark are used only for these orders, counted and "
              "returned or destroyed when surplus.",
              "Liability|The Manufacturer is responsible for product safety, standards and labour law at its works.",
              "@term", "@termination", "@taxes", "@confidentiality", "@indemnity", *COMMON],
          note=STAMP, defaults={"payment_days": "30"}),
    Draft("trademark_assignment", P, "Assignment of trade mark", style="deed", heading="Deed of assignment of trade mark",
          parties=["assignor:Assignor", "assignee:Assignee"],
          recitals=["The Assignor is the proprietor of the trade mark {brand_name}, registration or application No. "
                    "{registration_no}, class {tm_class}, used for {products}."],
          clauses=[
              "Assignment|In consideration of Rs. {price_amount} (Rupees {price_amount_words} only), received, the "
              "Assignor assigns the mark to the Assignee {goodwill_terms} the goodwill of the business in the goods or "
              "services for which it is used.",
              "Rights passed|The Assignee may use, renew, license and sue on the mark, including for past infringement.",
              "Warranty|The mark is subsisting, owned by the Assignor, not licensed or charged, and not in dispute.",
              "Cessation|The Assignor shall stop using the mark and anything deceptively similar.",
              "Recordal|The Assignor shall sign what is needed to record the Assignee on the register (Form TM-P).",
          ],
          note="An assignment without goodwill must be advertised as the Registrar directs within six months (section 42).",
          labels={"goodwill_terms": "'together with' or 'without'"}, defaults={"goodwill_terms": "together with"}),
    Draft("registered_user", P, "Registered user agreement", parties=["owner:Proprietor", "user:Registered User"],
          recitals=["The Proprietor owns the registered trade mark {brand_name}, No. {registration_no}, class "
                    "{tm_class}, and the parties wish the User to be entered as its registered user."],
          clauses=[
              "Permitted use|The User may use the mark on {products} in {territory}, {exclusivity}, for {term_period}.",
              "Control|The Proprietor has the right to control the quality of the goods and to inspect them and the "
              "place of manufacture.",
              "Application|The parties shall apply jointly to the Registrar under section 49 of the Trade Marks Act, "
              "1999 with this agreement and the affidavit it requires.",
              "Infringement|The User may call upon the Proprietor to sue for infringement, as section 52 provides.",
              "Royalty|Royalty is {royalty_rate} per cent of net sales.",
              "@termination", "@taxes", "@indemnity", *COMMON],
          note="File the application within the time allowed after signing.", defaults={"exclusivity": "non-exclusively"}),
    Draft("software_services", T, "Software services agreement", parties=["client:Client", "vendor:Service Provider"],
          recitals=["The Client requires software services, and the Service Provider is in that business."],
          clauses=[
              "Services|The Service Provider shall provide: {scope_details}, under statements of work signed by both.",
              "Acceptance|Each deliverable is tested within {testing_days} days; defects reported are corrected and "
              "retested.",
              "Fees|Fees are Rs. {fee_amount} {fee_basis}, payable within {payment_days} days of invoice.",
              "Service levels|The service levels are: {service_level_details}.",
              "Intellectual property|On payment, rights in the deliverables made for the Client belong to the Client. The "
              "Service Provider keeps its pre-existing tools and gives a perpetual licence to use them within the "
              "deliverables. Open-source components are listed with their licences.",
              "Data protection|The Service Provider processes personal data only on the Client's instructions, keeps "
              "reasonable security safeguards, reports a breach at once and complies with the Information Technology "
              "Act, 2000 and, as it comes into force, the Digital Personal Data Protection Act, 2023.",
              "Warranty and liability|Deliverables are free from material defects for {warranty_days} days. Total "
              "liability is limited to the fees paid in the preceding twelve months, except for breach of confidence, "
              "data protection or intellectual property.",
              "@term", "@termination", "@taxes", "@confidentiality", "@indemnity", "@force", *COMMON],
          note=STAMP, defaults={"testing_days": "15", "payment_days": "30", "warranty_days": "90", "fee_basis": "per month"}),
    Draft("internet_services", T, "Internet services agreement", parties=["vendor:Service Provider", "client:Subscriber"],
          recitals=["The Service Provider holds the licence or authorisation required to provide internet services."],
          clauses=[
              "Service|The Service Provider shall provide {service_details} at {premises} with an assured uptime of "
              "{uptime_rate} per cent a month.",
              "Charges|Installation charges are Rs. {setup_amount} and monthly charges Rs. {monthly_amount}, payable in "
              "advance.",
              "Acceptable use|The Subscriber shall not use the service for unlawful content, spam, intrusion or reselling "
              "without consent.",
              "Logs and law|The Service Provider keeps records and gives information to authorities as the law and "
              "CERT-In directions require.",
              "Suspension|The service may be suspended for non-payment or unlawful use, after notice where possible.",
              "Outages|For downtime beyond the assured level the Subscriber gets a credit in proportion.",
              "@term", "@termination", "@taxes", *COMMON],
          note=STAMP, defaults={"uptime_rate": "99"}),
    Draft("privacy_policy", T, "Privacy policy and user agreement", style="plain", heading="Privacy policy and terms of use",
          witnesses=False,
          clauses=[
              "About us|{business_name} (we) runs {website}. By using it you accept these terms.",
              "Information we collect|We collect: {data_collected_details}. We also collect technical data such as your "
              "device, browser and pages visited.",
              "Why we use it|We use it to provide our services, answer you, bill, prevent fraud, meet the law and, only "
              "with your consent, send offers.",
              "Consent and choice|We process personal data on your consent or another lawful ground. You may withdraw "
              "consent at any time, as easily as you gave it; services that need the data may then stop.",
              "Sharing|We share data only with service providers who work for us under contract, with payment partners, "
              "and with authorities when the law requires. We do not sell personal data.",
              "Retention and security|We keep data only as long as the purpose or the law needs, and protect it with "
              "reasonable security safeguards. We will tell you and the authorities of a breach as the law requires.",
              "Your rights|You may ask to see, correct, update or erase your data and nominate a person to act for you. "
              "Write to {grievance_email}.",
              "Children|We do not knowingly process data of anyone under 18 without verifiable consent of a parent.",
              "Cookies|We use cookies needed to run the site, and others only with your consent.",
              "Terms of use|You shall give true information, keep your password safe, and not misuse the site, copy its "
              "content or upload unlawful material. We may suspend an account that does.",
              "Liability|To the extent the law allows, we are not liable for indirect loss from use of the site.",
              "Grievance officer|{grievance_officer}, {grievance_email}. Complaints are acknowledged within 24 hours and "
              "resolved within the time the Information Technology Rules allow.",
              "Law and courts|These terms are governed by the laws of India; courts at {city} have jurisdiction.",
              "Changes|We may change this policy and will show the date of the latest version: {effective_date}.",
          ],
          note="Obligations of the DPDP Act, 2023 apply in full from May 2027; review the policy before then."),
    Draft("software_escrow", T, "Software escrow agreement", parties=["vendor:Developer", "client:Licensee", "agent:Escrow Agent"],
          recitals=["The Developer has licensed {software_name} to the Licensee, and both wish the source code to be held "
                    "safely by the Escrow Agent."],
          clauses=[
              "Deposit|The Developer shall deposit the source code and build documents within {deposit_days} days and "
              "update the deposit with each new version.",
              "Verification|The Escrow Agent may verify the deposit at the Licensee's cost.",
              "Release|The Agent releases the deposit to the Licensee if the Developer becomes insolvent, stops the "
              "business or fails to maintain the software despite {notice_days} days' notice, after giving the Developer "
              "{reply_days} days to dispute it.",
              "Use after release|The Licensee may use the code only to maintain the software for itself.",
              "Fees|The Agent's fee of Rs. {fee_amount} a year is paid by {fee_payer}.",
              "Agent's liability|The Agent holds the deposit with care and is liable only for wilful default or gross "
              "negligence.",
              "@term", "@confidentiality", *COMMON],
          note=STAMP, defaults={"deposit_days": "15", "reply_days": "15", "fee_payer": "the Licensee"}),
    Draft("website_development", T, "Website development agreement", parties=["client:Client", "vendor:Developer"],
          recitals=["The Client wants a website for its business of {business}."],
          clauses=[
              "Work|The Developer shall design, build and launch the website as described: {scope_details}.",
              "Milestones|The work is delivered in these stages: {deliverable_details}.",
              "Fee|The fee is Rs. {fee_amount} (Rupees {fee_amount_words} only), payable: {payment_details}.",
              "Content|The Client provides its content and confirms it may lawfully use it.",
              "Ownership|On full payment the design, code made for the Client and the domain belong to the Client, with "
              "all credentials handed over.",
              "Support|Defects are corrected free for {warranty_days} days after launch; maintenance after that is "
              "charged at Rs. {monthly_amount} a month if wanted.",
              "@termination", "@taxes", "@confidentiality", "@indemnity", *COMMON],
          note=STAMP, defaults={"warranty_days": "90"}),
    Draft("website_transfer", T, "Transfer of rights in a website", heading="Agreement for transfer of a website",
          parties=["seller:Transferor", "buyer:Transferee"],
          recitals=["The Transferor owns the website {website}, including its domain name."],
          clauses=[
              "Transfer|The Transferor transfers all right, title and interest in the website, domain name, code, design, "
              "content, social media handles and customer data that may lawfully be transferred.",
              "Price|Rs. {price_amount} (Rupees {price_amount_words} only), payable: {payment_details}.",
              "Handover|Within {completion_days} days the Transferor shall transfer the domain at the registrar and hand "
              "over hosting, code and passwords.",
              "Personal data|Personal data is transferred only where the users' consent or the law permits.",
              "Warranties|The Transferor owns what it transfers, nothing infringes another's rights, and no dispute "
              "is pending.",
              "No competing site|The Transferor shall not run a confusingly similar website.",
              "@indemnity", "@confidentiality", *COMMON],
          note="The assignment of copyright in the content must be in writing and signed.", defaults={"completion_days": "15"}),
    Draft("payment_gateway", T, "Internet payment gateway merchant agreement",
          heading="Payment gateway merchant agreement", parties=["vendor:Payment Aggregator", "client:Merchant"],
          recitals=["The Payment Aggregator is authorised by the Reserve Bank of India to collect online payments for "
                    "merchants, and the Merchant sells {products} on {website}."],
          clauses=[
              "Service|The Aggregator shall accept payments from the Merchant's customers by cards, UPI, net banking and "
              "wallets and settle them to the Merchant's account within T+{settlement_days} working days.",
              "Fees|The Merchant pays {commission_rate} per cent per transaction plus taxes, deducted on settlement.",
              "Merchant's duties|The Merchant shall sell only lawful goods, show its refund and delivery terms, complete "
              "KYC and not store card data.",
              "Refunds and chargebacks|The Aggregator may recover refunds, reversed and disputed amounts from "
              "settlements or the deposit.",
              "Security and data|Both comply with the Reserve Bank's directions on payment aggregators, the PCI DSS "
              "standard and data protection law.",
              "Suspension|The Aggregator may hold settlement on reasonable suspicion of fraud, informing the Merchant.",
              "@term", "@termination", "@confidentiality", "@indemnity", *COMMON],
          note=STAMP, defaults={"settlement_days": "1", "commission_rate": "2"}),
]
