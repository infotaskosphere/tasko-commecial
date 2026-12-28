"""The office computer's one combined check gives the same answers as the separate routes (made-up data)."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, OTHER = "cinbox", "cinbox2"
ROUTES = {"commands": "commands/pending", "depot": "depot-share/poll", "wa": "wa-archive/work",
          "history": "doc-history/asks", "docmatic": "docmatic/work"}
ALL = ",".join(ROUTES)


@pytest.fixture(scope="module")
def env():
    with swapped_database("inbox") as e:
        for co in (CO, OTHER):
            seed_company(e[1], co, f"Firm {co}")
            for uid in (f"{co}-admin", f"{co}-viewer"):
                run(e[1].desktop_agents.insert_one({"agent_id": f"pc-{uid}", "user_id": uid, "company_id": co, "machine_name": uid}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def inbox(api, env, who="admin", agent=None, want=ALL):
    return api.get(f"/api/desktop/inbox?agent_id={agent or f'pc-{CO}-{who}'}&want={want}", headers=H(env, who))


@pytest.mark.parametrize("who", ["admin", "viewer"])
def test_each_part_is_the_same_answer_as_its_own_route(api, env, who):
    together = inbox(api, env, who).json()
    assert together["success"] and set(together["parts"]) == set(ROUTES)
    for part, route in ROUTES.items():
        alone = api.get(f"/api/desktop/{route}?agent_id=pc-{CO}-{who}", headers=H(env, who))
        got = together["parts"][part]
        if alone.status_code == 200:
            assert got == alone.json(), part
        else:
            assert got["error"] == {"status": alone.status_code, "detail": alone.json()["detail"]}, part


def test_another_persons_computer_is_refused_and_only_named_parts_answer(api, env):
    other = inbox(api, env, "viewer", agent=f"pc-{OTHER}-admin").json()
    assert all(p["error"]["status"] == 404 for p in other["parts"].values()) and other["busy"] is False
    assert set(inbox(api, env, want="wa,nonsense,wa").json()["parts"]) == {"wa"}
    assert api.get(f"/api/desktop/inbox?agent_id=pc-{CO}-admin&want={ALL}").status_code in (401, 403)


def test_a_waiting_command_is_delivered_once_and_keeps_the_computer_busy(api, env):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    run(env[1].desktop_commands.insert_one({"id": "cmd1", "agent_id": f"pc-{CO}-admin", "company_id": CO, "type": "sync_now", "status": "pending",
                                            "created_at": now.isoformat(), "expires_at": (now + timedelta(hours=1)).isoformat()}))
    first = inbox(api, env, want="commands,docmatic").json()
    assert [c["id"] for c in first["parts"]["commands"]["commands"]] == ["cmd1"] and first["busy"] is True
    again = inbox(api, env, want="commands,docmatic").json()
    assert again["parts"]["commands"]["commands"] == []
