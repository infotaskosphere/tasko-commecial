"""Finished jobs, kept for a short while in a temporary folder of this server. Nothing goes into the database.

A result stays for an hour so the person can download it. Until the super admin's computer has taken its copy it may
stay up to a day. The oldest go first if the folder grows past its limit.
"""
from __future__ import annotations

import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict

ROOT = Path(tempfile.gettempdir()) / "onenexa-docmatic"
READY_FOR = 60 * 60
WAITING_FOR = 24 * 60 * 60
LIMIT = 800 * 1024 * 1024

JOBS: Dict[str, Dict[str, Any]] = {}


def new_folder() -> tuple:
    job = uuid.uuid4().hex
    folder = ROOT / job
    folder.mkdir(parents=True, exist_ok=False)
    return job, folder


def drop(job: str) -> None:
    JOBS.pop(job, None)
    shutil.rmtree(ROOT / job, ignore_errors=True)


def size_of(job: dict) -> int:
    return sum(f["size"] for f in job["files"])


def purge(now: float | None = None) -> None:
    now = now or time.time()
    for key, job in list(JOBS.items()):
        age = now - job["made"]
        if age > WAITING_FOR or (job["kept"] and age > READY_FOR):
            drop(key)
    used = sum(size_of(j) for j in JOBS.values())
    for key, job in sorted(JOBS.items(), key=lambda kv: (not kv[1]["kept"], kv[1]["made"])):
        if used <= LIMIT or now - job["made"] < 120:
            continue
        used -= size_of(job)
        drop(key)
