"""Punching in waits for the newest OneNexa software: older software on a Windows computer or a Mac is held back; phones,
exempted people, punching out, a failed check and a Mac with no installer to get are not."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "swv"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36"
PHONE = "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) OneNexa/1.5.0 Chrome/142.0 Electron/39.8.10 Safari/537.36"
MAC_BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Safari/605.1.15"


def software_agent(version):
    return ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"OneNexa/{version} Chrome/142.0 Electron/39.8.10 Safari/537.36")


@pytest.fixture(scope="module")
def env():
    with swapped_database("software_version") as e:
        raw = e[1]
        seed_company(raw, CO, "Version Firm")
        mods = ["finix", "records", "taskosphere", "documents"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def released(monkeypatch, env):
    """The published release is 1.5.20 unless a test says otherwise; nothing is remembered between tests."""
    from backend import desktop_software_version as sv

    said = {"text": "version: 1.5.20\nfiles:\n  - url: OneNexaSetup.exe\n", "mac": True}

    async def latest():
        if said["text"] is None:
            raise OSError("no network")
        return said["text"]

    async def mac_installer():
        return said["mac"]

    monkeypatch.setattr(sv, "_download_latest_yml", latest)
    monkeypatch.setattr(sv, "_mac_installer_exists", mac_installer)
    sv._release.update(version=None, mac=None, until=0.0)
    raw = env[1]
    for name in (sv.SEEN, "attendance", "desktop_agents", "desktop_agent_settings"):
        run(raw[name].delete_many({}))
    yield said


def who(env, agent, uid=f"{CO}-admin"):
    return {**headers(env[2], uid), "user-agent": agent}


def state(api, env, agent):
    r = api.get("/api/desktop/software", headers=who(env, agent))
    assert r.status_code == 200, r.text
    return r.json()


def punch(api, env, agent, action="punch_in"):
    return api.post("/api/attendance", json={"action": action}, headers=who(env, agent))


def test_older_software_cannot_punch_in_and_the_newest_can(api, env):
    old = state(api, env, software_agent("1.5.19"))
    assert old["blocked"] is True and old["required_version"] == "1.5.20" and old["current_version"] == "1.5.19"
    refused = punch(api, env, software_agent("1.5.19"))
    assert refused.status_code == 426 and "version 1.5.20" in refused.json()["detail"]
    assert state(api, env, software_agent("1.5.20"))["blocked"] is False
    assert punch(api, env, software_agent("1.5.20")).status_code == 200


def test_punching_out_is_never_held_back(api, env):
    assert state(api, env, software_agent("1.5.19"))["punched_in_today"] is False
    assert punch(api, env, software_agent("1.5.20")).status_code == 200
    assert state(api, env, software_agent("1.5.19"))["punched_in_today"] is True
    assert punch(api, env, software_agent("1.5.19"), "punch_out").status_code == 200


def test_phones_are_not_held_back(api, env):
    assert state(api, env, software_agent("1.5.19"))["blocked"] is True
    assert state(api, env, PHONE)["blocked"] is False
    assert punch(api, env, PHONE).status_code == 200


def test_a_mac_is_held_back_only_when_there_is_a_mac_installer(api, env, released):
    released["mac"] = False
    assert state(api, env, MAC)["blocked"] is False
    released["mac"] = True
    from backend import desktop_software_version as sv
    sv._release["until"] = 0.0
    s = state(api, env, MAC)
    assert s["blocked"] is True and s["download_url"].endswith("/OneNexa-mac.dmg")
    assert punch(api, env, MAC).status_code == 426
    assert state(api, env, MAC_BROWSER)["blocked"] is True       # the browser on that Mac too


def test_one_computer_does_not_speak_for_the_other_system(api, env):
    state(api, env, software_agent("1.5.19"))                    # old on Windows
    assert state(api, env, MAC_BROWSER)["blocked"] is False
    state(api, env, MAC)                                         # old on the Mac as well
    state(api, env, software_agent("1.5.20"))
    assert state(api, env, WINDOWS)["blocked"] is False and state(api, env, MAC_BROWSER)["blocked"] is True


def test_the_browser_on_the_same_computer_is_held_back_too(api, env):
    assert state(api, env, WINDOWS)["blocked"] is False          # nothing known about this person's computer
    state(api, env, software_agent("1.5.19"))                    # their software says which it is
    assert state(api, env, WINDOWS)["blocked"] is True
    assert punch(api, env, WINDOWS).status_code == 426
    state(api, env, software_agent("1.5.20"))                    # updated
    assert state(api, env, WINDOWS)["blocked"] is False


def test_an_older_desktop_agent_running_now_counts(api, env, released):
    from backend import desktop_agent_pairing as pairing

    run(env[1].desktop_agents.insert_one({"user_id": f"{CO}-admin", "company_id": CO, "agent_version": "4.7.0",
                                          "platform": "win32", "machine_name": "OLD-PC",
                                          "last_heartbeat": pairing._now().isoformat()}))
    assert state(api, env, WINDOWS)["blocked"] is False          # the release that carries the newest agent is not out yet
    from backend import desktop_software_version as sv
    released["text"] = f"version: {sv.AGENT_SHIPPED_IN}\n"
    sv._release["until"] = 0.0
    s = state(api, env, WINDOWS)
    assert s["blocked"] is True and s["machine_name"] == "OLD-PC"


def test_exempted_people_and_a_failed_check_are_not_held_back(api, env, released):
    released["text"] = None
    assert state(api, env, software_agent("1.0.0"))["blocked"] is False
    released["text"] = "version: 1.5.20\n"
    from backend import desktop_software_version as sv
    sv._release["until"] = 0.0
    assert state(api, env, software_agent("1.0.0"))["blocked"] is True
    run(env[1].desktop_agent_settings.insert_one({"company_id": CO, "exempt_user_ids": [f"{CO}-admin"]}))
    assert state(api, env, software_agent("1.0.0"))["blocked"] is False


def test_the_shipped_agent_release_is_noted():
    from backend import desktop_agent_setup as setup
    from backend import desktop_software_version as sv

    # A new LATEST_AGENT ships in a new software release: note that release in AGENT_SHIPPED_IN.
    assert (setup.LATEST_AGENT, sv.AGENT_SHIPPED_IN) == ("4.13.0", "1.5.21")
