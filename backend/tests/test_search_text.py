"""Typed words are searched for as typed: ( . * and friends must not turn into search commands."""
import ast
import asyncio
import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def test_client_search_cleans_what_was_typed():
    src = (BACKEND / "server_modules/routes/client_management.py").read_text()
    assert '"$regex": re.escape(q.strip())' in src


def test_document_search_takes_plain_words(monkeypatch):
    from backend.search import document_search as ds
    asked = {}

    class Cursor:
        def sort(self, *a):
            return self

        async def to_list(self, n):
            return []

    class Db:
        class ai_document_memory:
            @staticmethod
            def find(query):
                asked.update(query)
                return Cursor()

    monkeypatch.setattr(ds, "db", Db)
    asyncio.run(ds.DocumentSearch.query_processed_documents("c1", raw_text_regex="Invoice (A+B)*"))
    pattern = asked["raw_ocr_text"]["$regex"]
    assert re.search(pattern, "see invoice (a+b)* attached", re.I)


def test_no_new_search_pattern_is_built_from_request_values():
    """The places that put a request value into $regex all clean it first."""
    risky = []
    names = {"search", "q", "query", "name", "month", "target_month", "client_name", "invoice_no"}
    for path in BACKEND.rglob("*.py"):
        if "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "$regex":
                    text = ast.unparse(value)
                    used = {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}
                    if used & names and "escape(" not in text:
                        risky.append(f"{path.name}:{node.lineno} {text}")
    assert not risky, risky
