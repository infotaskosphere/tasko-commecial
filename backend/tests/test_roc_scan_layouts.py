"""Statement layouts that were once read wrongly. All names and figures here are made up."""
from backend import roc_reader_parse as parse, roc_reader_solve as solve, roc_related as related


def line(y, *cells, page=1):
    """A printed line from (text, left, right) cells."""
    return parse.Line(page, [parse.Word(text, 95.0, (left, y, right, y + 24)) for text, left, right in cells])


def words(y, text, *figures, page=1):
    """A label at the left margin with its figures in the usual two columns."""
    cells, x = [], 100
    for word in text.split():
        cells.append((word, x, x + 14 * len(word)))
        x += 14 * len(word) + 10
    for figure, right in zip(figures, (1200, 1450)):
        cells.append((figure, right - 12 * len(figure), right))
    return line(y, *cells, page=page)


def sheet(rows, heading="Balance Sheet as at 31st March, 2026", page=1):
    lines = [words(40, "SAMPLE TRADERS PRIVATE LIMITED", page=page), words(80, heading, page=page),
             words(120, "31st March, 2026 31st March, 2025", page=page)]
    lines += [words(160 + 40 * i, row[0], *row[1:], page=page) for i, row in enumerate(rows)]
    return parse.Page(page, lines, False)


ROWS = [("(a) Share capital", "1,00,000", "1,00,000"), ("(b) Reserve & Surplus", "50,000", "40,000"),
        ("(a) Short-term borrowings", "25,000", "20,000"), ("(c) Other current liabilities", "5,000", "4,000"),
        ("TOTAL", "1,80,000", "1,64,000"),
        ("(c) Trade receivables", "1,00,000", "90,000"), ("(d) Cash and cash equivalents", "80,000", "74,000"),
        ("TOTAL", "1,80,000", "1,64,000")]


def figures(fin):
    return {key: (row["current"].value, row["previous"].value if row["previous"] else None)
            for key, row in fin["rows"].items()}


def test_dashes_right_of_the_last_column_do_not_shift_the_years():
    page = sheet(ROWS)
    page.lines[5].words.append(parse.Word("-", 90.0, (1600, 200, 1612, 224)))      # past the second column
    read = figures(parse.parse_financials([page]))
    assert read["reserves"] == (50000, 40000)


def test_a_payables_label_wrapped_after_creditors_is_not_filed_as_another_line():
    rows = [("(a) Share capital", "1,00,000", "1,00,000"), ("(B) total outstanding dues of creditors", "30,000", "20,000"),
            ("other than micro enterprises and small enterprises",), ("(d) Short-term provisions",),
            ("TOTAL", "1,30,000", "1,20,000"),
            ("(d) Cash and cash equivalents", "1,30,000", "1,20,000"), ("TOTAL", "1,30,000", "1,20,000")]
    read = figures(parse.parse_financials([sheet(rows)]))
    assert read["payables_other"] == (30000, 20000)
    assert read.get("short_term_provisions", (0, 0))[0] == 0


def test_bullets_a_scan_garbles_are_still_taken_off_the_label():
    for text in ("(©) Other current liabilities 1,000", "(） Other current liabilities 1,000",
                 "(€). Other Current abilities 1,000"):
        parts = text.rsplit(" ", 1)
        label, values = parse.split_row(words(10, parts[0], parts[1]), 1)
        assert parse.re.search(parse.ROWS["other_current_liabilities"][1], label, parse.re.I), label
        assert values[0][0] == 1000


def test_a_minus_sign_standing_apart_belongs_to_its_figure_but_a_nil_dash_does_not():
    apart = line(10, ("Profit", 100, 180), ("86.79", 1140, 1200), ("-", 1360, 1368), ("70.24", 1380, 1450))
    assert [v for v, _ in parse.split_row(apart, 2, 2)[1]] == [86.79, -70.24]
    nil = line(10, ("Profit", 100, 180), ("-", 1150, 1160), ("70.24", 1390, 1450))
    assert [v for v, _ in parse.split_row(nil, 2, 2)[1]] == [0, 70.24]


def test_unsecured_loan_and_unbilled_revenue_of_older_formats():
    rows = [("(a) Share capital", "1,00,000"), ("(a) Unsecured Loan", "25,000"), ("TOTAL", "1,25,000"),
            ("(b) Unbilled Revenue", "1,25,000"), ("TOTAL", "1,25,000")]
    read = figures(parse.parse_financials([sheet(rows)]))
    assert read["long_term_borrowings"][0] == 25000 and read["inventories"][0] == 125000


def test_nothing_on_a_balance_sheet_is_worked_out_below_nil():
    def option(value, y=1):
        return solve.choices([(parse.Found(value, 90.0, 1, (0, y, 10, y + 1)), 0)], {abs(value): {1}}, 0.0, "x")

    options = {"share_capital": option(1000.0), "payables_other": option(600.0), "short_term_provisions": option(600.0)}
    total = option(1600.0)
    seen = {600.0: {1}, 1000.0: {1}, 1600.0: {1}}
    chosen, _, _ = solve.balance(options, total, [["share_capital", "deferred_tax_liability", "payables_other",
                                                   "short_term_provisions"]], seen, {"deferred_tax_liability"},
                                 {"deferred_tax_liability": parse.Found(0.0, 40.0, 1, (0, 0, 1, 1))})
    assert chosen.get("deferred_tax_liability") is None or chosen["deferred_tax_liability"].value >= 0


