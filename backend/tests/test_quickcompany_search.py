"""The trademark availability search: reading QuickCompany's pages, and never calling an unread name clear."""
import asyncio

import httpx
import pytest

from backend import quickcompany_pages as qc
from backend import scraper, trademark_sources
from backend.report_engine import build_report


def _card(number, slug, name, status="Registered", cls=14, owner="Sample Traders", agent="Sample Associates"):
    """One result as the site lays it out now: the whole card is the link (all names here are made up)."""
    agent_line = f"<span>·</span><span><b>Attorney:</b> {agent}</span>" if agent else ""
    return f"""
    <a href="/trademarks/{number}-{slug}">
      <div><h3>{name}</h3><div><b>Filed:</b> 04 Dec 2018</div></div>
      <div><span>IPIndia:Trademarks</span><span>{number}</span><span>{status}</span>
           <span>Class {cls}</span><span>Device</span></div>
      <div>[Class : {cls}] Imitation Jewellery</div>
      <div><span><b>Proprietor:</b> {owner}</span>{agent_line}</div>
      <img src="/images/{number}.png" alt="{name} device mark">
    </a>"""


def _page(cards, total, pages=1, query="zorvi"):
    links = "".join(f'<a href="/trademarks?page={n}&q={query}">{n}</a>' for n in range(1, pages + 1))
    return (f'<html><body><a href="/trademarks/watch">TM Watch</a><div role="status"><b>{total:,}</b> results for '
            f'“{query}”</div><section>{"".join(cards)}</section><nav>{links}</nav></body></html>')


NOTHING = ('<html><body><div><b>0</b> results for “qqq”</div>'
           '<h2>No trademarks found for “qqq”</h2></body></html>')


def test_a_result_is_read_whatever_the_tags_are():
    found = qc.parse_search_page(_page([_card(4000001, "zorvi", "Zorvi")], 1))
    assert found["recognised"] and found["total"] == 1
    card = found["cards"][0]
    assert (card["application_id"], card["name"], card["status"], card["class"]) == ("4000001", "Zorvi", "Registered", 14)
    assert card["applicant"] == "Sample Traders" and card["attorney"] == "Sample Associates"
    assert card["filing_date"] == "04 Dec 2018" and card["mark_type"] == "Device"
    assert card["mark_image_url"] == "https://www.quickcompany.in/images/4000001.png"


def test_names_with_punctuation_highlighting_and_no_slug_name():
    html = _page([
        _card(4000002, "zorvi-s", "Zorvi’s", status="Ready for Examination", agent=""),
        _card(4000003, "a1b2-zorvi-co", "<mark>Zorvi</mark> & Co"),
        _card(4000004, "9f0c", "Zorvina"),  # an address with no name in it
    ], 3)
    cards = {c["application_id"]: c for c in qc.parse_search_page(html)["cards"]}
    assert cards["4000002"]["name"] == "Zorvi’s" and cards["4000002"]["status"] == "Ready for Examination"
    assert cards["4000002"]["attorney"] is None
    assert cards["4000003"]["name"] == "Zorvi & Co"
    assert cards["4000004"]["name"] == "Zorvina"


def test_a_wrapped_card_is_read_too():
    html = """<html><body><div class="card"><a href="/trademarks/4000005-zorvi">Zorvi</a>
        <p>Filed: 01 Jan 2020</p><p>Objected</p><p>[Class : 25] Clothing</p></div></body></html>"""
    card = qc.parse_search_page(html)["cards"][0]
    assert (card["name"], card["status"], card["class"]) == ("Zorvi", "Objected", 25)


def test_nothing_found_is_told_apart_from_a_page_that_cannot_be_read():
    assert qc.parse_search_page(NOTHING) == {"cards": [], "total": 0, "last_page": None, "recognised": True}
    for unreadable in ("", "<html><body>Please wait…</body></html>", "\x8b\x02\x80{garbled", _page([], 4402)):
        assert qc.parse_search_page(unreadable)["recognised"] is False


