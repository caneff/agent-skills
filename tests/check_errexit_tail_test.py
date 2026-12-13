"""The errexit-tail gate (#2559), tested through its seam: `bash tests/all.sh`
in a scratch repo that holds the gate's files and the shell under test.

Every red asserts the checker's own `file:line` message (defect class 3)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_fixture import bare_project, commit, make_repo, path_without_uv
from gate_fixture import seam as gate_seam

GATE_FILES = (
    "tests/errexit-tail.test.sh",
    "tests/check-errexit-tail.py",
)
HEAD = "#!/usr/bin/env bash\nset -euo pipefail\n"


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path, GATE_FILES, {"clean.sh": HEAD + "echo ok\n"})


def seam(repo, *args, env=None):
    return gate_seam(repo, "CHECK_ERREXIT_TAIL_PROJECT", *args, env=env)


def run_with(repo, body, head=HEAD, name="s.sh"):
    (repo / name).write_text(head + body)
    commit(repo, "plant")
    return seam(repo)


# Each body is planted under HEAD, so its first line is line 3.
FLAGGED = {
    "last in a function": ('f() {\n  [ -n "$1" ] && echo y\n}\n', 4),
    "last in a for loop": ('for x in 1; do\n  [ "$x" = 2 ] && echo y\ndone\n', 4),
    "last in a while loop": ("while read -r x; do [[ $x ]] && n=1; done\n", 3),
    "arithmetic test": ("f() { (( $# > 1 )) && shift; }\n", 3),
    "test builtin": ('f() { test -n "$1" && echo y; }\n', 3),
    "negated": ('f() { ! [ -n "$1" ] && echo y; }\n', 3),
    "return": ('f() { [ -n "$1" ] && return 0; }\n', 3),
    "continue": ('for x in 1; do [ "$x" = 2 ] && continue; done\n', 3),
    "tail of an if": (
        'f() {\n  if true; then\n    [ -n "$1" ] && echo y\n  fi\n}\n',
        5,
    ),
    "tail of an else": (
        'f() {\n  if true; then :; else\n    [ -n "$1" ] && echo y\n  fi\n}\n',
        5,
    ),
    "tail of a case arm": (
        'f() {\n  case "$1" in\n    a) [ -n "$1" ] && echo y ;;\n  esac\n}\n',
        5,
    ),
    "tail of a brace group": ('f() { { [ -n "$1" ] && echo y; }; }\n', 3),
    "test further left in the chain": ('f() { [ -n "$1" ] && true && echo y; }\n', 3),
}

PASSED = {
    "a statement follows": 'f() {\n  [ -n "$1" ] && echo y\n  return 0\n}\n',
    "an or arm": 'f() { [ -n "$1" ] && echo y || true; }\n',
    "a predicate function": 'f() { [ -d "$1" ] && [ -f "$1/x" ]; }\n',
    "a predicate with a group": (
        'f() { [ -d "$1" ] && { [ -f "$1/x" ] || [[ -f "$1/y" ]]; }; }\n'
    ),
    "top level, not a loop or function": '[ -n "${1:-}" ] && echo y\necho z\n',
    "no test command": "f() { grep -q x y && echo z; }\n",
    "a heredoc": "cat <<'X'\nf() { [ a ] && b; }\nX\n",
    "a waiver with a reason": (
        'f() { [ -n "$1" ] && echo y; } # errexit-tail: the status is the answer\n'
    ),
}


@pytest.mark.parametrize("body,line", FLAGGED.values(), ids=FLAGGED.keys())
def test_a_false_test_in_tail_position_fails_the_seam(repo, body, line):
    code, out = run_with(repo, body)
    assert code != 0, out
    assert "FAIL tests/errexit-tail.test.sh" in out, out
    assert f"s.sh:{line}: a false test here" in out, out


@pytest.mark.parametrize("body", PASSED.values(), ids=PASSED.keys())
def test_other_shapes_pass(repo, body):
    code, out = run_with(repo, body)
    assert code == 0, out
    assert "PASS tests/errexit-tail.test.sh" in out, out


@pytest.mark.parametrize(
    "setting",
    ["#!/bin/bash\nset -e\n", "#!/bin/bash\nset -o errexit\n", "#!/bin/bash -e\n"],
)
def test_every_spelling_of_errexit_is_checked(repo, setting):
    code, out = run_with(repo, "f() { [ a ] && echo y; }\n", head=setting)
    assert code != 0, out
    assert "a false test here" in out, out


def test_a_script_without_errexit_passes(repo):
    code, out = run_with(
        repo, "f() { [ a ] && echo y; }\n", head="#!/bin/bash\nset -uo pipefail\n"
    )
    assert code == 0, out


def test_a_shebang_script_with_no_sh_suffix_is_checked(repo):
    (repo / "bin").mkdir()
    code, out = run_with(repo, "f() { [ a ] && echo y; }\n", name="bin/tool")
    assert code != 0, out
    assert "bin/tool:3: a false test here" in out, out


def test_a_waiver_with_no_reason_does_not_waive(repo):
    code, out = run_with(repo, "f() { [ a ] && echo y; } # errexit-tail:\n")
    assert code != 0, out
    assert "s.sh:3: a false test here" in out, out


def test_a_file_shfmt_cannot_parse_fails_the_gate_by_name(repo):
    code, out = run_with(repo, "f() {\n")
    assert code != 0, out
    assert "check-errexit-tail: shfmt cannot parse s.sh" in out, out


def test_a_shfmt_that_cannot_run_is_not_a_pass(repo, tmp_path):
    code, out = seam(repo, env={"PATH": path_without_uv(tmp_path)})
    assert code != 0, out
    assert "uv is not on PATH, so shfmt did not run" in out, out


def test_a_project_without_shfmt_is_not_a_pass(repo, tmp_path):
    project = bare_project(tmp_path, "bare")
    code, out = seam(repo, env={"CHECK_ERREXIT_TAIL_PROJECT": str(project)})
    assert code != 0, out
    assert "shfmt did not run" in out, out
