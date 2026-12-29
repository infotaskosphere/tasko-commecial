"""Each Meetrix page, Tax Rules and Books & Vouchers can be unticked on its own; nobody loses anything until then."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend import accounting_books
from backend.dependencies import _normalize_permissions
from backend.meetrix.common import require_page
from backend.modules.people_matrix.permissions.catalog import INCLUDED_PAGE_PARENTS, INHERITED_PERMISSION_FLAGS

PARTS = {flag: parent for flag, parent in INCLUDED_PAGE_PARENTS.items()
         if flag.startswith("can_view_meetrix_") or flag in ("can_view_tax_rules", "can_view_accounting_books")}


def _staff(**permissions):
    return SimpleNamespace(id="u1", role="staff", permissions=permissions, company_id="co1")


def test_every_part_follows_its_page_until_set():
    assert len(PARTS) == 9
    for part, parent in PARTS.items():
        assert INHERITED_PERMISSION_FLAGS[part] == parent
        out = _normalize_permissions({"role": "staff", "permissions": {parent: True}})["permissions"]
        assert out[part] is True, part
        out = _normalize_permissions({"role": "staff", "permissions": {parent: True, part: False}})["permissions"]
        assert out[part] is False, part


def _refused(call):
    with pytest.raises(HTTPException) as err:
        call()
    assert err.value.status_code == 403


def test_one_meetrix_page_can_be_unticked():
    on = {"can_access_meetrix": True, "can_view_meetrix": True}
    require_page(_staff(**on), "can_view_meetrix_ask")                       # never set: follows Meetrix
    _refused(lambda: require_page(_staff(**on, can_view_meetrix_ask=False), "can_view_meetrix_ask"))
    _refused(lambda: require_page(_staff(can_view_meetrix_ask=True), "can_view_meetrix_ask"))   # needs Meetrix itself


def test_books_posting_needs_the_page():
    poster = dict(can_post_journal_entries=True)
    accounting_books._need_post(_staff(**poster))
    _refused(lambda: accounting_books._need_post(_staff(**poster, can_view_accounting_books=False)))
