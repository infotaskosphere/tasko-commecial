"""Ticks in the Permission Matrix that used to do nothing now open the page — and only with the tick."""
import asyncio

from backend.automation_engine import _allowed_channels
from backend.chatpilot import _can_view
from backend.databridge_common import can_use
from backend.models import User
from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY, follow_parents
from backend.whatsapp_hub import _matrix_allows_hub


def _staff(**permissions):
    return User.model_validate({"id": "u1", "email": "s@sample.test", "full_name": "Sample Staff", "role": "staff",
                                "permissions": permissions})


def test_automation_approvals_tick_lets_staff_approve():
    assert _allowed_channels(_staff()) == set()
    assert _allowed_channels(_staff(can_view_automation_approvals=True)) == {"whatsapp", "email"}
    assert _allowed_channels(_staff(can_view_automation_approvals=True,
                                    governance_matrix={"records.can_view_automation_approvals": ["view"]})) == set()


def test_whatsapp_hub_tick_opens_the_inbox_with_its_action_boxes():
    assert not _matrix_allows_hub(_staff(), "view")
    assert _matrix_allows_hub(_staff(can_access_whatsapp_hub=True), "delete")
    only_view = _staff(can_access_whatsapp_hub=True, governance_matrix={"records.can_access_whatsapp_hub": ["view"]})
    assert _matrix_allows_hub(only_view, "view")
    assert not _matrix_allows_hub(only_view, "create")
    assert not _matrix_allows_hub(only_view, "delete")


def test_databridge_and_chatpilot_follow_their_page_until_unticked():
    assert follow_parents({"can_view_compliance": True})["can_view_databridge"] is True
    assert can_use(_staff(can_view_compliance=True))
    assert not can_use(_staff(can_view_compliance=True, can_view_databridge=False))
    assert _can_view(_staff(can_view_engagex_whatsapp=True))
    assert not _can_view(_staff(can_view_engagex_whatsapp=True, can_view_chatpilot=False))


def _workbox_opens(user):
    from fastapi import HTTPException

    from backend.workbox import _need_view
    try:
        _need_view(user)
        return True
    except HTTPException as e:
        assert e.status_code == 403
        return False


def test_workbox_has_its_own_tick_and_follows_chatpilot_until_it_is_set():
    hub = {"can_view_engagex_whatsapp": True}
    for chatpilot, workbox, opens in ((None, None, True), (True, None, True), (False, None, False),
                                      (False, True, True), (True, False, False), (None, False, False)):
        ticks = {**hub, "can_view_chatpilot": chatpilot, "can_view_workbox": workbox}
        assert _workbox_opens(_staff(**ticks)) is opens, ticks
        assert bool(follow_parents(ticks)["can_view_workbox"]) is opens, ticks
    assert not _workbox_opens(_staff(can_view_workbox=True))          # the number is connected in the WhatsApp Hub
    assert not _workbox_opens(_staff())
    # unticking WorkBox leaves ChatPilot alone
    assert _can_view(_staff(can_view_engagex_whatsapp=True, can_view_workbox=False))


def test_pages_that_cannot_be_given_to_staff_are_marked():
    marked = {p["flag"] for m in MODULE_HIERARCHY.values() for p in m.get("pages", []) if p.get("admin_only")}
    assert {"can_manage_permissions", "can_view_roles", "can_view_master_data"} <= marked
    assert not marked & {"can_view_user_page", "can_access_whatsapp_hub", "can_view_automation_approvals"}


def test_lead_reading_skips_short_messages_and_pauses():
    from backend import whatsapp_hub
    assert not whatsapp_hub._worth_reading_for_leads("ok")
    assert not whatsapp_hub._worth_reading_for_leads("👍👍👍👍👍👍👍👍👍👍👍👍")
    assert whatsapp_hub._worth_reading_for_leads("Please send a quotation for GST filing")


def test_lead_reading_stops_asking_once_the_ai_limit_is_used_up(monkeypatch):
    from fastapi import HTTPException

    from backend import whatsapp_hub, whatsapp_lead_ai

    asked = []

    async def over_limit(message):
        asked.append(message)
        raise HTTPException(429, "quota")

    monkeypatch.setattr(whatsapp_lead_ai, "detect_and_extract_whatsapp_lead", over_limit)
    monkeypatch.setattr(whatsapp_hub, "_lead_ai_paused_until", 0.0)

    async def read_twice():
        for _ in range(2):
            await whatsapp_hub._process_whatsapp_lead_in_background(
                message="Please send a quotation for GST filing", jid="g", session_id="s", message_id="m",
                sender_phone=None, sender_name=None, group_subject=None)

    asyncio.run(read_twice())
    assert len(asked) == 1
