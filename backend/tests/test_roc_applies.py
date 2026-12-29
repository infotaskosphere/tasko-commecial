"""Which forms a company files (frontend/src/components/roc/pvt/applies.js), run with node. Made-up data."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[2] / "frontend/src/components/roc/pvt/applies.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")


def run(expression):
    code = f"import * as a from {json.dumps(MODULE.as_uri())}; process.stdout.write(JSON.stringify({expression}));"
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout)


def test_adt1_is_due_at_the_first_agm_or_after_five_years():
    due = lambda **k: run(f"a.auditorDue({json.dumps({'year': 2026, 'since': 0, 'first': False, **k})})")
    assert due(since=2021) and due(since=2019) and due(since=2026) and due(first=True, since=0)
    assert not due(since=2022) and not due(since=2025)
    assert due()                                       # not said: taken as due, and the screen says so
    assert due(since=2025, override=True) and not due(since=2020, override=False)
    assert run("[a.agmYear('2026-09-30', 2025), a.agmYear('2027-01-15', 2025), a.agmYear('', 2025)]") == [2026, 2026, 2026]


def small(**k):
    args = {"companyType": "private", "name": "Sample Private Limited", "capital": "1,00,000", "turnover": "500", "turnoverBefore": "400",
            "first": False, "members": [{"name": "Asha Sample", "shares": "60"}, {"name": "Kiran Sample", "shares": "40"}], **k}
    return run(f"a.smallCompany({json.dumps(args)})")


def test_small_company_files_mgt7a_and_others_mgt7():
    assert small()["small"]
    assert small(capital="100000000", turnoverBefore="1000000000")["small"]            # exactly 10 crore and 100 crore
    assert not small(capital="100000001")["small"] and not small(turnoverBefore="1000000001")["small"]
    # the limit is on the year before's turnover
    assert small(turnoverBefore="900000000", turnover="1500000000")["small"]
    assert not small(companyType="public")["small"] and not small(companyType="section_8")["small"]
    sub = small(members=[{"name": "Example Holdings Private Limited", "shares": "51"}, {"name": "Asha Sample", "shares": "49"}])
    assert not sub["small"] and "51.00%" in sub["why"]
    assert small(members=[{"name": "Example Holdings LLP", "shares": "50"}, {"name": "Asha Sample", "shares": "50"}])["small"]
    assert small(name="Sample (OPC) Private Limited", capital="200000000")["small"]


def test_mgt8_from_ten_crore_of_capital_or_fifty_of_turnover():
    need = lambda **k: run(f"a.needsMgt8({json.dumps(k)})")
    assert need(capital="100000000") and need(turnover="500000000") and need(asked="Yes")
    assert not need(capital="99999999", turnover="499999999") and not need()


def test_the_first_year_counts_a_company_formed_from_1_january():
    said = run("['2025-06-10', '2025-02-10', '10/02/2025', '2024-12-31', '', 'N/A'].map((d) => a.firstYear(d, 2025))")
    assert said == [True, True, True, False, False, False]


def test_shorter_notice_after_4_september_or_5_december_for_a_first_agm():
    late = lambda day, first=False: run(f"a.signedLate({json.dumps(day)}, 2025, {json.dumps(first)})")
    assert [late("2026-09-04"), late("2026-09-05"), late("05/09/2026"), late("")] == [False, True, True, False]
    assert [late("2026-09-05", True), late("2026-12-05", True), late("06/12/2026", True), late("2027-01-02", True)] == [False, False, True, True]

