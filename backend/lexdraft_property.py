"""LexDraft: sale, lease, licence, mortgage, development, broking and family transfers of property."""
from __future__ import annotations

from backend.lexdraft_kit import Draft, property_schedule

S = "Sale of Property"
L = "Lease, Licence & Mortgage"
D = "Development & Broking"
F = "Family Property"

REG = ("Compulsorily registrable where it transfers or creates an interest in immovable property worth Rs. 100 or more "
       "(section 17, Registration Act, 1908). Pay stamp duty at the State rate; two attesting witnesses.")
COMMON = ["@notices", "@disputes", "@law", "@general"]

TITLE = ("Title|The {who} is the sole and absolute owner of the property, has a clear and marketable title, and has not "
         "sold, mortgaged, gifted, leased or agreed to transfer it to anyone else. No suit, attachment, acquisition or "
         "notice affects it.")


def title(who):
    return TITLE.replace("{who}", who)


def sale(key, heading, title_text, parties, recital, extra=(), note=REG, schedule_extra=()):
    seller = parties[0].split(":")[1]
    buyer = parties[1].split(":")[1]
    return Draft(
        key, S, title_text, heading=heading, style="deed", parties=parties,
        recitals=[*recital, f"The {seller} has agreed to sell the property described in the Schedule to the {buyer} "
                             "for the price stated below."],
        clauses=[
            f"Sale|In consideration of Rs. {{price_amount}} (Rupees {{price_amount_words}} only), the {seller} hereby "
            f"sells, conveys, transfers and assigns to the {buyer} the property described in the Schedule, with all "
            "rights, easements, fixtures and appurtenances, to hold it absolutely for ever.",
            "Payment|The price has been paid as follows: {payment_details}. Receipt of it is acknowledged.",
            f"Possession|The {seller} has today delivered vacant and peaceful possession to the {buyer}, with the "
            "original title papers.",
            title(seller), *extra,
            "Dues|All taxes, charges, electricity and water bills and society dues up to today are paid by the "
            f"{seller}; those after today are payable by the {buyer}.",
            f"Indemnity|The {seller} shall indemnify the {buyer} against any loss caused by a defect in title or by any "
            "claim arising before today.",
            f"Mutation|The {seller} shall sign every paper and do everything reasonably needed to have the property "
            f"mutated in the name of the {buyer}.",
            "Tax deducted|Tax deductible on this transfer under section 194-IA or the corresponding provision of the "
            "income-tax law in force has been deducted and will be deposited.",
        ],
        schedule=[*property_schedule(), *schedule_extra], note=note,
        labels={"payment_details": "How the price was paid (amount, date, mode, UTR/cheque)"})


