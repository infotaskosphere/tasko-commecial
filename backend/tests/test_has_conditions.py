"""Every `:has(...)` condition in the app's styling must be listed in frontend/src/lib/hasConditions.js.

A condition that is not listed stays a native `:has` rule, which made pop-ups freeze for seconds.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def _key(text):
    text = re.sub(r"""["']""", "", text)
    text = re.sub(r"\s*([>~+,=])\s*", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _listed():
    source = (FRONTEND / "src/lib/hasConditions.js").read_text(encoding="utf-8")
    block = source.split("HAS_CONDITIONS = [", 1)[1].split("\n];", 1)[0]
    return {_key(m.group(2)) for m in re.finditer(r"""^\s*(['"])(.*)\1,$""", block, re.M)}


def _conditions(text, opening):
    """What is written inside each `opening...)`, with nested brackets kept whole."""
    for match in re.finditer(opening, text):
        depth, end = 1, match.end()
        while depth and end < len(text):
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        yield text[match.end():end - 1]


def test_every_condition_in_the_styling_is_listed():
    listed = _listed()
    assert len(listed) > 30
    missing = set()
    for path in (FRONTEND / "src").rglob("*"):
        if path.suffix not in {".css", ".js", ".jsx"} or path.name.startswith("hasConditions"):
            continue
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        if path.suffix == ".css":
            found = list(_conditions(text, r"(?<!\\):has\("))
        else:
            found = list(_conditions(text, r"\[&:has\(")) + re.findall(r"(?<![\w-])has-\[([^\]]+)\]", text)
        missing |= {f"{path.name}: {c}" for c in found if _key(c) not in listed}
    assert not missing, sorted(missing)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_rewritten_rules_keep_their_weight():
    script = """
      import('./postcss-has-marks.js').then(({ rewriteSelector, specificity }) => {
        console.log(rewriteSelector('#root main [style]:has(h1) > div'));
        console.log(rewriteSelector('body:has(#top-module-switcher-bar #nav-tab-core.font-semibold) .x'));
        console.log(JSON.stringify(specificity('> button[id^="nav-tab-"]')));
        console.log(rewriteSelector('.a:has(.never-listed)'));
      });
    """
    node = subprocess.run(["node", "-e", script], cwd=FRONTEND, capture_output=True, text=True, timeout=60)
    assert node.returncode == 0, node.stderr
    lines = node.stdout.splitlines()
    assert lines[0] == '#root main [style]:where([data-has~="k0"]):is(*,x-none) > div'
    assert lines[1].endswith(":is(*,#x-none#x-none.x-none) .x")
    assert lines[2] == "[0,1,1]"
    assert lines[3] == ".a:has(.never-listed)"