def _serve(monkeypatch, answer):
    """Run the search against a made-up site; returns the list of addresses it asked for."""
    asked = []

    def handler(request):
        asked.append(request)
        return answer(request)

    real = httpx.AsyncClient
    monkeypatch.setattr(scraper.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), follow_redirects=True))
    monkeypatch.setattr(scraper, "PAGE_DELAY", 0)
    monkeypatch.setattr(scraper, "CLASS_DELAY", 0)

    async def no_image(url, client):
        return None

    monkeypatch.setattr(scraper, "_fetch_image_as_data_url", no_image)
    return asked


def test_search_reads_the_listed_pages_and_uses_the_class_filter(monkeypatch):
    def answer(request):
        page = int(request.url.params["page"])
        cls = request.url.params.get("classes[]")
        first = 4000100 if not cls else 4000100 + 1  # the class search overlaps the all-class one
        cards = [_card(first + page * 2 + i, "zorvi", "Zorvi", cls=int(cls or 14)) for i in range(2)]
        return httpx.Response(200, text=_page(cards, 4, pages=2))

    asked = _serve(monkeypatch, answer)
    got = asyncio.run(scraper.search_trademarks("zorvi", class_filters=[25]))
    assert got["complete"] and not got["truncated"]
    assert [int(r.url.params["page"]) for r in asked] == [1, 2, 1, 2]
    assert [r.url.params.get("classes[]") for r in asked] == [None, None, "25", "25"]
    assert "br" not in asked[0].headers["accept-encoding"]
    assert len({r["application_id"] for r in got["results"]}) == len(got["results"]) == 5


def test_an_unreadable_page_never_clears_a_name(monkeypatch):
    _serve(monkeypatch, lambda request: httpx.Response(200, text="<html><body>new design</body></html>"))
    got = asyncio.run(scraper.search_trademarks("zorvi"))
    assert got["complete"] is False and got["failed_pages"]
    report = build_report("zorvi", got)
    assert report["overall_status"] != "AVAILABLE" and report["search_incomplete"]


def test_a_list_cut_at_the_top_matches_is_not_a_clearance(monkeypatch):
    _serve(monkeypatch, lambda request: httpx.Response(
        200, text=_page([_card(4000200, "qwerty", "Qwerty", status="Abandoned")], 5000, pages=1)))
    got = asyncio.run(scraper.search_trademarks("zorvi"))
    assert got["truncated"] == [{"class": None, "total": 5000, "read": 1}]
    report = build_report("zorvi", got)
    assert report["overall_status"] == "CAUTION" and "5,000" in report["headline"]


def test_a_real_empty_result_is_still_available(monkeypatch):
    _serve(monkeypatch, lambda request: httpx.Response(200, text=NOTHING))
    got = asyncio.run(scraper.search_trademarks("qqq", class_filters=[9]))
    assert got["complete"] and build_report("qqq", got, class_filters=[9])["overall_status"] == "AVAILABLE"


def test_the_data_service_adds_marks_and_saved_reports_drop_pictures(monkeypatch):
    async def site(name, class_filters=None):
        return {"results": [{"application_id": "4000001", "name": "Zorvi", "status": "Unknown", "class": 14}],
                "complete": True, "failed_pages": [], "classes_failed": [], "truncated": []}

    async def service(name, cls=None, page=None):
        return {"data": [
            {"applicationNo": "4000001", "name": "Zorvi", "tmClass": "14", "trademarkStatus": "Registered"},
            {"applicationNo": "4000009", "name": "Zorvi", "tmClass": "14", "trademarkStatus": "Objected"}]}

    monkeypatch.setattr(trademark_sources, "search_trademarks", site)
    monkeypatch.setattr(trademark_sources.tmx, "configured", lambda: True)
    monkeypatch.setattr(trademark_sources.tmx, "available", lambda kind, reserve=0: True)
    monkeypatch.setattr(trademark_sources.tmx, "search", service)
    got = asyncio.run(trademark_sources.availability_search("zorvi", class_filters=[14]))
    assert [r["application_id"] for r in got["results"]] == ["4000001", "4000009"]
    assert got["results"][0]["status"] == "Registered" and got["sources"][-1] == "trademarx.in"
    report = build_report("zorvi", got, class_filters=[14])
    assert report["overall_status"] == "CONFLICT"

    report["all_results"][0]["mark_image_data_url"] = "data:image/png;base64,AAAA"
    saved = trademark_sources.for_storage(report)
    assert "mark_image_data_url" not in str(saved) and "mark_image_data_url" in str(report)


