"""Reads the scanned papers in a process of its own, so the web server stays free to answer everyone else.

Started by roc_reader as a script: `python roc_reader_worker.py <folder>`. It loads only the two reading modules,
not the server (no database, small memory, all of it freed when it ends). Progress goes to stdout.
"""
import sys

if __name__ == "__main__":
    del sys.path[0]                  # this folder holds names (platform, ...) that would hide the standard library

import io
import os
import pickle
import types


def _joined(raws: list) -> tuple:
    """Several PDFs added to one card, read as one, and how many pages each brought."""
    from pypdf import PdfReader, PdfWriter
    writer, counts = PdfWriter(), []
    for raw in raws:
        reader = PdfReader(io.BytesIO(raw))
        counts.append(len(reader.pages))
        writer.append(reader)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), counts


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

    def other_documents():                 # the "Other documents" card: filed forms, KYC cards or any other paper
        from backend import roc_other_papers
        return roc_other_papers.sort(job.get("other") or [], say)

    if job.get("llp"):
        from backend import roc_llp_read
        with open(os.path.join(folder, "out.pkl"), "wb") as fh:
            pickle.dump(roc_llp_read.read(job["llp"], say), fh)
        return
    if "cards_for" in job:                 # KYC cards or other documents added after the papers were already read
        result = {"shareholders": [{"name": name} for name in job["cards_for"]], "matched": {}}
        forms, more_cards, papers = other_documents() if job.get("other") else ([], [], [])
        card_files = list(job.get("kyc") or []) + more_cards
        if card_files:
            say("Reading the KYC cards")
            cards = kyc.read_cards(card_files, review_of.card_names(job["cards_for"], []))
            review_of.add_cards(result, cards, job.get("learned"))
            result["matched"] = {name: card for name in job["cards_for"] if (card := review_of.card_of(name, cards["people"]))}
        if job.get("other"):
            result["filed"], result["papers"], result["cards_added"] = forms, papers, len(more_cards)
        with open(os.path.join(folder, "out.pkl"), "wb") as fh:
            pickle.dump(result, fh)
        return
    files = {}
    grouped = {}
    for kind, raw in job["pdfs"]:
        grouped.setdefault(kind, []).append(raw)
    parts = {}                                  # pages in each file of a card that holds more than one
    accounts = "financials" if "financials" in grouped else "audit"            # where the statements should be
    for kind, raws in grouped.items():
        raw = raws[0]
        if len(raws) > 1:
            raw, parts[kind] = _joined(raws)
        label = review_of.FILE_LABELS[kind].lower()
        say(f"Reading the {label}")
        pages = parse.read_pdf(raw, lambda n, total: say(f"Reading the {label}: page {n} of {total}"),
                               lambda n: say(f"Reading the {label}: checking page {n} again"), statements=kind == accounts)
        files[kind] = {"raw": raw, "pages": pages}
    forms, more_cards, papers = other_documents() if job.get("other") else ([], [], [])
    card_files = list(job.get("kyc") or []) + more_cards
    say("Checking the figures")
    result = review_of.build_review(files, job["master"], job["holders"], job.get("learned"))
    if card_files:
        say("Reading the KYC cards")
        names = review_of.card_names([d.get("name", "") for d in result["directors"]], [h["name"] for h in result["shareholders"]])
        review_of.add_cards(result, kyc.read_cards(card_files, names), job.get("learned"))
    if job.get("other"):
        result["filed"], result["papers"] = forms, papers
    result["files"] = {kind: {"pages": len(f["pages"]), "scanned": sum(p.scanned for p in f["pages"]),
                              "turned": sum(bool(p.turned) for p in f["pages"]),
                              **({"parts": parts[kind]} if kind in parts else {})} for kind, f in files.items()}
    with open(os.path.join(folder, "out.pkl"), "wb") as fh:
        pickle.dump(result, fh)


if __name__ == "__main__":
    if hasattr(os, "nice"):
        os.nice(10)                  # the website comes first
    main(sys.argv[1])
