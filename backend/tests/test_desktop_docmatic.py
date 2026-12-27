"""DocMatic over the API: permission, the job's files, and the copies kept on the super admin's computer (made-up data)."""
import base64
import io
import json
import threading
import time

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import desktop_docmatic as copies  # noqa: E402
from backend.docmatic import jobs  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, OTHER = "cdocm", "cdocm2"


@pytest.fixture(scope="module")
def env():
    with swapped_database("docmatic") as e:
        for co in (CO, OTHER):
            seed_company(e[1], co, f"Firm {co}")
            mods = ["taskosphere", "compliance"]
            run(e[1].commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods,
                                                                                 "selected_features": {"compliance": ["can_view_roc_sphere"]}}}))
            run(e[1].users.update_one({"id": f"{co}-viewer"}, {"$set": {"permissions.can_view_roc_sphere": True, "permissions.can_access_compliance": True}}))
            for uid, agent in ((f"{co}-admin", f"pc-{co}-admin"), (f"{co}-viewer", f"pc-{co}-viewer")):
                run(e[1].desktop_agents.insert_one({"agent_id": agent, "user_id": uid, "company_id": co, "machine_name": agent}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def sample_pdf():
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer)
    c.drawString(72, 700, "A made up page")
    c.showPage()
    c.save()
    return buffer.getvalue()


def make(api, env, who="viewer", **extra):
    reply = api.post("/api/docmatic/run", headers=H(env, who), data={"tool": "rotate", "options": json.dumps({"angle": 90}), **extra},
                     files=[("files", ("Lease deed (final).pdf", sample_pdf(), "application/pdf"))])
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_a_job_runs_and_only_its_maker_can_download_it(api, env):
    made = make(api, env)
    assert made["files"][0]["name"] == "Lease deed (final).pdf"
    got = api.get(f"/api/docmatic/job/{made['job']}/0", headers=H(env, "viewer"))
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert api.get(f"/api/docmatic/job/{made['job']}/zip", headers=H(env, "viewer")).content.startswith(b"PK")
    assert api.get(f"/api/docmatic/job/{made['job']}/0", headers=H(env)).status_code == 404
    assert not (jobs.ROOT / made["job"] / "in").exists() and not (jobs.ROOT / made["job"] / "job.json").exists()


def test_pages_and_plain_errors(api, env):
    pages = api.post("/api/docmatic/pages", headers=H(env, "viewer"), files=[("file", ("a.pdf", sample_pdf(), "application/pdf"))]).json()
    assert pages["total"] == 1 and pages["pages"][0]["image"].startswith("data:image/jpeg;base64,")
    bad = api.post("/api/docmatic/run", headers=H(env, "viewer"), data={"tool": "rotate"}, files=[("files", ("x.pdf", b"hello", "application/pdf"))])
    assert bad.status_code == 422 and "not a PDF" in bad.json()["detail"]
    assert api.post("/api/docmatic/run", headers=H(env, "viewer"), data={"tool": "nothing"}).status_code == 422


def test_someone_without_the_page_is_refused(api, env):
    run(env[1].users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions.can_view_docmatic": False}}))
    try:
        reply = api.post("/api/docmatic/run", headers=H(env, "viewer"), data={"tool": "rotate"}, files=[("files", ("a.pdf", sample_pdf()))])
        assert reply.status_code == 403
    finally:
        run(env[1].users.update_one({"id": f"{CO}-viewer"}, {"$unset": {"permissions.can_view_docmatic": ""}}))


def test_copies_go_only_to_the_super_admins_computer_of_that_firm(api, env):
    jobs.JOBS.clear()
    made = make(api, env)
    mine = api.get(f"/api/desktop/docmatic/work?agent_id=pc-{CO}-admin", headers=H(env)).json()
    assert [j["job"] for j in mine["jobs"]] == [made["job"]]
    assert api.get(f"/api/desktop/docmatic/work?agent_id=pc-{CO}-viewer", headers=H(env, "viewer")).json() == copies.NOT_SUPER_ADMIN
    other = H(env, co=OTHER)
    assert api.get(f"/api/desktop/docmatic/work?agent_id=pc-{OTHER}-admin", headers=other).json()["jobs"] == []
    assert api.get(f"/api/desktop/docmatic/file/{made['job']}/0?agent_id=pc-{OTHER}-admin", headers=other).status_code == 404
    assert api.get(f"/api/desktop/docmatic/file/{made['job']}/0?agent_id=pc-{CO}-admin", headers=H(env)).content.startswith(b"%PDF")
    api.post(f"/api/desktop/docmatic/kept/{made['job']}", headers=H(env), json={"agent_id": f"pc-{CO}-admin"})
    assert api.get(f"/api/desktop/docmatic/work?agent_id=pc-{CO}-admin", headers=H(env)).json()["jobs"] == []


def answer_as_computer(api, env, reply):
    """Play the super admin's computer: wait for the ask, then answer it."""
    for _ in range(80):
        asks = api.get(f"/api/desktop/docmatic/work?agent_id=pc-{CO}-admin", headers=H(env)).json()["asks"]
        if asks:
            api.post(f"/api/desktop/docmatic/answer/{asks[0]['ask']}", headers=H(env), json={"agent_id": f"pc-{CO}-admin", **reply(asks[0])})
            return
        time.sleep(0.2)


def screen(api, env, path, who, reply):
    got = {}
    asking = threading.Thread(target=lambda: got.update(r=api.get(path, headers=H(env, who))))
    asking.start()
    answer_as_computer(api, env, reply)
    asking.join(30)
    return got["r"]


def test_saved_files_show_each_person_their_own(api, env):
    rows = [{"id": "a1", "user_id": f"{CO}-viewer", "name": "Mine.pdf"}, {"id": "a2", "user_id": f"{CO}-admin", "name": "Theirs.pdf"}]
    mine = screen(api, env, "/api/desktop/docmatic/saved", "viewer", lambda a: {"rows": rows})
    assert [f["name"] for f in mine.json()["files"]] == ["Mine.pdf"] and "user_id" not in mine.json()["files"][0]
    data = base64.b64encode(b"%PDF-sample").decode()
    wrong = screen(api, env, "/api/desktop/docmatic/saved/a2", "viewer", lambda a: {"file": rows[1], "data": data})
    assert wrong.status_code == 404
    right = screen(api, env, "/api/desktop/docmatic/saved/a1", "viewer", lambda a: {"file": rows[0], "data": data})
    assert right.content == b"%PDF-sample"


def test_cut_outs_made_in_the_browser_are_kept_like_other_results(api, env):
    png = b"\x89PNG\r\n\x1a\n" + b"made up picture" * 200
    reply = api.post("/api/docmatic/keep", headers=H(env, "viewer"), files=[("files", ("Sample mug.png", png, "image/png"))])
    assert reply.status_code == 200 and reply.json() == {"kept": 1}
    work = api.get("/api/desktop/docmatic/work", headers=H(env), params={"agent_id": f"pc-{CO}-admin"}).json()
    job = next(j for j in work["jobs"] if j["tool"] == "cutout")
    assert [f["name"] for f in job["files"]] == ["Sample mug.png"] and job["files"][0]["size"] == len(png)
    got = api.get(f"/api/desktop/docmatic/file/{job['job']}/0", headers=H(env), params={"agent_id": f"pc-{CO}-admin"})
    assert got.content == png


def test_only_finished_pictures_are_kept(api, env):
    for name, body in (("Sample.png", b"not a picture at all"), ("Sample.pdf", sample_pdf())):
        reply = api.post("/api/docmatic/keep", headers=H(env, "viewer"), files=[("files", (name, body, "application/octet-stream"))])
        assert reply.status_code == 422, name


def test_the_cut_out_model_is_sent_as_it_is(api, env, tmp_path, monkeypatch):
    from backend.docmatic import api as docmatic_api

    monkeypatch.setattr(docmatic_api, "CUTOUT_MODEL", tmp_path / "missing.onnx")
    assert api.get("/api/docmatic/cutout-model", headers=H(env, "viewer")).status_code == 503
    model = tmp_path / "cutout.onnx"
    model.write_bytes(b"\x00" * 100_000)
    monkeypatch.setattr(docmatic_api, "CUTOUT_MODEL", model)
    got = api.get("/api/docmatic/cutout-model", headers={**H(env, "viewer"), "Accept-Encoding": "gzip"})
    assert got.status_code == 200 and got.headers["content-encoding"] == "identity" and int(got.headers["content-length"]) == 100_000
    assert api.get("/api/docmatic/cutout-model").status_code in (401, 403)
