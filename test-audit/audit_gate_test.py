"""Tests for test-audit's tree scan and its `--gate` CLI."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from audit import (
    EXIT_UNABLE,
    LOST_DUPLICATE,
    gate,
    scan_path,
)
from audit_test_support import _main_stderr, _quiet_main


def test_scan_path_keeps_a_leading_dot_slash_in_the_printed_path(tmp_path, monkeypatch):
    """a `./`-rooted scan prints `./test_x.py`, not `test_x.py`: findings echo
    the root exactly as the caller spelled it (`Path` would drop the `./`)."""
    (tmp_path / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    (tmp_path / "prose.test.sh").write_text(
        "grep -q 'a sentence' SKILL.md\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    paths = {p for p, _, _ in scan_path(".")}
    assert paths == {"./test_x.py", "./prose.test.sh"}, paths


def test_scan_path_prunes_dot_dirs():
    """scan_path walks via auditlib.walk_source, so .tox is pruned like every
    other audit."""
    tmp = tempfile.mkdtemp()
    try:
        Path(tmp, ".tox").mkdir(parents=True)
        with Path(tmp, ".tox", "test_x.py").open("w", encoding="utf-8") as f:
            f.write("def test_x():\n    pass\n")
        assert scan_path(tmp) == [], scan_path(tmp)
    finally:
        shutil.rmtree(tmp)


def test_gate_counts_fixture_duplicates_and_keeps_the_rest_report_only():
    # gate mode: the duplicate-name case joins assertion-free; the rest of the
    # exact-match smells stay report-only. Its own fixtures exemption and count.
    tmp = tempfile.mkdtemp()
    try:
        Path(tmp, "fixtures").mkdir(parents=True)
        dup = "def test_x():\n    assert 1\ndef test_x():\n    assert 2\n"
        with Path(tmp, "fixtures", "test_specimen.py").open("w", encoding="utf-8") as f:
            f.write(dup)
        with Path(tmp, "test_report_only.py").open("w", encoding="utf-8") as f:
            f.write(
                "import pytest\n"
                "@pytest.mark.xfail\n"
                "def test_a():\n    with pytest.raises(Exception):\n        run()\n        assert 1\n"
                "class TestC:\n    def __init__(self):\n        pass\n    def test_c(self):\n        assert 1\n"
            )
        findings, suppressed = gate(tmp)
        assert findings == [], findings
        assert suppressed == {"duplicate-name": 1}, suppressed
        code, err = _main_stderr(["audit.py", "--gate", tmp])
        assert code == 0, (code, err)
        assert "1 duplicate-name finding(s) suppressed under fixtures/" in err, err
        with Path(tmp, "test_dup.py").open("w", encoding="utf-8") as f:
            f.write(dup)
        findings, _ = gate(tmp)
        assert [(Path(p).name, line, smell) for p, line, smell in findings] == [
            ("test_dup.py", 1, LOST_DUPLICATE)
        ], findings
        assert _quiet_main(["audit.py", "--gate", tmp]) == 1
    finally:
        shutil.rmtree(tmp)


def test_gate_fails_assertion_free_never_a_fixture_and_refuses_a_missing_root():
    # gate mode: assertion-free only (the duplicate-name case is below), and never a fixture.
    tmp = tempfile.mkdtemp()
    try:
        Path(tmp, "fixtures").mkdir(parents=True)
        with Path(tmp, "fixtures", "test_specimen.py").open("w", encoding="utf-8") as f:
            f.write("def test_x():\n    compute()\n")
        with Path(tmp, "test_taut.py").open("w", encoding="utf-8") as f:
            f.write("def test_x():\n    x = compute()\n    assert x == x\n")
        # a deliberate specimen and a report-only smell: neither fails a build
        assert gate(tmp)[0] == [], gate(tmp)
        assert [smell for _, _, smell in scan_path(tmp)] != [], (
            "the report pass still sees both"
        )

        # ...but the exemption is counted and reported. `fixtures` matches any
        # directory of that name at any depth, so without this line a repo
        # could park hollow tests under one and never see it.
        assert gate(tmp)[1] == {"assertion-free": 1}, gate(tmp)
        code, err = _main_stderr(["audit.py", "--gate", tmp])
        assert code == 0, (code, err)
        assert "1 assertion-free finding(s) suppressed under fixtures/" in err, err

        with Path(tmp, "test_hollow.py").open("w", encoding="utf-8") as f:
            f.write("def test_x():\n    compute()\n")
        gated, suppressed = gate(tmp)
        assert len(gated) == 1, gated
        assert gated[0][0].endswith("test_hollow.py"), gated
        assert suppressed == {"assertion-free": 1}, suppressed
        assert _quiet_main(["audit.py", "--gate", tmp]) == 1
        Path(tmp, "test_hollow.py").unlink()
        assert _quiet_main(["audit.py", "--gate", tmp]) == 0

        # A root that does not exist was not checked, so the gate must not
        # report success: EXIT_UNABLE, distinct from both 0 (clean) and 1
        # (hollow tests found), so a typo in a repo's wiring reads differently
        # from a real finding. Each guard is witnessed by its own message:
        # `os.access` also rejects a missing path, so a status-only assertion
        # would leave the existence branch passing with its constraint
        # stripped.
        missing = str(Path(tmp, "no-such-dir"))
        code, err = _main_stderr(["audit.py", "--gate", missing])
        assert code == EXIT_UNABLE, (code, err)
        assert "no such path" in err, err
        assert _quiet_main(["audit.py", missing]) == EXIT_UNABLE
        # An empty root is no path either: `Path("")` is the cwd, which exists.
        code, err = _main_stderr(["audit.py", "--gate", ""])
        assert code == EXIT_UNABLE and "no such path" in err, (code, err)
    finally:
        shutil.rmtree(tmp)


def test_gate_refuses_an_unreadable_root_and_skips_an_unreadable_file():
    # A root that exists but cannot be read was not checked either -- the same
    # lie, reached by EACCES instead of ENOENT. Its own root, never one
    # earlier assertions gate on: a hollow fixture parked under such a root is
    # what makes those assertions pass.
    #
    # Skipped for uid 0, which is granted access whatever the mode, so the tree
    # would scan and the gate would find the fixture.
    if os.geteuid() != 0:
        denied = tempfile.mkdtemp()
        try:
            with Path(denied, "test_hollow.py").open("w", encoding="utf-8") as f:
                f.write("def test_x():\n    compute()\n")
            # Readable but not listable, then not readable at all: both leave
            # the walk with nothing, so both must refuse rather than report clean.
            for mode in (0o444, 0o000):
                Path(denied).chmod(mode)
                code, err = _main_stderr(["audit.py", "--gate", denied])
                Path(denied).chmod(0o755)
                assert code == EXIT_UNABLE, (oct(mode), code, err)
                assert "cannot read" in err, err
        finally:
            Path(denied).chmod(0o755)
            shutil.rmtree(denied)

        # An unreadable *file* under a readable root is skipped, not raised.
        # audit.mjs's scanFile has always caught this; without the mirror the
        # exception reached `main` and the process exited 1, which under the
        # gate's contract means "hollow tests found". Skipping it still leaves
        # the file unexamined -- that wider hole is the documented follow-up.
        locked = tempfile.mkdtemp()
        try:
            path = Path(locked, "test_locked.py")
            with path.open("w", encoding="utf-8") as f:
                f.write("def test_x():\n    compute()\n")
            Path(path).chmod(0o000)
            assert _quiet_main(["audit.py", "--gate", locked]) == 0
        finally:
            Path(path).chmod(0o644)
            shutil.rmtree(locked)
