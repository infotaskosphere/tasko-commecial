"""Reading a big scan must never take the website down: the reading is stopped instead."""
import asyncio
import subprocess
import sys
import time

import pytest

from backend import ocr_backup, roc_reader, server_memory
from backend import trademark_papers_api as papers

MB = 1 << 20


def short(monkeypatch, free):
    monkeypatch.setattr(server_memory, "free_mb", lambda: free() if callable(free) else free)


def test_file_cache_counts_as_free(monkeypatch):
    files = {"/sys/fs/cgroup/memory.max": str(1000 * MB), "/sys/fs/cgroup/memory.current": str(900 * MB),
             "/sys/fs/cgroup/memory.stat": f"anon 1\nfile {420 * MB}\nfile_mapped {100 * MB}\nshmem {20 * MB}\n"}
    monkeypatch.setattr(server_memory, "_text", lambda path: files.get(path, ""))
    assert server_memory.limit_and_free() == (1000, 400)
    files["/sys/fs/cgroup/memory.max"] = "max"
    assert server_memory.free_mb() is None and server_memory.room_for(10 ** 6)          # no limit known: never blocks


def test_a_reading_and_what_it_started_are_stopped_when_memory_runs_out(monkeypatch):
    began = time.monotonic()
    short(monkeypatch, lambda: 500 if time.monotonic() - began < 1.5 else 20)
    code = "import subprocess,sys;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(p.pid,flush=True);p.wait()"
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    with server_memory.watch(child.pid) as guard:
        started = int(child.stdout.readline())
        child.wait(20)
    assert guard.short and child.returncode == -9
    time.sleep(0.3)
    state = server_memory._text(f"/proc/{started}/stat").rpartition(")")[2].split()[:1]
    assert state in ([], ["Z"])                                    # gone too


def test_with_enough_memory_nothing_is_stopped(monkeypatch):
    short(monkeypatch, 500)
    child = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(1)"])
    with server_memory.watch(child.pid) as guard:
        child.wait(20)
    assert child.returncode == 0 and not guard.short


def test_the_person_is_told_and_the_job_ends(monkeypatch, tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text("import time; time.sleep(60)")
    monkeypatch.setattr(papers, "WORKER", str(worker))
    monkeypatch.setattr(server_memory, "room_for", lambda mb, wait=0: True)
    short(monkeypatch, 10)
    papers.JOBS["j"] = {"at": time.time(), "user": "u", "status": "reading", "progress": "", "missed": []}
    asyncio.run(papers._run("j", [("a.pdf", b"x")], "", [], None))
    job = papers.JOBS.pop("j")
    assert job["status"] == "failed" and "short of memory" in job["error"]


def test_one_file_that_does_not_fit_is_named_and_the_others_are_read(monkeypatch):
    tries = []

    def one(name, raw, until):
        tries.append(name)
        if name == "big.pdf":
            raise server_memory.ShortOfMemory()
        if name == "bad.pdf":
            raise RuntimeError("broken")
        return {"file": name, "kind": "pan", "values": {"signatory_name": "Sample Person"}, "dated": ""}, {"file": name, "kind": "PAN card", "note": ""}
    monkeypatch.setattr(papers, "_read_one", one)
    monkeypatch.setattr(server_memory, "room_for", lambda mb, wait=0: True)
    job = {}
    result = papers._read(job, [("big.pdf", b"1"), ("pan.jpg", b"2"), ("bad.pdf", b"3")])
    assert tries == ["big.pdf", "big.pdf", "pan.jpg", "bad.pdf"]            # the one that did not fit had a second try
    assert [f["key"] for f in result["fields"]] == ["signatory_name"]
    assert [f["note"] for f in result["files"]] == [papers.BUSY, "", "It could not be read. Is it password-protected or damaged?"]
    assert job["progress"] == "Reading 3 of 3: bad.pdf"


def test_the_roc_reader_tries_once_more(monkeypatch):
    tried = []

    def read(*_):
        tried.append(1)
        if len(tried) == 1:
            raise server_memory.ShortOfMemory()
        return {"fields": {}}

    async def nothing(*_):
        return {}
    monkeypatch.setattr(roc_reader, "_read", read)
    monkeypatch.setattr(roc_reader, "_learned", nothing)
    monkeypatch.setattr(roc_reader, "_ai_wanted", nothing)
    monkeypatch.setattr(roc_reader, "_keep_meetings", nothing)
    monkeypatch.setattr(server_memory, "room_for", lambda mb, wait=0: True)
    roc_reader.JOBS["j"] = {"at": time.time(), "user": "u", "status": "reading", "progress": "", "company": "c"}
    asyncio.run(roc_reader._run("j", {}, []))
    assert roc_reader.JOBS.pop("j")["status"] == "done" and len(tried) == 2


def test_the_website_gives_memory_back_when_it_has_grown(monkeypatch):
    size, given = [300], []
    monkeypatch.setattr(server_memory, "_own_mb", lambda: size[0])

    def give_back():
        given.append(size[0])
        size[0] = 320
    monkeypatch.setattr(server_memory, "give_back", give_back)

    async def run():
        task = asyncio.create_task(server_memory.keep_small(0.01))
        for now in (310, 500, 330, 480):                            # small growth is left alone
            size[0] = now
            await asyncio.sleep(0.1)
        task.cancel()
    asyncio.run(run())
    assert given == [500, 480]


def test_the_roc_reader_is_stopped_the_same_way(monkeypatch, tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text("import time; print('PROGRESS x', flush=True); time.sleep(60)")
    monkeypatch.setattr(roc_reader, "WORKER", str(worker))
    short(monkeypatch, 10)
    with pytest.raises(server_memory.ShortOfMemory):
        roc_reader._in_own_process({}, {})


def test_the_second_opinion_is_left_out_when_there_is_no_room(monkeypatch):
    monkeypatch.setattr(ocr_backup, "available", lambda: True)
    monkeypatch.setattr(ocr_backup, "WAIT", 0)
    monkeypatch.setattr(ocr_backup, "_save", lambda *a: None)
    monkeypatch.setattr(ocr_backup.subprocess, "Popen", lambda *a, **k: pytest.fail("must not start"))
    short(monkeypatch, ocr_backup.NEEDS_MB - 1)
    assert ocr_backup.read([b"x", b"y"]) == [[], []]


def test_every_reading_process_goes_before_the_website():
    for path in (papers.WORKER, roc_reader.WORKER, ocr_backup.__file__):
        text = open(path, encoding="utf-8").read()
        assert "/proc/self/oom_score_adj" in text, path


def test_a_long_scan_is_drawn_one_page_at_a_time(monkeypatch):
    import pdf2image
    import pytesseract
    from PIL import Image

    from backend import roc_forms_dump as dump
    asked = []

    def draw(raw, first_page, last_page, **_):
        asked.append((first_page, last_page))
        return [Image.new("RGB", (10, 10))]
    monkeypatch.setattr(pdf2image, "convert_from_bytes", draw)
    monkeypatch.setattr(pdf2image, "pdfinfo_from_bytes", lambda raw: {"Pages": 3})
    monkeypatch.setattr(pytesseract, "image_to_string", lambda *a, **k: "Some words on this page")
    monkeypatch.setattr(ocr_backup, "one", lambda image, text: text)
    name = next(n for n in dir(dump) if "ocr" in n.lower() and callable(getattr(dump, n)) and "pdf" in n.lower())
    text, pages = getattr(dump, name)(b"%PDF")
    assert asked == [(1, 1), (2, 2), (3, 3)] and pages == 3 and text.count("[OCR PAGE") == 3
