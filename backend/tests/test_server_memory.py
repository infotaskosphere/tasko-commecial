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
             "/sys/fs/cgroup/memory.stat": f"anon 1\ninactive_file {300 * MB}\nactive_file 5\n"}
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


def test_the_roc_reader_is_stopped_the_same_way(monkeypatch, tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text("import time; print('PROGRESS x', flush=True); time.sleep(60)")
    monkeypatch.setattr(roc_reader, "WORKER", str(worker))
    short(monkeypatch, 10)
    with pytest.raises(server_memory.ShortOfMemory):
        roc_reader._in_own_process({}, {})


def test_the_second_opinion_is_left_out_when_there_is_no_room(monkeypatch):
    monkeypatch.setattr(ocr_backup, "available", lambda: True)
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
