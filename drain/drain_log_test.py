"""Every `git log` under `drain/` leaves main's commits out (#2652).

A worker that merges or rebases main brings main's commits into its branch, and a log
of `since..branch` lists them as the worker's own (found building #2631). So a `log`
argument list must carry `^{ctx.default}` or `--first-parent`, unless the only revision
it names is `ctx.default` itself, which reads main and credits nobody. Read from the
source: an argument the check cannot read counts as a revision.
"""

import ast
from pathlib import Path

import pytest

DRAIN = Path(__file__).resolve().parent
EXCLUDES = ("'--first-parent'", "f'^{ctx.default}'")


def log_calls(source):
    """The argument lists in `source` that start `log` or `git log`."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.List, ast.Tuple)):
            words = [e.value for e in node.elts[:2] if isinstance(e, ast.Constant)]
            if words[:1] == ["log"] or words == ["git", "log"]:
                args = node.elts[2 if words[0] == "git" else 1 :]
                yield node.lineno, [ast.unparse(a) for a in args]


def leaves_main_out(args):
    if "'--'" in args:
        args = args[: args.index("'--'")]  # what follows is paths
    if any(a in EXCLUDES for a in args):
        return True
    revs = [a for a in args if not a.startswith(("'-", "f'-"))]
    return revs == ["ctx.default"]


def offenders(source):
    return [line for line, args in log_calls(source) if not leaves_main_out(args)]


def test_no_log_under_drain_can_credit_mains_commits_to_a_worker():
    sources = {
        p.name: p.read_text()
        for p in DRAIN.rglob("*.py")
        if not p.name.endswith("_test.py")
    }
    # the scan saw the calls it exists for: nothing read is not nothing wrong
    assert list(log_calls(sources["drain_tries.py"]))
    bad = [
        f"drain/{n}:{line}" for n, s in sorted(sources.items()) for line in offenders(s)
    ]
    assert bad == [], f"git log without ^{{ctx.default}} or --first-parent: {bad}"


@pytest.mark.parametrize(
    "call",
    [
        '["log", f"{since}..{branch}"]',
        '["log", "--format=%h", f"{since}...{branch}", "--"]',
        '["git", "log", f"{since}..{branch}"]',
        '("log", span)',
        '["log", branch, f"^{since}"]',
        '["log", f"{since}..{ctx.default}"]',
        '["log", f"{since}..{branch}", "--", f"^{ctx.default}"]',
        '["log", *revs]',
        '["log"]',
    ],
)
def test_a_log_that_could_list_mains_commits_is_named(call):
    assert offenders(f"git({call}, cwd=root)\n")


@pytest.mark.parametrize(
    "call",
    [
        '["log", f"{since}..{branch}", f"^{ctx.default}", "--"]',
        '["log", "--first-parent", f"{since}..{branch}"]',
        '["log", "-n1", f"--grep={pattern}", ctx.default]',
        '["diff", f"{main}...{head}"]',
    ],
)
def test_a_log_that_leaves_main_out_passes(call):
    assert offenders(f"git({call}, cwd=root)\n") == []
