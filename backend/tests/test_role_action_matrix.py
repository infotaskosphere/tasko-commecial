from backend import roles_admin as ra


def _first_page():
    key, actions = next(iter(ra._PAGE_ACTIONS.items()))
    return key, ra._PAGE_FLAG_BY_KEY[key], actions


def test_matrix_keeps_only_declared_actions_for_pages_that_are_on():
    key, flag, actions = _first_page()
    out = ra._clean_matrix({key: [actions[0], "bogus"], "nope.page": ["view"]}, {flag: True})
    assert out == {key: [actions[0]]}


def test_matrix_drops_pages_that_are_off():
    key, flag, actions = _first_page()
    assert ra._clean_matrix({key: list(actions)}, {flag: False}) == {}


def test_matrix_rejects_non_lists():
    key, flag, _ = _first_page()
    assert ra._clean_matrix({key: "view"}, {flag: True}) == {}


def test_new_user_defaults_follow_saved_role(monkeypatch):
    import asyncio

    key, flag, actions = _first_page()
    mod_flag = next(m["flag"] for k, m in ra.MODULE_HIERARCHY.items() if key.startswith(k + "."))

    class Col:
        async def find_one(self, *_a, **_k):
            return {"key": "manager", "permissions": {mod_flag: True, flag: False}, "governance_matrix": {key: [actions[0]]}}

    monkeypatch.setattr(ra.role_settings, "get", Col().find_one)
    out = asyncio.run(ra.role_default_permissions("manager", {flag: True, mod_flag: True, "can_edit_tasks": True}))
    assert out[flag] is False and out["can_edit_tasks"] is True
    assert key not in out["governance_matrix"]  # ticks only exist for pages that are on

    class On:
        async def find_one(self, *_a, **_k):
            return {"key": "manager", "permissions": {mod_flag: True, flag: True}, "governance_matrix": {key: [actions[0]]}}

    monkeypatch.setattr(ra.role_settings, "get", On().find_one)
    out = asyncio.run(ra.role_default_permissions("manager", {}))
    assert out["governance_matrix"][key] == [actions[0]]
