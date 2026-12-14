"""The backstop imports from common/, implement/ and implement-spec/, and a
change to the file it imports from one of them must select `backstop/`'s suites
under `tests/all.sh --changed`: `tests/suite-edges.py` has to see each edge in
`backstop/`'s modules. It lives under `tests/` so it runs on every narrowed
run, whichever side of the edge changed.
"""

import subprocess
from pathlib import Path

import pytest

ROOT = str(Path(__file__).resolve().parent.parent)


def suite_dirs():
    out = subprocess.run(
        [
            "git",
            "ls-files",
            "*.test.sh",
            "*_test.py",
            "*Cargo.toml",
            "*/.claude-plugin/plugin.json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return " ".join(sorted({p.split("/")[0] for p in out if "/" in p}))


@pytest.mark.parametrize(
    "touched",
    [
        "common/shellcmd.py",
        "implement/selector_check.py",
        "implement-spec/closing_ticket.py",
    ],
)
def test_a_change_to_a_file_the_backstop_imports_selects_the_backstop(touched):
    out = subprocess.run(
        [
            "python3",
            str(Path(ROOT, "tests", "suite-edges.py")),
            "--select",
            "--suite-dirs",
            suite_dirs(),
        ],
        cwd=ROOT,
        input=touched,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    verdict, _, dirs = out.stdout.rstrip("\n").partition("\t")
    assert verdict == "dirs", out.stdout
    assert "backstop" in dirs.split(), out.stdout


@pytest.mark.parametrize(
    "imported",
    [
        "common/shellcmd.py",
        "implement/selector_check.py",
        "implement-spec/closing_ticket.py",
    ],
)
def test_the_edge_finder_sees_the_backstops_own_import(imported):
    """The selection above can pass through a chain of other files, so it does
    not show that a backstop module's own import is seen."""
    out = subprocess.run(
        ["python3", str(Path(ROOT, "tests", "suite-edges.py")), "--edges"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    edges = [line.split("\t")[0] for line in out.stdout.splitlines()]
    direct = [
        e
        for e in edges
        if e.startswith("backstop/")
        and "_test.py ->" not in e
        and e.endswith(f"-> {imported}")
    ]
    assert direct, f"no backstop module has an edge of its own to {imported}"
