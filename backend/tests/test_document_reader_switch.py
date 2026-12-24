import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.ai_document_reader import require_document_reader
from backend.modules.people_matrix.models_users import UserPermissions


def _user(**permissions):
    return SimpleNamespace(id="u1", email="staff@example.com", role="staff", permissions=UserPermissions(**permissions))


def test_document_reader_is_on_until_an_admin_switches_it_off():
    assert asyncio.run(require_document_reader(_user()))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(require_document_reader(_user(can_use_ai_document_reader=False)))
    assert refused.value.status_code == 403
