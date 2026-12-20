"""The poll-fallthrough gate (#3029), tested through its seam: `bash
tests/all.sh` in a scratch repo that holds the gate's files and the suite under
test.

Every red asserts the checker's own `file:line` message (defect class 3)."""

import os
import subprocess

import pytest
from gate_fixture import ROOT, commit, make_repo
from gate_fixture import seam as gate_seam

GATE_FILES = (
    "tests/poll-fallthrough.test.sh",
    "tests/check-poll-fallthrough.py",
)
# `exit 0` keeps the planted suite inert when the seam runs it; the checker
# parses what follows all the same. Each body's first line is line 3.
HEAD = "#!/usr/bin/env bash\nexit 0\n"
LOOP = "for i in $(seq 9); do [ -e x ] && break; sleep 0.1; done\n"


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path, GATE_FILES, {"clean.test.sh": HEAD})


def suite(repo):
    """The gate's suite run directly, without `all.sh` around it: (exit code, output)."""
    r = subprocess.run(
        ["bash", "tests/poll-fallthrough.test.sh"],
        cwd=repo,
        env={**os.environ, "CHECK_POLL_FALLTHROUGH_PROJECT": str(ROOT)},
        capture_output=True,
        text=True,
    )
    return r.returncode, r.stdout + r.stderr


def run_with(repo, body, through_seam=False):
    (repo / "s.test.sh").write_text(HEAD + body)
    commit(repo, "plant")
    if through_seam:
        return gate_seam(repo, "CHECK_POLL_FALLTHROUGH_PROJECT")
    return suite(repo)


FLAGGED = {
    "nothing follows": (LOOP, 3),
    "an unchecked command follows": (LOOP + "cat x\n", 3),
    "an if with no failure arm follows": (LOOP + "if [ -e x ]; then cat x; fi\n", 3),
    "an exit 0 follows": (LOOP + "[ -e x ] || exit 0\n", 3),
    "the loop's own status is tested": (LOOP.rstrip() + " || exit 1\n", 3),
    "last in a function": (
        "f() {\n  for i in 1 2; do\n    [ -e x ] && break\n    sleep 1\n  done\n}\n",
        4,
    ),
    "return 0 form with no failure after": (
        "f() {\n  for i in 1; do [ -e x ] && return 0; sleep 1; done\n}\n",
        4,
    ),
    "a while loop": ("while :; do [ -e x ] && break; sleep 1; done\n", 3),
    "a regex guard with no failure branch": (
        "if [[ $p =~ ^[0-9]+$ ]]; then\n  " + LOOP + "  [ -e x ] || exit 1\nfi\n",
        3,
    ),
    "a regex && guard": (
        "[[ $p =~ ^[0-9]+$ ]] && {\n  " + LOOP + "  [ -e x ] || exit 1\n}\n",
        3,
    ),
    "a failure on the success arm only": (
        LOOP + "if [ -e x ]; then check 'x holds y' grep -q y x; fi\n",
        3,
    ),
    "a failing case arm that is not the default": (
        LOOP + 'case "$s" in done) echo "FAIL: odd" ;; esac\n',
        3,
    ),
    "a failure in a pipeline": (LOOP + "[ -e x ] | false\n", 3),
    "a failure after && alone": (LOOP + "[ -e x ] && no found\n", 3),
    "a counter-bounded while": (
        "while [ ! -e x ] && [ $n -lt 9 ]; do sleep 1; n=$((n+1)); done\n",
        3,
    ),
    "a regex || guard": (
        "[[ ! $p =~ ^[0-9]+$ ]] || {\n  " + LOOP + "  [ -e x ] || exit 1\n}\n",
        3,
    ),
    "a regex early exit 0 before the wait": (
        "[[ $p =~ ^[0-9]+$ ]] || exit 0\n" + LOOP + "[ -e x ] || exit 1\n",
        3,
    ),
    "a waiver with no reason": (LOOP.rstrip() + " # poll-fallthrough:\n", 3),
}

PASSED = {
    "an or-fail follows": LOOP + '[ -e x ] || no "x never appeared"\n',
    "an and-or follows": LOOP + '[ -e x ] && ok y || no "x never appeared"\n',
    "an if with a failure arm follows": (
        LOOP + 'if [ -e x ]; then echo "PASS: x"; else echo "FAIL: no x"; fi\n'
    ),
    "a check call follows": LOOP + 'check "x never appeared" [ -e x ]\n',
    "a group that returns 1": LOOP + "[ -e x ] || { echo no x; return 1; }\n",
    "return 1 after a return 0 loop": (
        "f() {\n  for i in 1; do [ -e x ] && return 0; sleep 1; done\n  return 1\n}\n"
    ),
    "a regex guard with a failure branch": (
        "if ! [[ $p =~ ^[0-9]+$ ]]; then\n  no bad-pid\nelse\n  "
        + LOOP
        + "  [ -e x ] || no never\nfi\n"
    ),
    "a negated if that fails": LOOP + "if [ ! -e x ]; then no never; fi\n",
    "an unequal if that fails": LOOP + 'if [ "$s" != up ]; then no never; fi\n',
    "a negated && that fails": LOOP + "[ ! -e x ] && no never\n",
    "a failing default case arm": (
        LOOP + 'case "$s" in up) ;; *) echo "FAIL: never up" ;; esac\n'
    ),
    "a regex && guard with an or-fail": (
        "[[ $p =~ ^[0-9]+$ ]] && {\n  "
        + LOOP
        + "  [ -e x ] || no never\n} || no bad-pid\n"
    ),
    "a loop with no sleep": "for i in 1 2; do [ -e x ] && break; done\n",
    "a loop with no break": "for i in 1 2; do sleep 1; done\n",
    "a loop inside a string": "sh -c 'for i in 1; do break; sleep 1; done'\n",
    "a waiver with a reason": (
        LOOP.rstrip() + " # poll-fallthrough: the caller asserts on x\n"
    ),
}


@pytest.mark.parametrize("body,line", FLAGGED.values(), ids=FLAGGED.keys())
def test_a_silent_fallthrough_fails_the_seam(repo, body, line):
    code, out = run_with(repo, body)
    assert code != 0, out
    assert f"s.test.sh:{line}: " in out, out


@pytest.mark.parametrize("body", PASSED.values(), ids=PASSED.keys())
def test_a_handled_outcome_passes(repo, body):
    code, out = run_with(repo, body)
    assert code == 0, out


def test_the_seam_runs_the_gate_and_reports_its_verdict_by_name(repo):
    code, out = run_with(repo, LOOP, through_seam=True)
    assert code != 0, out
    assert "FAIL tests/poll-fallthrough.test.sh" in out, out
    assert "s.test.sh:3: " in out, out
    code, out = run_with(
        repo, LOOP + '[ -e x ] || no "x never appeared"\n', through_seam=True
    )
    assert code == 0, out
    assert "PASS tests/poll-fallthrough.test.sh" in out, out


def test_an_unparsable_suite_is_not_a_pass(repo):
    code, out = run_with(repo, "for do done (\n")
    assert code != 0, out
    assert "check-poll-fallthrough: shfmt cannot parse s.test.sh" in out, out
