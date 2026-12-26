"""Reads the scanned papers in a process of its own, so the web server stays free to answer everyone else.

Started by roc_reader as a script: `python roc_reader_worker.py <folder>`. It loads only the two reading modules,
not the server (no database, small memory, all of it freed when it ends). Progress goes to stdout.
"""
import sys

if __name__ == "__main__":
    del sys.path[0]                  # this folder holds names (platform, ...) that would hide the standard library

import os
import pickle
import types


def main(folder: str) -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    package = types.ModuleType("backend")
    package.__path__ = [here]                # the reading modules, without starting the server package
    sys.modules["backend"] = package
    from backend import roc_reader_parse as parse
    from backend import roc_reader_review as review_of
    from backend import roc_reader_kyc as kyc

    with open(os.path.join(folder, "in.pkl"), "rb") as fh:
        job = pickle.load(fh)
    say = lambda text: print("PROGRESS " + text, flush=True)
    if job.get("llp"):
        from backend import roc_llp_read
        with open(os.path.join(folder, "out.pkl"), "wb") as fh:
            pickle.dump(roc_llp_read.read(job["llp"], say), fh)
        return
    files = {}
    for kind, raw in job["pdfs"]:
        label = review_of.FILE_LABELS[kind].lower()
        say(f"Reading the {label}")
        pages = parse.read_pdf(raw, lambda n, total: say(f"Reading the {label}: page {n} of {total}"))
        files[kind] = {"raw": raw, "pages": pages}
    say("Checking the figures")
    result = review_of.build_review(files, job["master"], job["holders"])
    if job.get("kyc"):
        say("Reading the directors' KYC")
        names = [d.get("name", "") for d in result["directors"] if d.get("name")]
        result["kyc"] = kyc.read_cards(job["kyc"], names)
    result["files"] = {kind: {"pages": len(f["pages"]), "scanned": sum(p.scanned for p in f["pages"]),
                              "turned": sum(bool(p.turned) for p in f["pages"])} for kind, f in files.items()}
    with open(os.path.join(folder, "out.pkl"), "wb") as fh:
        pickle.dump(result, fh)


if __name__ == "__main__":
    if hasattr(os, "nice"):
        os.nice(10)                  # the website comes first
    main(sys.argv[1])
