"""ROC Sphere copies a company into its client record without erasing anything."""
import asyncio

from backend import roc_sphere


class _Clients:
    def __init__(self, saved):
        self.saved, self.written = saved, None

    async def find_one(self, query, projection=None):
        return self.saved

    async def update_one(self, query, change):
        self.written = change["$set"]


def _sync(monkeypatch, saved, **company):
    clients = _Clients(saved)
    monkeypatch.setattr(roc_sphere, "CLIENTS", clients)
    asyncio.run(roc_sphere._sync_company_to_client(
        {"client_id": "c1", "company_name": "SAMPLE PRIVATE LIMITED", "category": "private", **company}))
    return clients.written


def test_blank_details_are_not_written(monkeypatch):
    written = _sync(monkeypatch, {}, pan=None, registered_office_address="", cin=None, directors=[])
    for field in ("pan", "address", "cin", "llpin", "date_of_incorporation", "contact_persons"):
        assert field not in written


def test_filled_details_are_written(monkeypatch):
    written = _sync(monkeypatch, {}, category="llp", cin="AAA-0000", pan="AAAAA0000A",
                    designated_partners=[{"name": "Partner One", "din": "00000001"}])
    assert written["llpin"] == "AAA-0000" and written["pan"] == "AAAAA0000A"
    assert written["contact_persons"] == [
        {"name": "Partner One", "din": "00000001", "designation": "Designated Partner"}]


def test_contacts_are_kept_and_filled_in(monkeypatch):
    saved = {"contact_persons": [
        {"name": "Director One", "phone": "9000000000", "email": "one@example.com", "designation": "Owner"},
        {"name": "Office Accountant", "phone": "9000000001"},
    ]}
    written = _sync(monkeypatch, saved, directors=[
        {"name": "DIRECTOR ONE", "din": "00000001", "email": "other@example.com"},
        {"name": "Director Two", "din": "00000002"},
    ])
    one, accountant, two = written["contact_persons"]
    assert one == {"name": "Director One", "phone": "9000000000", "email": "one@example.com",
                   "designation": "Owner", "din": "00000001"}
    assert accountant == {"name": "Office Accountant", "phone": "9000000001"}
    assert two["din"] == "00000002"


def test_same_name_with_another_din_is_another_person(monkeypatch):
    saved = {"contact_persons": [{"name": "Director One", "din": "00000009"}]}
    written = _sync(monkeypatch, saved, directors=[{"name": "Director One", "din": "00000001"}])
    assert [p["din"] for p in written["contact_persons"]] == ["00000009", "00000001"]
