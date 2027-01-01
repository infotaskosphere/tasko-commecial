"""The public website shows every plan's price and period the same way, however it was typed in Website Studio."""
from backend.website_config import _public_config


def _doc(items):
    return {"builder": {"pages": [{"sections": [{"type": "hero", "data": {"title": "Hi"}},
                                                {"type": "pricing", "data": {"items": items}}]}]}}


def _items(doc):
    return _public_config(doc)["builder"]["pages"][0]["sections"][1]["data"]["items"]


def test_missing_rupee_sign_period_and_plural_are_tidied():
    doc = _doc([
        {"name": "Starter Suite", "price": "₹9,999", "period": "/ Year", "description": "Any Three module with AI integration"},
        {"name": "Enterprise Custom", "price": "15,999", "period": "/ year", "description": "All the modules with AI Integration"},
    ])
    first, second = _items(doc)
    assert first == {"name": "Starter Suite", "price": "₹9,999", "period": "/ Year", "description": "Any Three modules with AI integration"}
    assert (second["price"], second["period"]) == ("₹15,999", "/ Year")
    assert doc["builder"]["pages"][0]["sections"][1]["data"]["items"][1]["price"] == "15,999"  # the input is not changed


def test_words_and_other_text_are_left_alone():
    kept = {"name": "Custom", "price": "Ask for price", "period": "per business", "description": "Any Five modules"}
    assert _items(_doc([dict(kept)])) == [kept]
    assert _items(_doc([{"name": "No details"}, None])) == [{"name": "No details"}, None]


def test_no_saved_website_still_works():
    assert _public_config(None)["builder"] is None
