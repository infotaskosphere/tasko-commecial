"""Per-user module tab order: saved on the user, cleaned, and private to that user."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, seed_company, swapped_database  # noqa: E402


def test_tab_order_round_trip_and_isolation():
    with swapped_database("uiprefs") as (app, raw, dep):
        seed_company(raw, "co-u", "UI Co")
        client = TestClient(app)
        admin, staff = headers(dep, "co-u-admin"), headers(dep, "co-u-viewer")
        assert client.get("/api/ui-preferences", headers=admin).json() == {"module_tab_order": [], "module_tab_hidden": []}

        saved = client.put("/api/ui-preferences", headers=admin, json={
            "module_tab_order": ["accounts", "core", "Core", "<script>", "people-matrix"],
            "module_tab_hidden": ["aiweave"]})
        assert saved.status_code == 200, saved.text
        assert saved.json() == {"module_tab_order": ["accounts", "core", "people-matrix"], "module_tab_hidden": ["aiweave"]}

        # Partial update keeps the other list; other users are unaffected.
        assert client.put("/api/ui-preferences", headers=admin, json={"module_tab_hidden": []}).json()["module_tab_order"] == ["accounts", "core", "people-matrix"]
        assert client.get("/api/ui-preferences", headers=staff).json()["module_tab_order"] == []
