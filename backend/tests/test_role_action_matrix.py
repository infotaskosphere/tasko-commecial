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
