from backend.account_classification import classify
from backend.accounting_core import DEFAULT_ACCOUNTS
from backend.tally_groups import group_of

BY_CODE = {c: (n, t, s) for c, n, t, s in DEFAULT_ACCOUNTS}


def group(code):
    n, t, s = BY_CODE[code]
    return group_of({"code": code, "name": n, "type": t, **classify(code, t, s, n)})


def test_codes_and_names_are_unique():
    assert len(BY_CODE) == len(DEFAULT_ACCOUNTS)
    names = [n.lower() for _, n, _, _ in DEFAULT_ACCOUNTS]
    assert len(names) == len(set(names))


def test_standard_tally_ledgers_exist_under_the_right_group():
    expected = {
        "3000": "Capital Account", "3200": "Capital Account", "3050": "Capital Account", "3110": "Reserves & Surplus",
        "1320": "Fixed Assets", "1380": "Fixed Assets", "1385": "Fixed Assets", "1355": "Intangible Assets",
        "1700": "Investments", "1210": "Loans & Advances (Asset)", "1260": "Loans & Advances (Asset)", "1800": "Misc. Expenses (Asset)",
        "2710": "Loans (Liability)", "2720": "Loans (Liability)", "2730": "Loans (Liability)",
        "2110": "Duties & Taxes", "2130": "Duties & Taxes", "2201": "Duties & Taxes", "2210": "Duties & Taxes", "2230": "Duties & Taxes",
        "4010": "Sales Accounts", "4110": "Indirect Incomes", "4130": "Indirect Incomes",
        "5030": "Purchase Accounts", "5040": "Direct Expenses", "5210": "Indirect Expenses", "5290": "Indirect Expenses",
    }
    for code, grp in expected.items():
        assert code in BY_CODE, code
        assert group(code) == grp, (code, BY_CODE[code][0], group(code))
