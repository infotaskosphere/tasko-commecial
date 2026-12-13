"""Task boards: templates, columns, cards, SLA states, escalation."""
import asyncio
import sys
import types
import warnings
from datetime import date

import pytest
from fastapi import HTTPException

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_board as tb  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={})
TODAY = date(2026, 12, 13)


def run(c):
    return asyncio.run(c)


@pytest.fixture
def db(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_board_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(tb, "_need_view", lambda u: None)
    sent = []

    async def notify(t, m):
        sent.append(t)
    monkeypatch.setattr(tb, "_notify_managers", notify)
    tb._sent = sent
    return new


def test_ten_plus_templates_and_default_board(db):
    assert len(tb.TEMPLATES) >= 10 and all(len(t["columns"]) >= 3 for t in tb.TEMPLATES.values())
    out = run(tb.boards(USER))
    assert len(out["boards"]) == 1 and out["boards"][0]["template"] == "tm_filing"
    assert len(run(tb.boards(USER))["boards"]) == 1                      # the starter board is made once


def test_board_columns_and_card_lifecycle(db):
    b = run(tb.create_board(tb.BoardIn(name="Renewals 2027", template="renewal"), USER))
    assert b["columns"][-1] == "Renewed"
    with pytest.raises(HTTPException):
        run(tb.create_board(tb.BoardIn(name="x", columns=["only"]), USER))
    run(db.trademark_sphere.insert_one({"id": "m1", "application_number": "555", "class_number": "25"}))
    c = run(tb.create_card(tb.CardIn(board_id=b["id"], title="Renew ZED", tm_id="m1", fields={"fee": "9000", "junk": "x"}, due_date="2026-12-20"), USER))
    assert c["column"] == "Due soon" and c["fields"] == {"fee": "9000", "application_number": "555", "class_number": "25"}
    run(tb.move_card(c["id"], tb.MoveIn(column="Filed"), USER))
    with pytest.raises(HTTPException):
        run(tb.move_card(c["id"], tb.MoveIn(column="Nowhere"), USER))
    got = run(tb.cards(b["id"], USER))["cards"][0]
    assert got["column"] == "Filed" and got["sla"] in ("on_track", "approaching", "overdue")
    # removing the column a card is in moves it to the first column
    run(tb.update_board(b["id"], tb.BoardIn(name="R", columns=["Due soon", "Renewed"]), USER))
    assert run(tb.cards(b["id"], USER))["cards"][0]["column"] == "Due soon"
    with pytest.raises(HTTPException):
        run(tb.create_card(tb.CardIn(board_id=b["id"], title="bad", due_date="soon"), USER))
    run(tb.delete_board(b["id"], USER))
    assert run(db.tm_cards.count_documents({})) == 0


def test_sla_states():
    cols = ["A", "B", "Done"]
    f = lambda col, due: tb.sla_state({"column": col, "due_date": due}, cols, TODAY)
    assert f("A", "2026-12-10") == "overdue" and f("A", "2026-12-14") == "approaching" and f("A", "2026-12-30") == "on_track"
    assert f("A", None) == "none" and f("Done", "2026-12-01") == "done"        # done cards are never overdue


def test_overdue_cards_escalate_once_until_edited(db):
    b = run(tb.create_board(tb.BoardIn(name="B", template="blank"), USER))
    c = run(tb.create_card(tb.CardIn(board_id=b["id"], title="Late", due_date="2026-12-01"), USER))
    run(tb.create_card(tb.CardIn(board_id=b["id"], title="Fine", due_date="2027-01-01"), USER))
    assert run(tb.escalate_overdue_cards(TODAY)) == 1 and run(tb.escalate_overdue_cards(TODAY)) == 0
    run(tb.update_card(c["id"], tb.CardIn(board_id=b["id"], title="Late", due_date="2026-12-02"), USER))   # edited: re-armed
    assert run(tb.escalate_overdue_cards(TODAY)) == 1 and len(tb._sent) == 2
