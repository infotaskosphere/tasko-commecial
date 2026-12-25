from backend.ledger_read import _picker

LINES = [{"account_id": "a", "entry_date": "2026-04-01"}, {"account_id": "b", "entry_date": "2026-05-01"},
         {"account_id": "a"}]


def test_lines_are_picked_as_the_database_would():
    pick = _picker({"company_id": "c", "account_id": {"$in": ["a"]}, "entry_date": {"$gte": "2026-04-01", "$lte": "2026-04-30"}})
    assert [x for x in LINES if pick(x)] == [LINES[0]]
    assert [x for x in LINES if _picker({"company_id": "c"})(x)] == LINES


def test_unusual_queries_go_to_the_database():
    assert _picker({"account_id": {"$in": ["a"]}}) is None
    assert _picker({"company_id": {"$in": ["c", "d"]}}) is None
    assert _picker({"company_id": "c", "debit": {"$gt": 0}}) is None
