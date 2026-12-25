"""Second copies left behind when clients are imported again. All names are made up."""
from backend import roc_sphere as roc


def _c(i, client, name="Sample Traders Private Limited", **over):
    return {"id": i, "client_id": client, "company_name": name, **over}


def test_leftover_copy_is_not_listed():
    items = [_c("old", "gone"), _c("new", "c1", name="Sample Traders Pvt. Limited".replace("Pvt.", "Private"))]
    assert [x["id"] for x in roc._without_leftovers(items, {"c1"})] == ["new"]


def test_leftover_with_something_the_current_record_lacks_is_kept():
    items = [_c("old", "gone", directors=[{"name": "A"}]), _c("new", "c1")]
    assert len(roc._without_leftovers(items, {"c1"})) == 2


def test_only_copy_and_hand_added_records_are_kept():
    items = [_c("old", "gone", name="Only One LLP"), _c("hand", None, name="Typed In LLP")]
    assert len(roc._without_leftovers(items, {"c1"})) == 2
    assert len(roc._without_leftovers(items, set())) == 2
