"""Reads one paper for Trademark Document in a process of its own, so the web server stays free for everyone else.

Started as a script: `python trademark_papers_worker.py <folder>`. It loads only the reading modules, not the server.
"""
import sys

if __name__ == "__main__":
    del sys.path[0]                  # this folder holds names (platform, ...) that would hide the standard library

import os
import pickle
import types


def main(folder: str) -> None:
    package = types.ModuleType("backend")
    package.__path__ = [os.path.dirname(os.path.abspath(__file__))]
    sys.modules["backend"] = package
    from backend import trademark_papers

    with open(os.path.join(folder, "in.pkl"), "rb") as fh:
        name, raw = pickle.load(fh)
    result = trademark_papers.read_file(name, raw)
    with open(os.path.join(folder, "out.pkl"), "wb") as fh:
        pickle.dump(result, fh)


if __name__ == "__main__":
    try:                             # short of memory: this goes, not the website (server_memory.py)
        with open("/proc/self/oom_score_adj", "w", encoding="utf-8") as own:
            own.write("900")
    except OSError:
        pass
    if hasattr(os, "nice"):
        os.nice(10)                  # the website comes first
    main(sys.argv[1])
