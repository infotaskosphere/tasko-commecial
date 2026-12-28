"""The web app's own request headers must be allowed across onenexa.in -> api.onenexa.in."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _list(name):
    source = (ROOT / "backend/server_modules/routes/application_runtime.py").read_text()
    body = re.search(rf'"{name}": \[(.*?)\]', source, re.S).group(1)
    return {item.lower() for item in re.findall(r'"([^"]+)"', body)}


def test_custom_headers_the_web_app_sends_are_allowed():
    sent = set()
    for path in (ROOT / "frontend/src").rglob("*.js*"):
        sent.update(h.lower() for h in re.findall(r"""['"](X-[A-Za-z-]+)['"]\s*:""", path.read_text()))
    assert "x-backup-progress-id" in sent
    assert sent <= _list("allow_headers")
    assert "range" in _list("allow_headers")


def test_download_size_headers_can_be_read():
    assert {"content-range", "x-backup-size"} <= _list("expose_headers")
