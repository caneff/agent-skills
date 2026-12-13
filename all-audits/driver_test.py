"""Tests for the sweep driver: driver."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import driver
import suggest

MODE_ENTRIES = (
    "sweep",
    "rebuild_index",
    "multi_mode",
    "multi_index_mode",
    "load_mode",
    "suggest_mode",
    "mutation_mode",
)


def _stub_every_entry(monkeypatch, handler):
    """Replace every mode entry and every `claude` spawn with
    `handler(name, args, kwargs)`, so a routing mismatch reaches the handler
    instead of doing real work (#1815)."""
    for entry in MODE_ENTRIES:
        monkeypatch.setattr(driver, entry, lambda *a, _e=entry, **k: handler(_e, a, k))
    real_run = subprocess.run

    def guarded(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "claude":
            return handler("claude", (cmd,), k)
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", guarded)


def _main_exit(argv, capsys):
    """`driver.main` on `argv`, which must exit through argparse: (code, stdout, stderr)."""
    with pytest.raises(SystemExit) as e:
        driver.main(["driver.py", *argv])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


MODE_FLAGS = {
    "sweep": ("--out", "--only", "--short", "--force"),
    "index": ("--out",),
    "multi": ("--out", "--only", "--short", "--force"),
    "multi-index": (),
    "load": (),
    "suggest": ("--roots",),
    "mutation": ("--out", "--modules", "--all"),
}


EVERY_FLAG = sorted({f for flags in MODE_FLAGS.values() for f in flags})


def test_top_level_help_prints_the_docstring_and_names_every_mode(capsys, monkeypatch):
    """The module docstring is the help text, so the reference has one
    home, and the modes are subcommands it lists."""
    _stub_every_entry(
        monkeypatch, lambda name, a, k: pytest.fail(f"{name} ran on --help")
    )
    code, out, _ = _main_exit(["--help"], capsys)
    assert code == 0 and out.startswith("usage:"), out
    assert driver.__doc__.splitlines()[0] in out and "SWEEP_JOBS" in out
    for mode in MODE_FLAGS:
        assert mode in out, mode


@pytest.mark.parametrize("mode", sorted(MODE_FLAGS))
def test_each_mode_help_lists_its_own_flags_and_no_other(mode, capsys, monkeypatch):
    """#1747: a mode's `--help` names exactly the flags it takes."""
    _stub_every_entry(
        monkeypatch, lambda name, a, k: pytest.fail(f"{name} ran on {mode} --help")
    )
    code, out, _ = _main_exit([mode, "--help"], capsys)
    assert code == 0, out
    for flag in EVERY_FLAG:
        assert (re.search(rf"(?<![\w-]){flag}(?![\w-])", out) is not None) == (
            flag in MODE_FLAGS[mode]
        ), (mode, flag, out)


@pytest.mark.parametrize(
    "argv, refusal",
    [
        ([], "required"),
        (["--nope"], "required: MODE"),
        (["nope"], "invalid choice"),
        (["load", "42", "--force"], "unrecognized arguments: --force"),
        (["load", "42", "--only", "dead-code"], "unrecognized arguments: --only"),
        (["suggest", "--short"], "unrecognized arguments: --short"),
        (
            ["multi-index", "20990101-000000", "--force"],
            "unrecognized arguments: --force",
        ),
        (
            ["multi-index", "20990101-000000", "--roots", "/x"],
            "unrecognized arguments: --roots",
        ),
        (
            ["index", "--out", "/x", "--only", "dead-code"],
            "unrecognized arguments: --only",
        ),
        (["index"], "--out"),
        (["sweep", "--roots", "/x"], "unrecognized arguments: --roots"),
        (["sweep", "--modules", "a.py"], "unrecognized arguments: --modules"),
        (["multi", "a", "--all"], "unrecognized arguments: --all"),
        (["multi"], "REPO"),
        (["mutation", "--all", "--modules", "a.py"], "not allowed with"),
        (["mutation", "--only", "dead-code"], "unrecognized arguments: --only"),
        (["mutation", "--modules", ""], "names no module"),
        (["mutation", "--modules", " , "], "names no module"),
        (["load", "x"], "invalid int value"),
    ],
)
def test_each_mode_refuses_a_flag_it_does_not_take_through_argparse(
    argv, refusal, capsys, monkeypatch
):
    """#1747: argparse, not a hand-written exclusion chain, refuses the flag,
    exit 2, before any mode starts. Every mode entry is replaced with one that
    fails the test, so a refusal that came late cannot pass."""
    _stub_every_entry(
        monkeypatch, lambda name, a, k: pytest.fail(f"{name} ran on {argv}")
    )
    code, _, err = _main_exit(argv, capsys)
    assert code == 2 and refusal in err, err


@pytest.mark.parametrize(
    "argv, entry, call",
    [
        (
            ["sweep", "/r", "--only", "a,b", "--short", "--force", "--out", "/o"],
            "sweep",
            (("/r", "/o", ["a", "b"], True, True, False), {}),
        ),
        (["sweep"], "sweep", ((str(Path.cwd()), None, None, False, False, False), {})),
        (["index", "/r", "--out", "/o"], "rebuild_index", (("/r", "/o"), {})),
        (
            ["multi", "/a", "/b", "--only", "x", "--force"],
            "multi_mode",
            ((["/a", "/b"], None, ["x"], False, True, False), {}),
        ),
        (
            ["multi-index", "20990101-000000"],
            "multi_index_mode",
            (("20990101-000000",), {}),
        ),
        (["load", "42", "skills"], "load_mode", ((42, "skills"), {})),
        (["load", "42"], "load_mode", ((42, None), {})),
        (["suggest", "--roots", "/a,/b"], "suggest_mode", ((["/a", "/b"],), {})),
        (
            ["suggest"],
            "suggest_mode",
            (
                (
                    [
                        suggest.DEFAULT_ROOTS.split(",")[0],
                        suggest.DEFAULT_ROOTS.split(",")[1],
                    ],
                ),
                {},
            ),
        ),
        (
            ["sweep", "/r", "--short"],
            "sweep",
            (("/r", None, None, True, False, False), {}),
        ),
        (
            ["mutation", "/r", "--modules", "a.py,b.py", "--out", "/o"],
            "mutation_mode",
            (("/r", ["a.py", "b.py"], "/o"), {"whole_repo": False}),
        ),
        (
            ["mutation", "/r"],
            "mutation_mode",
            (("/r", None, None), {"whole_repo": False}),
        ),
        (
            ["mutation", "/r", "--all"],
            "mutation_mode",
            (("/r", None, None), {"whole_repo": True}),
        ),
    ],
)
def test_each_mode_calls_its_entry_with_its_own_arguments(
    argv, entry, call, monkeypatch
):
    """#1747: `main(argv)` routes each subcommand to its mode with the values
    its flags were given, and nothing else."""
    calls = []

    def handler(name, a, k):
        if name != entry:
            pytest.fail(f"{name} ran on {argv}, expected {entry}")
        calls.append((a, k))

    _stub_every_entry(monkeypatch, handler)
    driver.main(["driver.py", *argv])
    assert calls == [call]
