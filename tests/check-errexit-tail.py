#!/usr/bin/env python3
"""The errexit-tail gate (#2559). Under `set -e`, `[ ... ] && cmd` as the last
statement of a function or loop body leaves status 1 when the test is false:
errexit ignores the `&&` list itself, then the caller of the function exits on
that status and says nothing.

Checked: every tracked shell file that turns errexit on, and every file one of
them sources, matched by the file name at the end of the `.` or `source` path
(a path held wholly in a variable is not followed).

Flagged there: an `&&` list that holds a test (`[`, `[[`, `test`, `((`) left of
its last `&&`, sitting where its status becomes a function's or a loop body's,
through `if` branches, `case` arms and groups. A loop in the middle of a body
is flagged too: its status goes unread only until it becomes the last
statement. A list that ends in a test is a predicate (`[ -d x ] && [ -f x/y ]`), whose
status is the answer, and passes.

Fix with `if`, or `|| true`, or a following statement. Where the status is
wanted, waive it on a line of the statement, with the reason:
`# errexit-tail: <why>`.

    check-errexit-tail.py

Run from the repo root (`tests/errexit-tail.test.sh` does). It always reads the
whole repo. The parser is the `shfmt` the lockfile pins (shfmt-py);
`CHECK_ERREXIT_TAIL_PROJECT` names the uv project to take it from, as
`check-shellcheck.py`'s variable does.

Exit 0 when every file parsed and nothing was flagged, 1 otherwise."""

import functools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "all-audits" / "harness"))
sys.path.insert(0, str(HERE))
import auditlib
import pinned_gate

PREFIX = "check-errexit-tail"
WAIVER = re.compile(r"#\s*errexit-tail:\s*\S")
SHEBANG_E = re.compile(r"#!.*\s-[a-zA-Z]*e")


def nodes(node):
    """Every dict in shfmt's JSON tree."""
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from nodes(child)
    elif isinstance(node, list):
        for child in node:
            yield from nodes(child)


def words(call):
    """A command's words that are plain literals, others as ""."""
    return [
        parts[0].get("Value", "") if len(parts) == 1 else ""
        for parts in (arg.get("Parts", []) for arg in call.get("Args", []))
    ]


def sets_errexit(tree, text):
    if SHEBANG_E.match(text.partition("\n")[0]):
        return True
    for node in nodes(tree):
        if node.get("Type") != "CallExpr":
            continue
        argv = words(node)
        if argv[:1] != ["set"]:
            continue
        for i, arg in enumerate(argv[1:], 1):
            if not arg.startswith("-") or arg.startswith("--"):
                continue
            if "e" in arg or (arg.endswith("o") and argv[i + 1 : i + 2] == ["errexit"]):
                return True
    return False


def is_predicate(stmt):
    cmd = stmt.get("Cmd", {})
    kind = cmd.get("Type")
    if kind in ("TestClause", "ArithmCmd"):
        return True
    if kind == "CallExpr":
        return words(cmd)[:1] in (["["], ["test"])
    if kind == "BinaryCmd" and cmd["Op"] in ("&&", "||"):
        return is_predicate(cmd["X"]) and is_predicate(cmd["Y"])
    if kind in ("Block", "Subshell"):
        return bool(cmd.get("Stmts")) and is_predicate(cmd["Stmts"][-1])
    return False


def holds_test(stmt):
    cmd = stmt.get("Cmd", {})
    if cmd.get("Type") == "BinaryCmd" and cmd["Op"] in ("&&", "||"):
        return holds_test(cmd["X"]) or holds_test(cmd["Y"])
    return is_predicate(stmt)


def tails(stmt):
    """The flagged statements among those whose status can become `stmt`'s."""
    cmd = stmt.get("Cmd", {})
    kind = cmd.get("Type")
    if kind == "BinaryCmd" and cmd["Op"] in ("&&", "||"):
        if cmd["Op"] == "&&" and holds_test(cmd["X"]) and not is_predicate(cmd["Y"]):
            yield stmt
        yield from tails(cmd["Y"])
    elif kind in ("Block", "Subshell"):
        yield from last(cmd.get("Stmts"))
    elif kind == "IfClause":
        branch = cmd
        while branch:
            yield from last(branch.get("Then"))
            branch = branch.get("Else")
    elif kind == "CaseClause":
        for item in cmd.get("Items", []):
            yield from last(item.get("Stmts"))


def last(stmts):
    if stmts:
        yield from tails(stmts[-1])


def findings(tree):
    """The flagged statements in every function and loop body."""
    for node in nodes(tree):
        kind = node.get("Type")
        if kind == "FuncDecl":
            yield from tails(node["Body"])
        elif kind in ("ForClause", "WhileClause"):
            yield from last(node.get("Do"))


def sourced_names(tree):
    """The file names this file's `.` and `source` commands end in."""
    for node in nodes(tree):
        if node.get("Type") != "CallExpr" or words(node)[:1] not in (
            ["."],
            ["source"],
        ):
            continue
        for arg in node["Args"][1:2]:
            literals = [n["Value"] for n in nodes(arg) if n.get("Type") == "Lit"]
            if literals:
                yield Path(literals[-1]).name


def parse(shfmt, path):
    """(tree, text) of `path`."""
    data = Path(path).read_bytes()
    r = subprocess.run(
        [shfmt, "-ln", "bash", "--to-json"], input=data, capture_output=True
    )
    if r.returncode != 0:
        sys.exit(
            f"{PREFIX}: shfmt cannot parse {path}, so it was not checked: "
            f"{r.stderr.decode(errors='replace').strip()}"
        )
    return json.loads(r.stdout), data.decode(errors="replace")


def under_errexit(parsed):
    """The paths that turn errexit on, and the paths those source."""
    reached = {
        path for path, (tree, text) in parsed.items() if sets_errexit(tree, text)
    }
    queue = sorted(reached)
    while queue:
        names = set(sourced_names(parsed[queue.pop()][0]))
        for path in parsed:
            if path not in reached and Path(path).name in names:
                reached.add(path)
                queue.append(path)
    return reached


def check(path, tree, text):
    """`path:line: ...` for each unwaived finding in `path`."""
    lines = text.split("\n")
    flagged = {(stmt["Pos"]["Line"], stmt["End"]["Line"]) for stmt in findings(tree)}
    return [
        f"{path}:{start}: a false test here leaves the function or loop with status 1 "
        f"under set -e: {lines[start - 1].strip()}"
        for start, end in sorted(flagged)
        if not any(WAIVER.search(line) for line in lines[start - 1 : end])
    ]


def main():
    files = pinned_gate.scope(
        prefix=PREFIX,
        tracked=auditlib.tracked_source("."),
        base=None,
        widening=(),
        kind="shell",
        keep=functools.partial(pinned_gate.is_shell, PREFIX),
    )
    project = os.environ.get("CHECK_ERREXIT_TAIL_PROJECT") or str(HERE.parent)
    shfmt = pinned_gate.pinned(PREFIX, "shfmt", project)
    parsed = {path: parse(shfmt, path) for path in files}
    checked = under_errexit(parsed)
    found = [line for path in sorted(checked) for line in check(path, *parsed[path])]
    if found:
        print("\n".join(found))
        print(f"{PREFIX}: fix with `if`, or waive with `# errexit-tail: <why>`")
        return 1
    print(
        f"{PREFIX}: {len(checked)} errexit files clean, "
        f"{len(files) - len(checked)} without errexit"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
