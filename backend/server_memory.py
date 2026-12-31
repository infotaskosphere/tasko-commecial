"""Keeps the website running when a file needs a lot of memory.

Scans are read by separate processes (trademark papers, ROC papers, the backup photo reader, DocMatic). When all of
them together pass the server's memory limit, the system used to stop the website itself, for everybody. Now:
  * each reading process puts itself first in line (oom_score_adj), so the system stops it and not the website
  * room_for(): a reading waits until enough memory is free
  * watch(): a reading is stopped just before the limit is reached
Where the limit cannot be read (a developer's computer) only the first has an effect.

No other module of the server is imported here: the reading processes load it by itself.
"""
from __future__ import annotations

import asyncio
import ctypes
import gc
import logging
import os
import signal
import threading
import time
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

KEEP_FREE_MB = 60                    # a reading is stopped when less than this is left
READING_MB = 250                     # what a reading process needs before it starts
SHORT = "The server is short of memory just now, so this reading was stopped. Try again in a few minutes, or read fewer files at a time."
_GROUPS = (                          # cgroup v2, then v1: (limit, used, details, its names for all / in use / shared file cache)
    ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.stat",
     ("file", "file_mapped", "shmem")),
    ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes",
     "/sys/fs/cgroup/memory/memory.stat", ("total_cache", "total_mapped_file", "total_shmem")),
)
_LIBC = None


class ShortOfMemory(RuntimeError):
    def __init__(self) -> None:
        super().__init__(SHORT)


def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def limit_and_free() -> Optional[tuple]:
    """(limit, free) in MB. File cache the system can drop at once counts as free."""
    for limit_path, used_path, stat_path, names in _GROUPS:
        limit, used = _text(limit_path).strip(), _text(used_path).strip()
        if limit.isdigit() and used.isdigit() and int(limit) < 1 << 50:           # a huge number means no limit
            seen = dict(line.split()[:2] for line in _text(stat_path).splitlines() if len(line.split()) == 2)
            files, in_use, shared = (int(seen.get(name, 0)) for name in names)
            return int(limit) >> 20, max(0, int(limit) - int(used) + max(0, files - in_use - shared)) >> 20
    return None


def free_mb() -> Optional[int]:
    seen = limit_and_free()
    return seen[1] if seen else None


def give_back() -> None:
    """Hands memory this program no longer uses back to the system. Without it a server that has read some PDFs keeps
    hundreds of MB for itself (1,700 MB fell to 380 MB when measured), and the next reading finds no room."""
    global _LIBC
    gc.collect()
    try:
        _LIBC = _LIBC or ctypes.CDLL("libc.so.6")
        _LIBC.malloc_trim(0)
    except (OSError, AttributeError):            # not Linux
        pass


def _own_mb() -> int:
    pages = _text("/proc/self/statm").split()
    return int(pages[1]) * os.sysconf("SC_PAGE_SIZE") >> 20 if len(pages) > 1 else 0


async def keep_small(every: float = 60.0, grown: int = 40) -> None:
    """For the life of the website: whenever it has grown by `grown` MB, what it no longer uses is given back."""
    lowest = _own_mb()
    while True:
        await asyncio.sleep(every)
        before = _own_mb()
        if before >= lowest + grown:
            await asyncio.to_thread(give_back)
            lowest = _own_mb()
            if before - lowest >= grown:
                logger.info("server memory: %s MB given back, the website uses %s MB, %s MB free", before - lowest, lowest, free_mb())
        lowest = min(lowest, _own_mb())


def room_for(mb: int, wait: float = 0.0) -> bool:
    until = time.monotonic() + wait
    while True:
        free = free_mb()
        if free is None or free >= mb:
            return True
        if time.monotonic() >= until:
            return False
        time.sleep(2)


def _family(pid: int) -> List[int]:
    """The process and everything it started."""
    children: Dict[int, List[int]] = {}
    for name in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if name.isdigit():
            after_name = _text(f"/proc/{name}/stat").rpartition(")")[2].split()
            if len(after_name) > 1:
                children.setdefault(int(after_name[1]), []).append(int(name))
    out = [pid]
    for one in out:
        out.extend(children.get(one, []))
    return out


def stop(pid: int) -> None:
    for one in _family(pid):
        try:
            os.kill(one, signal.SIGKILL)
        except (OSError, AttributeError):
            pass


class watch:
    """with watch(child.pid) as guard: wait for the child; guard.short says whether it had to be stopped."""

    def __init__(self, pid: int, keep_free: int = KEEP_FREE_MB) -> None:
        self.pid, self.keep_free, self.short = pid, keep_free, False
        self._done = threading.Event()

    def _look(self) -> None:
        while not self._done.wait(0.25):
            free = free_mb()
            if free is None:
                return
            if free < self.keep_free:
                self.short = True
                logger.warning("server memory: %s MB free, a reading was stopped to keep the website running", free)
                stop(self.pid)
                return

    def __enter__(self) -> "watch":
        threading.Thread(target=self._look, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()
