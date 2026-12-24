"""Staff list held on the attendance machine, and linking it to OneNexa people.

The machine already holds each person's ID (PIN) and name. OneNexa asks for that
list over ADMS (``DATA QUERY USERINFO``), keeps only ID and name on the device
record (never passwords, cards or fingerprints), links names that match exactly
and lets an administrator pick the rest.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

QUERY_COMMAND = "DATA QUERY USERINFO"
MAX_MACHINE_USERS = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _name_key(name) -> str:
    return " ".join(str(name or "").split()).casefold()


def parse_user_lines(raw: str, table: str) -> list[dict]:
    """ID and name from an upload. Lines read ``USER PIN=1<TAB>Name=...``;
    some firmware drops the ``USER`` word when the table is USERINFO/USER."""
    bare_allowed = str(table or "").strip().upper() in {"USERINFO", "USER"}
    found = []
    for line in str(raw or "").splitlines():
        line = line.strip()
        if line.upper().startswith("USER "):
            line = line[5:].strip()
        elif not (bare_allowed and line.upper().startswith("PIN=")):
            continue
        fields = dict(part.split("=", 1) for part in line.split("\t") if "=" in part)
        pin = str(fields.get("PIN") or "").strip()
        if pin.isdigit():
            found.append({"pin": int(pin), "name": str(fields.get("Name") or "").strip()[:60]})
    return found


async def queue_staff_query(db, sn: str, next_seq) -> bool:
    """Ask the machine for its staff list, unless the question is already waiting."""
    waiting = await db.identix_cmd_queue.find_one(
        {"device_serial": sn, "cmd_str": QUERY_COMMAND, "status": {"$in": ["pending", "sent"]}},
        {"_id": 0, "cmd_id": 1},
    )
    if waiting:
        return False
    await db.identix_cmd_queue.insert_one({
        "cmd_id": str(uuid.uuid4()), "seq_id": await next_seq(sn), "device_serial": sn,
        "cmd_str": QUERY_COMMAND, "status": "pending", "created_at": _now(), "sent_at": None,
    })
    return True


async def save_machine_users(db, device: dict, users: list[dict]) -> list[dict]:
    """Merge one upload into the device's list and return the whole list."""
    query = {"id": device["id"]}
    current = await db.identix_devices.find_one(query, {"_id": 0, "machine_users": 1}) or {}
    merged = {row["pin"]: row for row in current.get("machine_users") or []}
    merged.update({row["pin"]: row for row in users})
    rows = [merged[pin] for pin in sorted(merged)][:MAX_MACHINE_USERS]
    await db.identix_devices.update_one(
        query, {"$set": {"machine_users": rows, "machine_users_fetched_at": _now()}})
    return rows


async def people(db) -> list[dict]:
    return await db.users.find(
        {}, {"_id": 0, "id": 1, "full_name": 1, "identix_uid": 1, "is_active": 1}
    ).to_list(1000)


def _uid(value) -> Optional[int]:
    text = str(value if value is not None else "").strip()
    return int(text) if text.isdigit() else None


def exact_matches(machine_users: list[dict], users: list[dict]) -> list[tuple[dict, int]]:
    """(person, machine ID) pairs that cannot be mistaken: the full name is the
    same, appears once on each side, and neither side is linked yet."""
    taken = {_uid(u.get("identix_uid")) for u in users} - {None}
    on_machine, in_app = {}, {}
    for row in machine_users:
        on_machine.setdefault(_name_key(row.get("name")), []).append(row["pin"])
    for user in users:
        if user.get("is_active") is not False:
            in_app.setdefault(_name_key(user.get("full_name")), []).append(user)
    pairs = []
    for key, pins in on_machine.items():
        matches = in_app.get(key) or []
        if key and len(pins) == 1 and len(matches) == 1 and pins[0] not in taken \
                and _uid(matches[0].get("identix_uid")) is None:
            pairs.append((matches[0], pins[0]))
    return pairs


async def next_machine_id(db) -> int:
    """A new ID that neither the machine nor another person already uses."""
    used = {_uid(u.get("identix_uid")) for u in await people(db)}
    async for device in db.identix_devices.find({}, {"_id": 0, "machine_users": 1}):
        used.update(row["pin"] for row in device.get("machine_users") or [])
    while True:
        counter = await db.counters.find_one_and_update(
            {"_id": "identix_uid"}, {"$inc": {"seq": 1}}, upsert=True, return_document=True)
        value = counter.get("seq", 1)
        if value not in used:
            return value


async def unread_machine(db) -> Optional[str]:
    """Name of an active machine whose staff list has not been read yet. Giving
    out new IDs before that could overwrite people already on the machine."""
    async for device in db.identix_devices.find(
            {"is_active": True}, {"_id": 0, "name": 1, "serial_number": 1, "machine_users_fetched_at": 1}):
        if device.get("serial_number") and not device.get("machine_users_fetched_at"):
            return device.get("name") or device["serial_number"]
    return None
