"""The server asks staff for a box (View, Create, Edit, Delete …) per page. The matrix has to offer that box."""
import re

import pytest

pytest.importorskip("mongomock_motor")

from backend import commercial_module_guard as guard  # noqa: E402
from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY  # noqa: E402
from backend.tests.e2e_env import swapped_database  # noqa: E402

PAGES = {(module, page["flag"]): page for module, data in MODULE_HIERARCHY.items() for page in data["pages"]}


def _walk(routes):
    from fastapi import routing

    for r in routes:
        if isinstance(r, routing._IncludedRouter):
            for c in r.effective_candidates():
                yield from _walk([c])
        elif isinstance(r, routing._EffectiveRouteContext) and isinstance(r.original_route, routing.APIRoute):
            yield r.path, r.methods
        elif isinstance(r, routing.APIRoute):
            yield r.path, r.methods


def _page_of(module, path):
    found = [(len(prefix), flag) for flag, prefixes in guard.FEATURE_PREFIXES.get(module, {}).items()
             for prefix in prefixes if path == prefix or path.startswith(prefix + "/")]
    return max(found)[1] if found else None


def test_every_box_the_server_asks_for_is_offered():
    missing = set()
    with swapped_database("boxes") as env:
        for raw_path, methods in _walk(env[0].router.routes):
            path = re.sub(r"\{[^}]+\}", "x", raw_path)
            module = guard.module_for_path(path)
            if not module:
                continue
            flag = _page_of(module, path[4:] if path.startswith("/api") else path)
            page = PAGES.get((module, flag))
            if not page:
                continue
            for method in methods:
                action = guard._required_action(method, path)
                if action and action not in page["actions"]:
                    missing.add((module, flag, action, f"{method} {path}"))
    assert not missing, sorted(missing)[:20]


def test_delete_and_approve_added_later_start_unticked():
    for page in PAGES.values():
        assert set(page.get("off_actions") or []) <= set(page["actions"]) & {"delete", "approve"}, page["flag"]
    assert "create" not in (PAGES[("taskosphere", "can_view_attendance")].get("off_actions") or [])   # punching in
    assert "create" in PAGES[("taskosphere", "can_view_attendance")]["actions"]