DRAFTS = [
    Draft("sale_agreement_house", S, "Agreement for sale of a house", parties=["seller:Vendor", "buyer:Purchaser"],
          recitals=["The Vendor owns the house described in the Schedule.",
                    "The Vendor has agreed to sell it and the Purchaser to buy it."],
          clauses=[
              "Agreement to sell|The Vendor shall sell and the Purchaser shall buy the house for Rs. {price_amount} "
              "(Rupees {price_amount_words} only).",
              "Earnest money|The Purchaser has paid Rs. {earnest_amount} as earnest money, and shall pay the balance at "
              "the time of registration of the sale deed.",
              "Completion|The sale deed shall be executed and registered within {completion_days} days, after the "
              "Vendor has shown a marketable title and produced the no-dues certificates.",
              title("Vendor"),
              "Defect in title|If the title is found defective and the defect is not removed within the time allowed, "
              "the Purchaser may end this Agreement and receive back the earnest money with interest at "
              "{interest_rate} per cent a year.",
              "Default|If the Purchaser fails to complete, the Vendor may forfeit the earnest money to the extent of "
              "reasonable loss. If the Vendor fails, the Purchaser may claim refund with interest and damages, or "
              "specific performance under the Specific Relief Act, 1963.",
              "Possession|Vacant possession is given on execution of the sale deed.",
              "Expenses|Stamp duty and registration charges are borne by the Purchaser.",
              *COMMON],
          schedule=property_schedule("house"), note=REG + " An agreement with part possession must be registered.",
          defaults={"completion_days": "90", "interest_rate": "12"}),
    Draft("sale_agreement_coop", S, "Sale of a co-operative society flat (agreement)",
          heading="Agreement for sale of a flat in a co-operative housing society",
          parties=["seller:Transferor", "buyer:Transferee"],
          recitals=["The Transferor is a member of {society_name} holding shares No. {share_numbers} under share "
                    "certificate No. {certificate_no}, and occupies Flat No. {flat_no} described in the Schedule."],
          clauses=[
              "Agreement|The Transferor shall transfer the shares and the flat to the Transferee for Rs. {price_amount} "
              "(Rupees {price_amount_words} only), of which Rs. {earnest_amount} has been paid.",
              "Society's approval|The Transferor shall apply for the society's no objection and both shall sign the "
              "forms and pay the transfer fee and premium allowed by the bye-laws in equal shares.",
              "Completion|The balance is payable and possession given within {completion_days} days, against the deed of "
              "transfer.",
              "Dues and title|The Transferor shall pay all dues up to the date of possession, and confirms that the "
              "flat and shares are free from encumbrance.",
              *COMMON],
          schedule=["Flat, floor, wing and building|{property}", "Carpet area|{area}", "Society|{society_name}"],
          note=REG, defaults={"completion_days": "60"}),
    Draft("business_centre", S, "Business centre agreement", parties=["operator:Operator", "user:User"],
          recitals=["The Operator runs a business centre at {premises} with furnished work places and shared services."],
          clauses=[
              "Facility|The Operator permits the User to use {seat_count} work stations and the common services, "
              "including: {scope_details}. The User gets only permission to use; no tenancy or interest in the "
              "premises is created.",
              "Charges|The User shall pay Rs. {monthly_amount} a month in advance by the {due_day}, and a refundable "
              "deposit of Rs. {deposit_amount}.",
              "Use|The User shall use the facility only for lawful office work, follow the house rules, not sublet, and "
              "not keep hazardous goods.",
              "Address|The User may use the address for correspondence, and as a place of business for registrations only "
              "with the Operator's written consent.",
              "Lock-in|Neither party shall end this Agreement within the first {lock_in_months} months.",
              "@term", "@termination", "@taxes", *COMMON],
          note="Stamp as a licence under the State Stamp Act.", defaults={"due_day": "5th", "lock_in_months": "3"}),
    Draft("co_ownership", S, "Co-ownership agreement", parties=["first:First Co-owner", "second:Second Co-owner"],
          recitals=["The parties have together acquired the property described in the Schedule."],
          clauses=[
              "Shares|The First Co-owner owns {first_share} per cent and the Second Co-owner {second_share} per cent "
              "undivided share.",
              "Expenses and income|Taxes, repairs and loan instalments are borne, and rent and other income shared, in "
              "the same proportion.",
              "Use|Use of the property is as follows: {use_details}.",
              "Transfer|A co-owner wishing to sell shall first offer the share to the others at the price offered by a "
              "genuine buyer, giving {offer_days} days to accept.",
              "Decisions|Letting, major alteration and mortgage need the written consent of all co-owners.",
              *COMMON],
          schedule=property_schedule(), note="Stamp as an agreement; register if it divides rights.",
          defaults={"offer_days": "30"}),
    Draft("coop_transfer_deed", S, "Deed of transfer in a co-operative society", style="deed",
          heading="Deed of transfer of flat and shares in a co-operative society",
          parties=["seller:Transferor", "buyer:Transferee"],
          recitals=["The Transferor is a member of {society_name} and holds shares No. {share_numbers} and Flat No. "
                    "{flat_no}.", "The society has given its no objection to the transfer."],
          clauses=[
              "Transfer|In consideration of Rs. {price_amount} (Rupees {price_amount_words} only), received in full, the "
              "Transferor transfers to the Transferee the shares, the right to occupy the flat and all amounts standing "
              "to the Transferor's credit with the society.",
              "Possession|Vacant possession and the share certificate and original papers have been handed over.",
              "Membership|The Transferee agrees to become a member and to follow the bye-laws.",
              title("Transferor"),
              "Indemnity|The Transferor shall indemnify the Transferee against any claim relating to the period before "
              "today.",
          ],
          schedule=["Flat, floor, wing and building|{property}", "Carpet area|{area}", "Society|{society_name}"],
          note=REG),
    sale("sale_deed", "Sale deed", "Sale deed (general)", ["seller:Vendor", "buyer:Purchaser"],
         ["The Vendor acquired the property described in the Schedule under {title_details}."]),
    sale("sale_deed_minor", "Sale deed by the guardian of a minor", "Sale deed by guardian of a minor",
         ["seller:Guardian", "buyer:Purchaser"],
         ["The property described in the Schedule belongs to the minor {minor_name}, aged {minor_age} years, for whom "
          "the Guardian acts.",
          "The court of {court_name} has permitted the sale by its order dated {order_date} in {case_number}, as it is "
          "for the necessity or evident benefit of the minor."],
         extra=["Minor's benefit|The price will be applied for the benefit of the minor as the court has directed."],
         note=REG + " A natural guardian needs the court's prior permission (section 8, Hindu Minority and Guardianship "
                    "Act, 1956, or the Guardians and Wards Act, 1890)."),
    sale("sale_deed_agri", "Sale deed of agricultural land", "Sale deed of agricultural land",
         ["seller:Vendor", "buyer:Purchaser"],
         ["The Vendor owns and cultivates the agricultural land described in the Schedule, recorded in the revenue "
          "record as {revenue_record_details}."],
         extra=["Land laws|The Purchaser is eligible to hold agricultural land in the State, and the sale does not "
                "breach the ceiling, tenancy or fragmentation law. Standing crops, wells and trees pass with the land."],
         note=REG + " Many States restrict who may buy agricultural land; check before signing."),
    sale("sale_deed_mortgagee", "Sale deed by a mortgagee", "Sale deed by mortgagee", ["seller:Mortgagee", "buyer:Purchaser"],
         ["By a mortgage deed dated {mortgage_date}, {mortgagor_name} mortgaged the property to the Mortgagee with a "
          "power of sale.",
          "The mortgage money remains unpaid although notice of {notice_days} days or more was given."],
         extra=["Power of sale|The sale is made in exercise of the power under section 69 of the Transfer of Property "
                "Act, 1882. The surplus, after the debt and costs, is payable to the mortgagor."],
         note=REG + " A private power of sale is valid only in the cases section 69 allows; banks usually proceed under "
                    "the SARFAESI Act, 2002."),
    sale("sale_deed_joint_family", "Sale deed of joint family property", "Sale deed of joint family property",
         ["seller:Karta and Coparceners", "buyer:Purchaser"],
         ["The property described in the Schedule belongs to the Hindu undivided family of {family_name}, managed by "
          "its Karta, and the adult coparceners join in this deed.",
          "The sale is for legal necessity or the benefit of the estate, namely {necessity_details}."],
         extra=["Coparceners|Every adult coparcener, including daughters who are coparceners, joins and consents, and "
                "the minor coparceners, if any, are: {minor_list}."],
         note=REG + " All coparceners, including daughters, should sign."),
    Draft("lease_deed", L, "Lease deed (general)", style="deed", heading="Lease deed", parties=["lessor:Lessor", "lessee:Lessee"],
          recitals=["The Lessor owns the property described in the Schedule and has agreed to lease it to the Lessee."],
          clauses=[
              "Demise|The Lessor leases to the Lessee the property for {term_period} from {start_date} for use as "
              "{use_of_premises}.",
              "Rent|The rent is Rs. {monthly_amount} a month, payable in advance by the {due_day}, rising by "
              "{increase_rate} per cent every {increase_every}.",
              "Deposit|The Lessee has paid an interest-free deposit of Rs. {deposit_amount}, refundable on vacating after "
              "deducting dues and damage.",
              "Lessee's covenants|The Lessee shall pay the rent and utility charges, keep the property in good "
              "condition, not make structural changes or sublet without written consent, use it lawfully, and permit "
              "inspection on notice.",
              "Lessor's covenants|The Lessor shall pay property taxes, carry out structural repairs and ensure quiet "
              "enjoyment while the Lessee performs the covenants.",
              "Re-entry|If rent is unpaid for {cure_days} days or a covenant is broken and not remedied, the Lessor may "
              "determine the lease and re-enter by due process of law.",
              "Yielding up|At the end of the lease the Lessee shall hand back the property in the condition received, fair "
              "wear and tear excepted.",
              "@termination", "@taxes", *COMMON],
          schedule=property_schedule("leased property"),
          note="A lease from year to year, or for more than 11 months, must be registered. Pay stamp duty on rent and deposit.",
          defaults={"due_day": "5th", "increase_rate": "5", "increase_every": "year"}),
    Draft("commercial_lease", L, "Commercial lease agreement", parties=["lessor:Lessor", "lessee:Lessee"],
          recitals=["The Lessor owns commercial premises at {premises}."],
          clauses=[
              "Lease|The Lessor leases the premises, of about {area}, to the Lessee for {term_period} from {start_date}, "
              "for the Lessee's business of {business}.",
              "Rent and maintenance|The monthly rent is Rs. {monthly_amount} and maintenance charges Rs. "
              "{maintenance_amount}, payable by the {due_day}, with an increase of {increase_rate} per cent every "
              "{increase_every}.",
              "Fit-out|The Lessee has a rent-free period of {fit_out_days} days for fit-out, and may install its fittings "
              "and signage without damaging the structure.",
              "Deposit and lock-in|The security deposit is Rs. {deposit_amount}. Neither party may end the lease during "
              "the first {lock_in_months} months except for breach; a party that does so pays the rent for the balance of "
              "that period.",
              "Licences|The Lessee shall obtain the trade and other licences needed, and the Lessor shall give the "
              "no-objection letters required, including for GST registration.",
              "Insurance|The Lessor insures the building and the Lessee its own goods and third-party liability.",
              "@termination", "@taxes", "@indemnity", "@force", *COMMON],
          schedule=property_schedule("premises"), note="Register the lease if it exceeds 11 months.",
          defaults={"due_day": "5th", "increase_rate": "5", "increase_every": "year", "fit_out_days": "30",
                    "lock_in_months": "12"}),
    Draft("sub_lease", L, "Sub-lease deed", style="deed", heading="Deed of sub-lease", parties=["lessee:Sub-lessor", "sublessee:Sub-lessee"],
          recitals=["By a lease deed dated {original_date}, {head_lessor_name} leased the property described in the "
                    "Schedule to the Sub-lessor, with the right to sub-lease."],
          clauses=[
              "Sub-lease|The Sub-lessor sub-leases the property for {term_period} from {start_date}, a period ending "
              "before the head lease does, at Rs. {monthly_amount} a month.",
              "Head lease|The Sub-lessee has seen the head lease and shall not do anything that breaks its terms. The "
              "Sub-lessor shall keep the head lease alive and pay the head rent.",
              "Use and repairs|The property shall be used only as {use_of_premises}, kept in good condition and not "
              "further sublet.",
              "Determination|This sub-lease ends if the head lease ends.",
              "@termination", *COMMON],
          schedule=property_schedule("sub-leased property"),
          note="Check the head lease permits sub-letting. Register if more than 11 months."),
    Draft("lease_office_bank", L, "Lease of office premises to a bank", style="deed",
          heading="Lease deed for office premises to a bank", parties=["lessor:Lessor", "bank:Bank"],
          recitals=["The Bank wishes to take premises on lease for its branch or office, and the Lessor owns the "
                    "premises described in the Schedule."],
          clauses=[
              "Lease|The Lessor leases the premises to the Bank for {term_period} from {start_date}, with an option to "
              "the Bank to renew for {renewal_period} on {increase_rate} per cent higher rent.",
              "Rent|The rent is Rs. {monthly_amount} a month, paid by the {due_day} of the following month after "
              "deducting tax at source.",
              "Lessor's works|The Lessor shall, before possession, provide: {works_details}.",
              "Bank's rights|The Bank may install a strong room, safes, signage, an ATM, antennae and a generator and "
              "remove them on vacating. It may end the lease by {notice_days} days' notice, and may transfer it to a "
              "successor on amalgamation or restructuring.",
              "Sanctions|The Lessor confirms that the building plan permits bank use and that all approvals are held.",
              "Mortgage|The Lessor shall not mortgage the premises without telling the mortgagee of this lease.",
              *COMMON],
          schedule=property_schedule("premises"), note="Register the lease; banks usually need a title search report.",
          defaults={"due_day": "7th", "increase_rate": "15", "renewal_period": "5 years", "notice_days": "90"}),
    Draft("lease_furnished_house", L, "Lease of a furnished house", parties=["lessor:Landlord", "lessee:Tenant"],
          recitals=["The Landlord owns a furnished house at {premises} and the Tenant wishes to live in it."],
          clauses=[
              "Letting|The house with the furniture and fittings listed in the Schedule is let for {term_period} from "
              "{start_date} for residence only.",
              "Rent and deposit|Rent is Rs. {monthly_amount} a month, payable by the {due_day}; the deposit is Rs. "
              "{deposit_amount}.",
              "Care|The Tenant shall take care of the house and articles, pay electricity, water and gas charges, make "
              "good damage beyond fair wear and tear, and not keep pets or make alterations without consent.",
              "Return|On leaving, the Tenant shall hand back the house and every listed article.",
              "@termination", *COMMON],
          schedule=["House|{property}", "Furniture and fittings|{furniture_list}"],
          note="Use the State's tenancy or rent law where it applies; some States require registration of every tenancy.",
          labels={"furniture_list": "Furniture and fittings (one per line)"},
          defaults={"due_day": "5th"}),
    Draft("surrender_lease", L, "Deed of surrender of lease", style="deed", parties=["lessee:Lessee", "lessor:Lessor"],
          recitals=["By a lease deed dated {original_date}, the Lessor leased the property described in the Schedule to "
                    "the Lessee.", "The parties have agreed that the lease shall end before its time."],
          clauses=[
              "Surrender|The Lessee surrenders and the Lessor accepts the surrender of the lease with effect from "
              "{effective_date}.",
              "Possession|The Lessee has delivered vacant possession.",
              "Settlement|The Lessor has refunded the deposit after adjustments, being Rs. {refund_amount}, and neither "
              "party has any further claim against the other under the lease.",
          ],
          schedule=property_schedule(), note="Register the surrender where the lease was registered."),
    Draft("leave_licence", L, "Leave and licence agreement", parties=["licensor:Licensor", "licensee:Licensee"],
          recitals=["The Licensor is entitled to the premises described in the Schedule and has agreed to permit the "
                    "Licensee to use them temporarily."],
          clauses=[
              "Licence|The Licensor grants leave and licence to use the premises for {use_of_premises} for {term_period} "
              "from {start_date}. It is a permission only and creates no tenancy, lease or other interest.",
              "Licence fee and deposit|The licence fee is Rs. {monthly_amount} a month, payable by the {due_day}; the "
              "refundable deposit is Rs. {deposit_amount}.",
              "Licensee's duties|The Licensee shall pay utility charges, keep the premises in good order, not sublet or "
              "allow others to occupy them, and follow society rules.",
              "Licensor's access|The Licensor keeps legal possession and may enter at reasonable times.",
              "Vacating|On expiry or termination the Licensee shall vacate at once. Overstaying carries damages at twice "
              "the licence fee, without prejudice to eviction.",
              "Police verification|The Licensor shall submit the Licensee's particulars to the police as required.",
              "@termination", *COMMON],
          schedule=property_schedule("licensed premises"),
          note="In Maharashtra every leave and licence must be registered; elsewhere follow the State Act.",
          defaults={"due_day": "5th"}),
    Draft("simple_mortgage", L, "Simple mortgage deed", style="deed", parties=["mortgagor:Mortgagor", "mortgagee:Mortgagee"],
          recitals=["The Mortgagee has lent the Mortgagor Rs. {loan_amount}, and the Mortgagor has agreed to secure it by "
                    "a simple mortgage of the property described in the Schedule."],
          clauses=[
              "Covenant to pay|The Mortgagor shall repay Rs. {loan_amount} (Rupees {loan_amount_words} only) with "
              "interest at {interest_rate} per cent a year on or before {repayment_date}, and binds himself or herself "
              "personally to pay.",
              "Mortgage|The Mortgagor mortgages the property by way of simple mortgage, without delivering possession, "
              "and agrees that on default the Mortgagee may cause the property to be sold through the court and apply "
              "the proceeds to the debt.",
              title("Mortgagor"),
              "Care of property|The Mortgagor shall keep the property insured and in repair and pay all taxes.",
              "Redemption|On payment of all dues the Mortgagee shall reconvey the property at the Mortgagor's cost.",
          ],
          schedule=property_schedule("mortgaged property"), note=REG),
    Draft("conditional_sale_mortgage", L, "Mortgage by conditional sale", style="deed",
          heading="Deed of mortgage by conditional sale", parties=["mortgagor:Mortgagor", "mortgagee:Mortgagee"],
          recitals=["The Mortgagee has advanced Rs. {loan_amount} to the Mortgagor."],
          clauses=[
              "Conditional sale|The Mortgagor ostensibly sells the property described in the Schedule to the Mortgagee "
              "for Rs. {loan_amount} on condition that on default of payment of the sum with interest at "
              "{interest_rate} per cent a year by {repayment_date} the sale shall become absolute, and on payment it "
              "shall become void.",
              "Reconveyance|On payment within time the Mortgagee shall retransfer the property at the Mortgagor's cost.",
              "Foreclosure|The Mortgagee may sue for foreclosure after default as the law provides.",
              title("Mortgagor"),
          ],
          schedule=property_schedule("mortgaged property"),
          note=REG + " The condition must be in the same document (section 58(c), Transfer of Property Act)."),
    Draft("development_agreement", D, "Development agreement (owner and developer)",
          heading="Development agreement", parties=["owner:Owner", "developer:Developer"],
          recitals=["The Owner owns the land described in the Schedule and wishes it to be developed.",
                    "The Developer has the experience and finance to construct on it."],
          clauses=[
              "Grant|The Owner permits the Developer to develop the land by constructing {project_details}, at the "
              "Developer's cost and risk.",
              "Sharing|The Owner receives {owner_share_details} and the Developer the rest of the constructed area or "
              "sale proceeds.",
              "Approvals|The Developer shall obtain plan sanction and every approval, register the project under the Real "
              "Estate (Regulation and Development) Act, 2016 where required, and comply with it as promoter.",
              "Time|Construction shall begin within {start_days} days of sanction and be completed within "
              "{completion_period}. Delay beyond a grace of {grace_days} days carries Rs. {damages_amount} a month.",
              "Deposit|The Developer has paid a refundable deposit of Rs. {deposit_amount}.",
              "Owner's assurances|The title is clear and the Owner shall sign the applications and a power of attorney "
              "for the purpose.",
              "Quality and liability|The Developer is solely liable for construction quality, labour, accidents and "
              "purchasers' claims.",
              "@termination", "@indemnity", "@force", *COMMON],
          schedule=property_schedule("land"), note=REG, defaults={"start_days": "60", "grace_days": "180"}),
    Draft("transfer_development_rights", D, "Agreement to transfer development rights",
          heading="Agreement for transfer of development rights", parties=["seller:Transferor", "buyer:Transferee"],
          recitals=["The Transferor holds development rights (TDR / FSI) of {area} under development right certificate "
                    "No. {certificate_no} issued by {authority_name}."],
          clauses=[
              "Transfer|The Transferor shall transfer those rights to the Transferee for Rs. {price_amount} (Rupees "
              "{price_amount_words} only), payable: {payment_details}.",
              "Completion|The parties shall apply to the authority within {completion_days} days to endorse the transfer.",
              "Assurances|The certificate is valid, unused and unencumbered. If the authority refuses the transfer for a "
              "defect on the Transferor's side, the money is refunded with interest at {interest_rate} per cent.",
              *COMMON],
          note="Pay stamp duty as on a conveyance in the State; follow the local development control rules.",
          defaults={"completion_days": "30", "interest_rate": "12"}),
    Draft("construction_agreement", D, "Construction agreement (owner and builder)", heading="Construction agreement",
          parties=["owner:Owner", "builder:Contractor"],
          recitals=["The Owner wishes to construct {project_details} on the land at {premises}, according to the "
                    "sanctioned plans."],
          clauses=[
              "Work|The Contractor shall construct according to the sanctioned plans and specifications: "
              "{scope_details}.",
              "Price|The price is Rs. {price_amount} (Rupees {price_amount_words} only), paid in stages against "
              "certified progress: {payment_details}.",
              "Time|Work starts on {start_date} and is completed within {completion_period}. Delay carries Rs. "
              "{damages_amount} a week, up to {damages_cap} per cent of the price.",
              "Materials and labour|The Contractor supplies materials of approved quality and complies with labour and "
              "safety laws, including the OSH Code, 2020 and the building workers' welfare cess.",
              "Variations|No extra item is payable unless ordered in writing with its rate.",
              "Defects|Defects appearing within {defect_months} months of completion are rectified free. Retention of "
              "{retention_rate} per cent is released after that period.",
              "@termination", "@taxes", "@indemnity", "@force", *COMMON],
          note="Stamp as a works contract under the State Stamp Act.",
          defaults={"damages_cap": "5", "defect_months": "12", "retention_rate": "5"}),
    Draft("broker_buyer", D, "Broker and purchaser agreement", parties=["client:Purchaser", "broker:Broker"],
          recitals=["The Purchaser is looking for {property_wanted} and the Broker is a property broker registered "
                    "where the law requires."],
          clauses=[
              "Engagement|The Purchaser engages the Broker to find a suitable property within a budget of Rs. "
              "{budget_amount} in {locality}, for {term_period}.",
              "Brokerage|The Purchaser shall pay brokerage of {brokerage_rate} per cent of the price only if a purchase "
              "is completed with a seller introduced by the Broker.",
              "Duties|The Broker shall disclose what it knows about title and defects, and not take brokerage from the "
              "seller without telling the Purchaser. A real estate agent shall be registered under section 9 of the "
              "Real Estate (Regulation and Development) Act, 2016 for registered projects.",
              "@termination", "@taxes", *COMMON],
          note="Stamp as an agreement."),
    Draft("broker_seller", D, "Broker for selling a house", heading="Agreement appointing a broker to sell a house",
          parties=["client:Owner", "broker:Broker"],
          recitals=["The Owner wishes to sell the house at {premises}."],
          clauses=[
              "Appointment|The Owner appoints the Broker, {exclusivity}, to find a buyer at not less than Rs. "
              "{price_amount}, for {term_period}.",
              "Brokerage|Brokerage of {brokerage_rate} per cent is payable on registration of the sale deed with a buyer "
              "introduced by the Broker.",
              "Authority|The Broker may advertise and show the house. It may not sign any agreement or accept money for "
              "the Owner.",
              "@termination", "@taxes", *COMMON],
          note="Stamp as an agreement.", defaults={"exclusivity": "not exclusively", "brokerage_rate": "1"}),
    Draft("builder_broker", D, "Builder and broker agreement (sale of flats)",
          heading="Agreement between a builder and a broker for sale of flats", parties=["builder:Builder", "broker:Broker"],
          recitals=["The Builder is constructing the project {project_name} at {premises}, registered under RERA as "
                    "{rera_number}."],
          clauses=[
              "Appointment|The Builder appoints the Broker to market and procure buyers for the flats, not exclusively, "
              "for {term_period}.",
              "Brokerage|Brokerage of {brokerage_rate} per cent of the agreement value is payable after the buyer signs "
              "the registered agreement for sale and pays {trigger_rate} per cent of the price.",
              "Compliance|The Broker holds registration as a real estate agent, shall quote only approved prices and "
              "details, make no promise not in the registered project documents, and collect no money in its own name.",
              "@termination", "@taxes", "@indemnity", *COMMON],
          note="The agent must be registered with the State RERA.", defaults={"trigger_rate": "10", "brokerage_rate": "2"}),
    Draft("partition_deed", F, "Partition deed", style="deed", heading="Deed of partition",
          parties=["first:First Party", "second:Second Party"],
          recitals=["The parties are co-owners of the properties described in the Schedule, derived as follows: "
                    "{title_details}.", "They have agreed to divide them so that each holds a separate share."],
          clauses=[
              "Partition|From today the First Party takes absolutely: {first_property}. The Second Party takes "
              "absolutely: {second_property}.",
              "Release|Each party releases all claim to what is allotted to the other.",
              "Owelty|To equalise the shares, {equalisation_details}.",
              "Papers|Common title papers are kept by {custodian_name} and produced when needed.",
              "Dues|Each party bears taxes and dues on the share allotted from today.",
          ],
          schedule=["All properties before partition|{property_list}"], note=REG,
          labels={"first_property": "Share of the First Party", "second_property": "Share of the Second Party",
                  "equalisation_details": "Money paid to even the shares (or 'no payment is made')"},
          defaults={"equalisation_details": "no payment is made"}),
    Draft("gift_movable", F, "Gift deed of movable property", style="deed", heading="Deed of gift of movable property",
          parties=["donor:Donor", "donee:Donee"],
          recitals=["The Donor owns the movable property described in the Schedule and, out of natural love and "
                    "affection, wishes to give it to the Donee."],
          clauses=[
              "Gift|The Donor gives the property to the Donee voluntarily and without consideration, and has delivered it.",
              "Acceptance|The Donee accepts the gift.",
              "Title|The Donor was the absolute owner and the property is free from encumbrance.",
          ],
          schedule=["Property gifted|{asset_list}"],
          note="A gift of movables is complete by delivery or a registered deed (section 123, Transfer of Property Act)."),
    Draft("gift_immovable", F, "Gift deed of immovable property", style="deed", heading="Deed of gift of immovable property",
          parties=["donor:Donor", "donee:Donee"],
          recitals=["The Donor owns the property described in the Schedule and, out of natural love and affection, "
                    "wishes to give it to the Donee, who is the Donor's {relation}."],
          clauses=[
              "Gift|The Donor gives, grants and transfers the property to the Donee absolutely, voluntarily and without "
              "consideration.",
              "Possession|Possession has been delivered to the Donee.",
              "Acceptance|The Donee accepts the gift during the Donor's lifetime.",
              title("Donor"),
              "Value|For stamp duty the market value is Rs. {market_amount}.",
          ],
          schedule=property_schedule("gifted property"),
          note="Must be registered and attested by two witnesses (section 123, Transfer of Property Act)."),
    Draft("gift_to_trust", F, "Gift of land to a trust (temple, hospital, charity)", style="deed",
          heading="Deed of gift of property for a charitable or religious purpose", parties=["donor:Donor", "donee:Trust"],
          recitals=["The Donor owns the property described in the Schedule and wishes to give it for {purpose}."],
          clauses=[
              "Gift|The Donor gives the property absolutely to the Trust, to be used only for {purpose}.",
              "Use|The Trust shall construct and maintain what the purpose needs and shall not use the property for "
              "private profit.",
              "Acceptance|The Trust, through its trustees, accepts the gift.",
              title("Donor"),
              "Value|For stamp duty the market value is Rs. {market_amount}.",
          ],
          schedule=property_schedule("gifted property"),
          note="Register the deed. A condition returning the property on failure of the purpose must be drafted with care."),
    Draft("relinquishment_deed", F, "Relinquishment (release) deed", style="deed", heading="Deed of relinquishment",
          parties=["releasor:Releasor", "releasee:Releasee"],
          recitals=["The property described in the Schedule belonged to {owner_name}, who died on {death_date}, and the "
                    "parties are among the heirs who inherited it, or are otherwise co-owners of it."],
          clauses=[
              "Release|The Releasor releases and relinquishes to the Releasee all right, title and interest in the "
              "property, which is {release_terms}.",
              "No further claim|Neither the Releasor nor anyone claiming through the Releasor shall claim the share again.",
              "Mutation|The Releasor consents to the property being entered in the Releasee's name.",
          ],
          schedule=property_schedule(), note=REG,
          defaults={"release_terms": "without any consideration"}),
    Draft("exchange_deed", F, "Exchange deed", style="deed", heading="Deed of exchange", parties=["first:First Party", "second:Second Party"],
          recitals=["The First Party owns the First Property and the Second Party the Second Property described in the "
                    "Schedule, and they wish to exchange them."],
          clauses=[
              "Exchange|The First Party transfers the First Property to the Second Party, and the Second Party transfers "
              "the Second Property to the First Party.",
              "Difference|To equalise values, {equalisation_details}.",
              "Possession and papers|Possession and title papers have been exchanged.",
              "Title|Each party assures clear title to what that party gives and shall make good any loss if the other is "
              "deprived of it.",
          ],
          schedule=["First Property|{first_property}", "Second Property|{second_property}"],
          note=REG + " Stamp duty is on the property of higher value.",
          defaults={"equalisation_details": "no payment is made"}),
    Draft("cancellation_deed", F, "Cancellation deed", style="deed", heading="Deed of cancellation",
          parties=["first:First Party", "second:Second Party"],
          recitals=["The parties executed a {original_document} dated {original_date}, registered as {registration_details}.",
                    "They now wish to cancel it for the following reason: {reason_details}."],
          clauses=[
              "Cancellation|The said document is cancelled from today and neither party has any right or claim under it.",
              "Restitution|The money and possession received under it have been returned as follows: {payment_details}.",
              "Record|The parties consent to the entry of this cancellation in the registration and revenue records.",
          ],
          note="A completed registered sale cannot be undone by cancellation; a reconveyance is needed. Register this deed "
               "where the original was registered."),
]
