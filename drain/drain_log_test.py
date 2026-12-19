"""Every `git log` under `drain/` leaves main's commits out (#2652).

A worker that merges or rebases main brings main's commits into its branch, and a log
of `since..branch` lists them as the worker's own (found building #2631). So a `log`
argument list must carry `^{ctx.default}`, unless the only revision it names is
`ctx.default` itself, which reads main and credits nobody. `--first-parent` does not
count: after a rebase main's commits are on the first-parent line. Read from the
source: an argument the check cannot read counts as a revision. It reads list and tuple
literals that start `log` or `git`, not command strings or lists built up in steps.
"""

import ast
from pathlib import Path

import pytest

DRAIN = Path(__file__).resolve().parent
# the options a log of `ctx.default` alone may carry: none of these adds a revision
# (`--all`, `--branches` and their kin would walk the workers' branches)
PLAIN = ("'-n", "'-i'", "'-E'", "'--format=", "f'--grep=", "'--reverse'")


def log_calls(source):
    """The arguments after `log` of each list in `source` that starts `log` or `git`."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.List, ast.Tuple)):
            words = [
                e.value if isinstance(e, ast.Constant) else None for e in node.elts
            ]
            if words[:1] in (["log"], ["git"]) and "log" in words:
                args = node.elts[words.index("log") + 1 :]
                yield node.lineno, [ast.unparse(a) for a in args]


def leaves_main_out(args):
    if "'--'" in args:
        args = args[: args.index("'--'")]  # what follows is paths
    if "f'^{ctx.default}'" in args:
        return True
    return [a for a in args if not a.startswith(PLAIN)] == ["ctx.default"]


def offenders(source):
    return [line for line, args in log_calls(source) if not leaves_main_out(args)]


def test_no_log_under_drain_can_credit_mains_commits_to_a_worker():
    sources = {
        p.name: p.read_text()
        for p in DRAIN.rglob("*.py")
        if not p.name.endswith("_test.py")
    }
    # the scan saw the calls it exists for: nothing read is not nothing wrong
    for known in ("drain_tries.py", "drain_finish.py"):
        assert list(log_calls(sources[known])), f"no log call read in {known}"
    bad = [
        f"drain/{n}:{line}" for n, s in sorted(sources.items()) for line in offenders(s)
    ]
    assert bad == [], f"git log without ^{{ctx.default}}: {bad}"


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
        '["git", "-C", root, "log", f"{since}..{branch}"]',
        '["git", "--no-pager", "log", f"{since}..{branch}"]',
        '["log", "--first-parent", f"{since}..{branch}"]',
        '["log", "--all", ctx.default]',
        '["log", "--branches", ctx.default]',
    ],
)
def test_a_log_that_could_list_mains_commits_is_named(call):
    assert offenders(f"git({call}, cwd=root)\n")


@pytest.mark.parametrize(
    "call",
    [
        '["log", f"{since}..{branch}", f"^{ctx.default}", "--"]',
        '["git", "-C", root, "log", f"{since}..{branch}", f"^{ctx.default}"]',
        '["log", "-n1", f"--grep={pattern}", ctx.default]',
        '["diff", f"{main}...{head}"]',
    ],
)
def test_a_log_that_leaves_main_out_passes(call):
    assert offenders(f"git({call}, cwd=root)\n") == []
