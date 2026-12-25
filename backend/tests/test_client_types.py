import re
from pathlib import Path

from backend.modules.taskosphere.clients.models_clients import CLIENT_TYPES


def test_every_constitution_on_the_client_form_is_accepted():
    """Editing a Section 8 or Public Limited client was refused: the edit route had its own, shorter list."""
    page = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "pages" / "Clients.jsx").read_text(encoding="utf-8")
    start = page.index("const CLIENT_TYPES = [")
    offered = set(re.findall(r"value: '(\w+)'", page[start:page.index("];", start)]))
    assert {"section_8", "public_ltd"} <= offered <= set(CLIENT_TYPES)
