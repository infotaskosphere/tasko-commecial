"""The server stays small enough for the eFiling browser to fit on a 512 MB instance."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_heavy_libraries_are_not_loaded_at_startup():
    code = (
        "import sys; import backend.server; "
        "print('LOADED:' + ','.join(m for m in ('pandas','google.generativeai','google.genai','groq','grpc') if m in sys.modules))"
    )
    env = {**os.environ, "ENV_MODE": "development", "PYTHONPATH": str(ROOT)}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    assert out.returncode == 0, out.stderr[-2000:]
    line = next(l for l in out.stdout.splitlines() if l.startswith("LOADED:"))
    assert line == "LOADED:", f"loaded at startup: {line[7:]}"


def test_lazy_pandas_behaves_like_pandas():
    from backend.lazy_modules import np, pd
    df = pd.DataFrame({"a": [1, 2]})
    assert int(df["a"].sum()) == 3 and np.isnan(np.nan)
    assert "loaded" in repr(pd)


def test_memory_guard_refuses_the_browser_when_memory_is_short(monkeypatch):
    from backend.services import ipindia_portals as ip
    values = {"/sys/fs/cgroup/memory.max": 512 * 1024 * 1024, "/sys/fs/cgroup/memory.current": 420 * 1024 * 1024}
    monkeypatch.setattr(ip, "_read_int", lambda p: values.get(p))
    assert ip.memory_free_mb() == 92
    with pytest.raises(RuntimeError, match="short of memory"):
        ip.ensure_memory_for_browser()
    values["/sys/fs/cgroup/memory.current"] = 300 * 1024 * 1024
    ip.ensure_memory_for_browser()  # 212 MB free: fine
    monkeypatch.setattr(ip, "_read_int", lambda p: None)
    assert ip.memory_free_mb() is None
    ip.ensure_memory_for_browser()  # unknown limit: don't block


def test_efiling_browser_is_lean_single_and_kept_in_the_app_folder():
    from backend import trademark_portals_router as r
    from backend.services import ipindia_portals as ip
    assert r._agent_thread._max_workers == 1
    assert "--single-process" in ip.LEAN_CHROMIUM_ARGS and ip.BROWSER_MIN_FREE_MB >= 180
    src = Path(ip.__file__).read_text()
    assert 'setdefault("PLAYWRIGHT_BROWSERS_PATH"' in src and ".playwright-browsers" in src
    assert 'PLAYWRIGHT_BROWSERS_PATH="$(cd' in (ROOT / "build.sh").read_text()
    assert ip.AGENT_SESSION_TTL <= 180 and ip.DETAIL_FETCH_SECONDS <= 60
