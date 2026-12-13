"""Whose application is it: the attorney on record against the firm's agent code and name."""
import asyncio
import sys

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.trademark_portfolio as tp  # noqa: E402


def test_code_in_the_record_settles_it():
    assert tp.attorney_matches("Manthan Desai (Agent Code- 25092)", "25092", "") is True
    assert tp.attorney_matches("SOME OTHER FIRM 31234", "25092", "") is False
    assert tp.attorney_matches("Agent 125092", "25092", "") is None or tp.attorney_matches("Agent 125092", "25092", "") is False


def test_names_tally_ignoring_titles_order_and_punctuation():
    assert tp.attorney_matches("DESAI, Manthan", "25092", "Manthan Desai") is True
    assert tp.attorney_matches("Adv. Manthan Desai", "25092", "MANTHAN DESAI") is True
    assert tp.attorney_matches("Manthan R Desai", "25092", "Manthan Desai") is True
    assert tp.attorney_matches("Anand And Anand", "25092", "Manthan Desai") is False
    assert tp.attorney_matches("Manthan Shah", "25092", "Manthan Desai") is False


def test_nothing_on_record_or_nothing_to_compare_is_unknown():
    assert tp.attorney_matches("", "25092", "Manthan Desai") is None
    assert tp.attorney_matches("Anand And Anand", "25092", "") is None          # no name saved, no code in the record
    assert tp.attorney_matches("Agent code 31234", "25092", "") is False         # someone else's code is proof enough


def test_verdict_over_several_agents():
    agents = [{"agent_code": "25092", "name": "Manthan Desai"}, {"agent_code": "777", "name": "Firm One"}]
    assert tp.agent_verdict("Firm One", agents) == "match"
    assert tp.agent_verdict("Anand And Anand", agents) == "other"
    assert tp.agent_verdict("", agents) == "unverified"
    assert tp.agent_verdict("Anand And Anand", [{"agent_code": "25092", "name": ""}]) == "unverified"


def test_own_filter_hides_other_agents():
    assert tp.OWN["agent_check"] == {"$ne": "other"} and tp.OWN["relation"] == {"$ne": "opposition"}


@pytest.fixture
def firm(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_agent_check"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(tp, "db", new)

    async def fake_upsert(num, **kw):  # the "portal" says who the attorney is
        who = {"1405483": "SOME OTHER AGENCY", "5601364": ""}.get(num, "Manthan Desai")
        await new.trademark_sphere.update_one({"application_number": num}, {"$set": {"attorney": who}})
        return "updated"
    monkeypatch.setattr(tp, "upsert_application", fake_upsert)
    return new


def test_verification_job_marks_each_application(firm):
    async def go():
        await firm.tm_agents.insert_one({"id": "a1", "agent_code": "25092", "name": "Manthan Desai"})
        rows = [("1405483", "", None), ("5605716", "", None), ("5601364", "", None), ("5508454", "Anand", "own"), ("4963814", "Mine", None)]
        for num, att, rel in rows:
            await firm.trademark_sphere.insert_one({"id": num, "application_number": num, "attorney": att, "agent_codes": ["25092"],
                                                    **({"relation": rel} if rel else {})})
        await firm.trademark_sphere.update_one({"id": "4963814"}, {"$set": {"agent_check": "match", "agent_check_override": True, "attorney": "Zed"}})
        job = {"done": 0}
        await tp.verify_agents(job)
        got = {d["application_number"]: d.get("agent_check") async for d in firm.trademark_sphere.find({})}
        assert got == {"1405483": "other", "5605716": "match", "5601364": "unverified", "5508454": "match", "4963814": "match"}
        assert job["status"] == "done" and job["result"] == {"match": 2, "other": 1, "unverified": 1}
        # hidden from the portfolio view, still reachable on its own
        visible = [d["application_number"] async for d in firm.trademark_sphere.find(dict(tp.OWN))]
        assert "1405483" not in visible and len(visible) == 4
    asyncio.run(go())
