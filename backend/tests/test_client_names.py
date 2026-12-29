import asyncio
from types import SimpleNamespace as NS

from backend.server_modules.routes import client_management as cm


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, field, direction):
        self.rows.sort(key=lambda r: r.get(field) or "", reverse=direction < 0)
        return self

    async def to_list(self, length=None):
        return self.rows


class Clients:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def find(self, query, projection):
        self.asked.append((query, projection))
        wanted = [k for k, v in projection.items() if v]
        return Cursor([{k: r[k] for k in wanted if k in r} for r in self.rows])


def test_names_list_is_small_scoped_and_sorted(monkeypatch):
    clients = Clients([
        {"id": "2", "company_name": "Zed Example Traders", "client_type": "Private Limited", "notes": "x" * 500},
        {"id": "1", "company_name": "Abc Sample LLP", "client_type": "llp", "itr_data": {"big": 1},
         "assignments": [{"user_id": "u", "services": []}]},
    ])
    scope = {"departments": {"$in": ["gst"]}}

    async def visible(_):
        return scope

    monkeypatch.setattr(cm, "db", NS(clients=clients))
    monkeypatch.setattr(cm, "visible_clients_query", visible)
    rows = asyncio.run(cm.get_client_names(current_user=NS(id="u", role="staff")))

    assert [r["company_name"] for r in rows] == ["Abc Sample LLP", "Zed Example Traders"]
    assert rows[1]["client_type"] == "pvt_ltd"
    assert rows[0]["assignments"][0]["user_id"] == "u"
    assert not any("notes" in r or "itr_data" in r or "_id" in r for r in rows)
    assert clients.asked[0][0] == scope                      # same visibility rule as the full list
    assert clients.asked[0][1]["_id"] == 0


def test_names_route_is_not_read_as_a_client_id():
    paths = [r.path for r in cm.api_router.routes if "GET" in getattr(r, "methods", set())]
    names = next(i for i, p in enumerate(paths) if p.endswith("/clients/names"))
    by_id = next(i for i, p in enumerate(paths) if p.endswith("/clients/{client_id}"))
    assert names < by_id