def test_the_groups_accounts_are_not_mixed_with_the_companys_own():
    own = sheet(ROWS)
    group = sheet([("(a) Share capital", "9,00,000", "9,00,000"), ("Minority Interest", "1,000", "1,000")],
                  "Consolidated Balance Sheet as at 31st March, 2026", page=2)
    found = parse.statement_pages([own, group])
    assert [p.number for p in found["bs"]] == [1]
    assert parse.parse_financials([own, group])["consolidated"] is False


def test_minority_interest_is_its_own_line_when_only_group_accounts_are_uploaded():
    rows = [("(a) Share capital", "1,00,000", "1,00,000"), ("(2) Minority Interest", "40,000", "30,000"),
            ("(a) Long-term borrowings",), ("TOTAL", "1,40,000", "1,30,000"),
            ("(d) Cash and cash equivalents", "1,40,000", "1,30,000"), ("TOTAL", "1,40,000", "1,30,000")]
    fin = parse.parse_financials([sheet(rows, "Consolidated Balance Sheet as at 31st March, 2026")])
    read = figures(fin)
    assert fin["consolidated"] is True
    assert read["minority_interest"] == (40000, 30000)
    assert read.get("long_term_borrowings", (0, 0))[0] == 0


def test_a_date_in_the_notes_is_not_a_shareholder():
    page = parse.Page(1, [words(10, "Shareholders holding more than 5% shares"), words(50, "ASHA RAO 5,000"),
                          words(90, "March 2026"), words(130, "As at 2025")], False)
    assert [h["name"] for h in parse.parse_holdings([page])] == ["ASHA RAO"]


def test_signing_date_with_the_month_first_and_membership_written_mn():
    text = ["INDEPENDENT AUDITOR'S REPORT", "TO THE MEMBERS OF M/s SAMPLE TRADERS PRIVATE LIMITED",
            "M.N. 123456", "Date : September 02nd, 2026", "Emphasis of Matter: NIL"]
    page = parse.Page(1, [words(40 * i, t) for i, t in enumerate(text)], False)
    out = parse.parse_audit_report([page])
    assert out["membership_no"].value == "123456"
    assert out["signed_on"].value == "02/09/2026"
    assert out["company_name"].value == "SAMPLE TRADERS PRIVATE LIMITED"
    assert out["emphasis_of_matter"].value is False


def test_a_notification_quoted_in_the_report_is_not_the_signing_date():
    text = ["INDEPENDENT AUDITOR'S REPORT", "Notification No. G.S.R. 583(E) dated June 13, 2017, since the",
            "dated June 13, 2017, the company is exempt", "Date: 08th September, 2026"]
    out = parse.parse_audit_report([parse.Page(1, [words(40 * i, t) for i, t in enumerate(text)], False)])
    assert out["signed_on"].value == "08/09/2026" and not out["signed_on"].note


def test_a_udin_printed_with_a_character_missing_is_pointed_out():
    def page(text, scanned=False):
        return parse.Page(1, [words(10, text)], scanned)

    assert parse.short_udin([page("UDIN: 26000000ABCDEF123")]) == "26000000ABCDEF123"
    assert parse.short_udin([page("UDIN: 26000000ABCDEF1234")]) == ""
    assert parse.short_udin([page("UDIN: 26000000ABCDEF123", scanned=True)]) == ""


def test_a_loss_whose_minus_sign_was_lost_is_put_right_by_the_sum():
    def option(*values):
        cands = [(parse.Found(v, 90.0, 1, (0, 0, 1, 1)), i) for i, v in enumerate(values)]
        return solve.choices(cands, {abs(v): {1} for v in values}, 0.0, "x")

    options = {"revenue": option(900.0), "total_expenses": option(950.0), "profit_before_tax": option(50.0, -50.0),
               "current_tax": option(20.0), "profit_after_tax": option(70.0)}
    seen = {v: {1} for v in (900.0, 950.0, 50.0, 20.0, 70.0)}
    chosen, _ = solve.profit(options, seen, set(options), {}, 0.05)
    assert chosen["profit_before_tax"].value == -50.0 and chosen["profit_after_tax"].value == -70.0


def test_a_related_party_table_with_no_ruled_lines_is_laid_out_from_its_headings():
    def cell(text, left, top, right):
        return {"text": text, "box": [left, top, right, top + 27]}

    lines = [cell("NOTE: 28: Transactions with Related Parties", 178, 469, 520), cell("Name of Party", 218, 531, 337),
             cell("Relationship", 770, 529, 874), cell("Nature of Transaction", 989, 531, 1160),
             cell("Amount of", 1176, 518, 1270), cell("Transaction", 1180, 545, 1275), cell("Outstanding", 1333, 517, 1438),
             cell("Amount", 1338, 545, 1405), cell("Asha Rao", 218, 568, 328), cell("Director", 771, 568, 914),
             cell("Remuneration", 986, 569, 1103), cell("120", 1299, 569, 1335), cell("130", 1410, 569, 1443),
             cell("Vikram Sen", 217, 592, 374), cell("Director", 771, 592, 914), cell("Rent paid", 986, 594, 1101),
             cell("4x0", 1299, 592, 1336), cell("450", 1411, 592, 1445), cell("NOTE: 29: Contingent Liability", 179, 645, 604)]
    rows, roles, _ = related.rows_of(related._loose_grid(lines))
    assert roles["amount"] != roles["closing"]
    assert [(r["party"], r["nature"], r["amount"], r["closing"]) for r in rows] == [
        ("Asha Rao", "Remuneration", 120.0, 130.0), ("Vikram Sen", "Rent paid", 0.0, 450.0)]
    assert rows[1]["sure"] is False
