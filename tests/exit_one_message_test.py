"""A test that asserts a subprocess failed also asserts what it said.

# all.sh: repo-wide (reads every tracked *_test.py, conftest.py and test-only helper)

An uncaught traceback exits 1 too, so `returncode == 1`, `returncode != 0` and a
bare `returncode` all stay green on a crash (#2542, #2603; in #2444 a refusal
test passed on an `IndexError`).
"""

import os
import subprocess
from pathlib import Path

import pytest
from exit_one_message import bare_failed_runs
from tracked_scan import GIT_ENV, is_suite_code, tracked

ROOT = Path(__file__).resolve().parent.parent


def offenders(root):
    """`path:line` for each bare failed-run assert in a tracked suite, `conftest.py` or
    `# test-only:` helper under `root`. A listing git cannot give, or one with no `*_test.py`,
    raises: nothing read is not nothing found."""
    paths = [os.fsdecode(raw) for raw in tracked(root, "*_test.py")]
    paths += [
        path
        for path in map(os.fsdecode, tracked(root, "*.py"))
        if not path.endswith("_test.py") and is_suite_code(root, path)
    ]
    return [
        f"{path}:{line}"
        for path in paths
        for line in bare_failed_runs(Path(root, path).read_text(encoding="utf-8"))
    ]


def test_every_failed_run_assert_in_the_tree_also_asserts_the_message():
    bad = offenders(ROOT)
    assert bad == [], (
        "these assert a run failed and nothing a traceback would fail (an `in` match on "
        "stderr does not count: the traceback quotes the source line). Add an exact or "
        "`startswith` match, a stdout assert, or, on a Python run, "
        '`"Traceback" not in <run>.stderr`:\n' + "\n".join(bad)
    )


def body(*lines):
    return "def test_x():\n" + "".join(f"    {line}\n" for line in lines)


@pytest.mark.parametrize(
    "lines",
    [
        ["assert r.returncode == 1"],
        ["assert 1 == r.returncode"],
        ["assert r.returncode == 1, r.stderr"],
        ["assert run().returncode == 1"],
        ["assert r.returncode != 0"],
        ["assert 0 != r.returncode"],
        ["assert r.returncode"],
        ["assert r.returncode, r.stderr"],
        ["assert r.returncode and r.stdout == ''"],
        # a traceback prints the failing source line, so a match on stderr can hit it
        ["assert r.returncode == 1", "assert 'no repo' in r.stderr"],
        ["assert r.returncode == 1 and 'no repo' in r.stderr"],
        ["assert r.returncode == 1", "assert 'no repo' in r.stderr.lower()"],
        ["assert r.returncode == 1", "assert 'no repo' in r.stdout + r.stderr"],
        ["assert r.returncode == 1", "err = r.stderr", "assert 'no repo' in err"],
        [
            "assert r.returncode == 1",
            "assert any('no' in l for l in r.stderr.splitlines())",
        ],
        ["assert r.returncode == 1", "assert r.stderr"],
        ["assert r.returncode == 1", "assert not r.stdout"],
        ["assert r.returncode == 1", "assert r.stdout == ''"],
        ["assert r.returncode == 1", "assert 'ok' not in r.stdout"],
        ["assert r.returncode == 1", "assert r.stderr != ''"],
        ["assert r.returncode == 1", "assert other.stderr == 'no'"],
        ["assert r.returncode == 1 and r.stderr"],
        ["assert r.returncode == 1", "assert len(r.stdout) == 0"],
        ["assert r.returncode == 1", "assert r.stdout.splitlines() == []"],
        ["assert r.returncode == 1", "assert 'Traceback' not in r.stdout"],
        ["assert r.returncode == 1", "assert bool(r.stderr)"],
        ["assert r.returncode == 1", "assert '' == r.stdout == r.stderr"],
        ["assert run(1).returncode == 1", "assert 'no' in run(1).stderr"],
        # the name is bound again before the message is read
        ["assert r.returncode == 1", "r, st = run()", "assert 'no' in r.stderr"],
        ["assert r.returncode == 1", "for r in runs:", "    assert 'no' in r.stderr"],
        ["assert r.returncode == 1", "with run() as r:", "    assert 'no' in r.stderr"],
        ["assert r.returncode == 1", "if (r := run()):", "    assert 'no' in r.stderr"],
        ["assert r.returncode == 1", "r = run()", "assert 'no' in r.stderr"],
        ["assert 'no' in r.stderr", "r = run()", "assert r.returncode == 1"],
    ],
)
def test_a_failed_run_with_no_message_assert_is_reported(lines):
    assert bare_failed_runs(body(*lines)) != []


@pytest.mark.parametrize(
    "lines",
    [
        ["assert r.returncode == 1 and 'no repo' in r.stdout"],
        ["assert r.returncode == 1", "assert 'no repo' in r.stdout"],
        ["assert 'no repo' in r.stdout", "assert r.returncode == 1"],
        [
            "assert r.returncode == 1",
            "assert 'no repo' in r.stderr",
            "assert 'Traceback' not in r.stderr",
        ],
        ["assert r.returncode == 1", "out = r.stdout", "assert 'no repo' in out"],
        ["assert r.returncode == 1", "assert any('no' in l for l in r.stdout.split())"],
        ["assert r.returncode == 1", "assert r.stderr == 'no repo'"],
        ["assert r.returncode == 1", "assert r.stderr.startswith('x: ')"],
        ["assert r.returncode == 1", "assert 'Traceback' not in r.stderr"],
        ["assert r.returncode == 1", "out = r.stdout.split()", "assert out == ['a']"],
        ["assert r.returncode == 1 and r.stderr == ''"],
        ["assert r.returncode == 0"],
        ["assert code == 1"],
        ["assert r.returncode != 0", "assert 'no repo' in r.stdout"],
        ["assert r.returncode", "assert 'no repo' in r.stdout"],
        ["assert not r.returncode"],
        ["assert r.returncode != 2"],
    ],
)
def test_a_failed_run_with_a_message_assert_passes(lines):
    assert bare_failed_runs(body(*lines)) == []


def test_the_report_names_the_line_of_the_failed_run_assert():
    assert bare_failed_runs(body("r = run()", "assert r.returncode == 1")) == [3]


def test_a_helper_that_is_not_a_test_is_read_too():
    assert bare_failed_runs("def refused(r):\n    assert r.returncode == 1\n") == [2]


def test_a_tree_with_no_test_file_is_refused(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=GIT_ENV, check=True)
    with pytest.raises(RuntimeError, match="lists nothing"):
        offenders(tmp_path)


def test_a_tracked_file_with_a_bare_failed_run_is_named_with_its_line(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=GIT_ENV, check=True)
    (tmp_path / "a_test.py").write_text(body("assert r.returncode == 1"))
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, env=GIT_ENV, check=True)
    assert offenders(tmp_path) == ["a_test.py:2"]


def test_a_test_only_helper_and_a_conftest_are_read_too(tmp_path):
    bare = body("assert r.returncode == 1")
    (tmp_path / "a_test.py").write_text("")
    (tmp_path / "conftest.py").write_text(bare)
    (tmp_path / "lib.py").write_text(bare)
    (tmp_path / "helper.py").write_text("# test-only: a suite's\n" + bare)
    for args in (["init", "-q"], ["add", "."]):
        subprocess.run(["git", *args], cwd=tmp_path, env=GIT_ENV, check=True)
    assert offenders(tmp_path) == ["conftest.py:2", "helper.py:3"]
