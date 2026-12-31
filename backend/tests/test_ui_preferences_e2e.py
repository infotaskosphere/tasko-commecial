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
        assert client.get("/api/ui-preferences", headers=admin).json() == {"module_tab_order": [], "module_tab_hidden": [], "sidebar_order": {}, "windows_guide": []}

        saved = client.put("/api/ui-preferences", headers=admin, json={
            "module_tab_order": ["accounts", "core", "Core", "<script>", "people-matrix"],
            "module_tab_hidden": ["aiweave"]})
        assert saved.status_code == 200, saved.text
        assert saved.json() == {"module_tab_order": ["accounts", "core", "people-matrix"], "module_tab_hidden": ["aiweave"], "sidebar_order": {}, "windows_guide": []}

        # Partial update keeps the other list; other users are unaffected.
        assert client.put("/api/ui-preferences", headers=admin, json={"module_tab_hidden": []}).json()["module_tab_order"] == ["accounts", "core", "people-matrix"]
        assert client.get("/api/ui-preferences", headers=staff).json()["module_tab_order"] == []


def test_sidebar_item_order_is_saved_cleaned_and_private():
    with swapped_database("uiprefs_side") as (app, raw, dep):
        seed_company(raw, "co-s", "Side Co")
        client = TestClient(app)
        admin, staff = headers(dep, "co-s-admin"), headers(dep, "co-s-viewer")
        saved = client.put("/api/ui-preferences", headers=admin, json={"sidebar_order": {
            "records": ["/clients", "/dsc-register", "/clients", "javascript:alert(1)", "/passvault"],
            "Bad Key!": ["/x"]}})
        assert saved.status_code == 200, saved.text
        assert saved.json()["sidebar_order"] == {"records": ["/clients", "/dsc-register", "/passvault"]}

        assert client.put("/api/ui-preferences", headers=admin, json={"sidebar_order": {"core": "nope"}}).status_code == 422

        # Tab-order updates do not wipe the menu order, and other users are unaffected.
        client.put("/api/ui-preferences", headers=admin, json={"module_tab_order": ["core"]})
        assert client.get("/api/ui-preferences", headers=admin).json()["sidebar_order"]["records"][0] == "/clients"
        assert client.get("/api/ui-preferences", headers=staff).json()["sidebar_order"] == {}

        # Reset = save an empty map.
        assert client.put("/api/ui-preferences", headers=admin, json={"sidebar_order": {}}).json()["sidebar_order"] == {}


def test_the_windows_guide_is_shown_once_to_each_person():
    with swapped_database("uiprefs_guide") as (app, raw, dep):
        seed_company(raw, "co-g", "Guide Co")
        client = TestClient(app)
        admin, staff = headers(dep, "co-g-admin"), headers(dep, "co-g-viewer")
        saved = client.put("/api/ui-preferences", headers=admin, json={"windows_guide": ["welcome", "open", "welcome", "<b>"]})
        assert saved.status_code == 200, saved.text
        assert saved.json()["windows_guide"] == ["welcome", "open"]
        client.put("/api/ui-preferences", headers=admin, json={"module_tab_order": ["core"]})            # kept by other changes
        assert client.get("/api/ui-preferences", headers=admin).json()["windows_guide"] == ["welcome", "open"]
        assert client.get("/api/ui-preferences", headers=staff).json()["windows_guide"] == []
