"""The backstop imports from common/, implement/ and implement-spec/, and a
change to the file it imports from one of them must select `backstop/`'s suites
under `tests/all.sh --changed`: `tests/suite-edges.py` has to see each edge in
`backstop/`'s modules. It lives under `tests/` so it runs on every narrowed
run, whichever side of the edge changed.
"""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

ROOT = str(Path(__file__).resolve().parent.parent)


def suites():
    out = subprocess.run(
        ["bash", "tests/all.sh", "--list"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return set(out.split())


@pytest.fixture(scope="module")
def scanned():
    """One scan of the repo for the whole module: each case used to start a
    process that scanned it again (42 s of a 42 s file)."""
    spec = importlib.util.spec_from_file_location(
        "suite_edges", Path(ROOT, "tests", "suite-edges.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cwd = Path.cwd()
    try:
        os.chdir(ROOT)
        edges, unnamed = mod.scan(mod.tracked())
        return mod, edges, unnamed, suites()
    finally:
        os.chdir(cwd)


@pytest.mark.parametrize(
    "touched",
    [
        "common/shellcmd.py",
        "implement/seam_listing.py",
        "implement-spec/closing_ticket.py",
    ],
)
def test_a_change_to_a_file_the_backstop_imports_selects_the_backstop(
    touched, scanned
):
    mod, edges, unnamed, all_suites = scanned
    verdict, words, _ = mod.select([touched], all_suites, edges, unnamed)
    assert verdict == "dirs", (verdict, words)
    assert "backstop/" in " ".join(words), words


@pytest.mark.parametrize(
    "imported",
    [
        "common/shellcmd.py",
        "implement/seam_listing.py",
        "implement-spec/closing_ticket.py",
    ],
)
def test_the_edge_finder_sees_the_backstops_own_import(imported, scanned):
    """The selection above can pass through a chain of other files, so it does
    not show that a backstop module's own import is seen."""
    _, edges, _, _ = scanned
    direct = [
        src
        for src, targets in edges.items()
        if src.startswith("backstop/")
        and not src.endswith("_test.py")
        and imported in targets
    ]
    assert direct, f"no backstop module has an edge of its own to {imported}"
