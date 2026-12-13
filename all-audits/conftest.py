"""The HOME sandbox every `all-audits` test runs in."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import stored_sweeps


@pytest.fixture(autouse=True)
def _sandboxed_home(request, tmp_path_factory, monkeypatch):
    """#1815: no test reads or writes the machine's stored sweeps or run
    folders. `HOME` and both XDG roots point at a tmp dir for every test, so a
    `main(argv)` that routes wrongly into a real sweep prunes and writes there,
    and a child process inherits the same sandbox through `os.environ`."""
    if request.path.parent != Path(__file__).parent:
        return None  # harness/ drives a real browser, which needs the real HOME
    home = str(tmp_path_factory.mktemp("home"))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("XDG_DATA_HOME", str(Path(home, "data")))
    monkeypatch.setenv("XDG_CACHE_HOME", str(Path(home, "cache")))
    assert stored_sweeps.stored_sweeps_base().startswith(home), "sandbox failed"
    return home
