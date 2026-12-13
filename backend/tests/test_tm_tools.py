"""Renewal windows and fees, class finder, logo hash, domain input handling."""
import asyncio
import base64
import io
import sys
import types
import warnings
from datetime import date

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_tools as tt  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={})
TODAY = date(2026, 12, 13)


def run(c):
    return asyncio.run(c)


def test_renewal_windows_and_fees():
    f = lambda d: tt.renewal_state(date.fromisoformat(d), TODAY)
    assert f("2027-06-01") == "renew" and f("2028-01-01") is None            # more than a year away: not yet
    assert f("2026-12-01") == "late" and f("2026-07-01") == "late"            # within six months after expiry
    assert f("2026-05-01") == "restore"
    assert tt.renewal_fee("renew")["total"] == 9000 and tt.renewal_fee("late")["total"] == 13500
    assert tt.renewal_fee("restore")["total"] == 18000 and tt.renewal_fee("renew", False)["total"] == 10000


@pytest.fixture
def db(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_tools_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(tt, "_need_view", lambda u: None)
    run(new.trademark_sphere.insert_many([
        {"id": "a", "word_mark": "ACME", "application_number": "1", "class_number": "25", "tm_status": "Registered", "valid_upto": "2027-01-10", "proprietor": "Acme"},
        {"id": "b", "word_mark": "LATE", "application_number": "2", "class_number": "9", "tm_status": "Registered", "valid_upto": "2026-11-20"},
        {"id": "c", "word_mark": "FAR", "application_number": "3", "class_number": "9", "tm_status": "Registered", "valid_upto": "2031-01-01"},
        {"id": "d", "word_mark": "NOCLASS", "application_number": "4", "tm_status": "Pending", "goods_and_services": "Cotton shirts and garments"},
    ]))
    return new


def test_bulk_renewals_and_sheet(db, monkeypatch):
    rows = run(tt.renewal_rows(TODAY))
    assert [r["word_mark"] for r in rows] == ["LATE", "ACME"] and rows[0]["surcharge"] == 4500 and rows[1]["total"] == 9000
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(tt.renewals_xlsx(rows))).active
    assert ws["A2"].value == "2" and ws["G2"].value == "Renewal with surcharge" and ws["K4"].value == "=SUM(K2:K3)"


def test_class_finder_and_missing_class(db):
    assert tt.suggest_classes("We sell cotton shirts and footwear")[0]["class"] == 25
    assert tt.suggest_classes("restaurant and catering")[0]["class"] == 43 and tt.suggest_classes("zzz") == []
    assert run(tt.classify_missing(USER)) == {"suggested": 1}
    d = run(db.trademark_sphere.find_one({"id": "d"}))
    assert d["suggested_class"] == "25" and "class_number" not in d                                    # real class is never overwritten


def _img(color, shape=True):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (120, 120), "white")
    if shape:
        ImageDraw.Draw(im).ellipse((20, 20, 100, 100), fill=color)
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def test_logo_hash_similarity():
    red, blue, blank = tt.logo_hashes(_img("red")), tt.logo_hashes(_img("blue")), tt.logo_hashes(_img("red", False))
    assert tt.similarity(red, red) == 100 and tt.similarity(red, blue) >= 85          # same shape, different colour
    assert tt.similarity(red, blank) < tt.similarity(red, blue)


def test_logo_match_endpoint_rejects_junk_and_matches_cached(db):
    with pytest.raises(Exception):
        run(tt.logo_match(tt.LogoIn(image_base64="not-an-image"), USER))
    h = tt.logo_hashes(_img("red"))
    run(db.trademark_sphere.update_one({"id": "a"}, {"$set": {"trademark_image_url": "https://x/y.png", "logo_hash": {"d": str(h["d"]), "a": str(h["a"])}}}))
    out = run(tt.logo_match(tt.LogoIn(image_base64=base64.b64encode(_img("green")).decode()), USER))
    assert out["matches"][0]["word_mark"] == "ACME" and out["matches"][0]["similarity"] >= 85


def test_fetch_image_refuses_non_https_and_raw_ips():
    assert run(tt._fetch_image("http://x/y.png")) is None and run(tt._fetch_image("https://127.0.0.1/a.png")) is None


def test_domain_name_is_cleaned(monkeypatch):
    async def fake(host):
        return host.endswith(".com")
    monkeypatch.setattr(tt, "_resolves", fake)
    monkeypatch.setattr(tt, "_need_view", lambda u: None)
    out = run(tt.domains("My Brand!", USER))
    assert out["name"] == "mybrand" and [d["in_use"] for d in out["domains"]] == [False, True, False, False, False]
    with pytest.raises(Exception):
        run(tt.domains("!!", USER))