DETAIL = """<html><body><h1>Zorvi – <b>Sample Traders</b></h1>
<div><h2>Trademark information</h2>
  <div><div>Application ID</div><div>4000001</div></div>
  <div><div>Status</div><div><span>Registered</span></div></div>
  <div><div>Date of application</div><div>04 December 2018</div></div>
  <div><div>Classes</div><div>14</div></div>
  <div><div>Proprietor</div><div>Sample Traders<div>1 Sample Road, Sample City</div></div></div>
  <div><div>Agent</div><div>Sample Associates<div>2 Sample Lane</div></div></div>
  <div><div>Used since</div><div>01 April 2009</div></div>
  <div><div>Valid / upto</div><div>04 December 2028</div></div>
</div>
<div><div><h2>Goods &amp; services</h2><span>Class 14</span></div><div><p><b>Class 14</b> Imitation Jewellery</p></div></div>
<div><h2>Mark image</h2><img src="/img/z.png" alt="Zorvi device mark 4000001 trademark"></div>
<div><h2>Uploaded documents</h2>
  <div><div>1</div><div>TM-A (application)</div><div>04 Dec 2018</div></div>
  <div><div>2</div><div>Hearing Notice</div><div>09 Aug 2019</div></div></div>
</body></html>"""


def test_one_marks_own_page():
    data = qc.parse_detail_page(DETAIL, "4000001")
    assert data["word_mark"] == "Zorvi" and data["tm_status_raw"] == "Registered" and data["class_number"] == "14"
    assert data["proprietor"] == "Sample Traders" and data["address"] == "1 Sample Road, Sample City"
    assert data["attorney"] == "Sample Associates" and data["valid_upto"] == "04 December 2028"
    assert data["goods_and_services"] == "Class 14: Imitation Jewellery"
    assert data["trademark_image_url"].endswith("/img/z.png")
    assert [d["name"] for d in data["documents"]] == ["TM-A (application)", "Hearing Notice"]
    assert data["hearings"]["date"] == "09 Aug 2019"
    assert qc.parse_detail_page(DETAIL, "4999999") is None
    assert qc.parse_detail_page("<html><title>404</title><body>404 PAGE NOT FOUND</body></html>", "4000001") is None
    assert qc.find_detail_path('<a href="/trademarks/4000001-zorvi">x</a>', "4000001") == "/trademarks/4000001-zorvi"


@pytest.mark.parametrize("module", ["backend.quickcompany_trademark_router", "backend.trademark_sphere"])
def test_single_mark_lookup_goes_through_the_search(monkeypatch, module):
    router = __import__(module, fromlist=["x"])

    class Reply:
        def __init__(self, text):
            self.status_code, self.text = 200, text

    class Site:
        asked = []

        def get(self, url, **kw):
            self.asked.append(url)
            return Reply('<a href="/trademarks/4000001-zorvi">Zorvi</a>' if kw.get("params") else DETAIL)

    monkeypatch.setattr(router, "_qc_sess", lambda: Site())
    monkeypatch.setattr(router.time, "sleep", lambda s: None)
    router._tm_cache.clear()
    data = router._qc_fetch_by_app_number("4000001")
    assert data["tm_status"] == "Registered" and data["word_mark"] == "Zorvi"
    assert Site.asked[-1].endswith("/trademarks/4000001-zorvi")
    router._tm_cache.clear()
