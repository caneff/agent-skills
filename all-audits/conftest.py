import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "harness"))
import stored_sweeps


@pytest.fixture(autouse=True)
def _sandboxed_home(request, tmp_path_factory, monkeypatch):
    """`HOME` and both XDG roots point at a tmp dir for every test and its child
    processes, so a `main(argv)` routed wrongly into a real sweep prunes and
    writes there, never in the machine's stored sweeps."""
    if request.path.parent != Path(__file__).parent:
        return None  # harness/ drives a real browser, which needs the real HOME
    # The default backend follows the caller: every test runs as if a Claude
    # Code session started it, so none depends on the shell that did.
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.delenv("ANTIGRAVITY_AGENT", raising=False)
    home = str(tmp_path_factory.mktemp("home"))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("XDG_DATA_HOME", str(Path(home, "data")))
    monkeypatch.setenv("XDG_CACHE_HOME", str(Path(home, "cache")))
    assert stored_sweeps.stored_sweeps_base().startswith(home), "sandbox failed"
    return home
