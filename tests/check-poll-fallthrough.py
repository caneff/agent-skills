#!/usr/bin/env python3
"""The poll-fallthrough gate (#3029, defect class 1). A suite that waits in a
loop and runs out of tries goes on as if the thing it waited for had happened;
so does one whose regex precondition skips the wait with no `else`.

Checked: every tracked `*.test.sh`. A polling loop is a `for`, `while` or
`until` that runs `sleep` and leaves early on `break`, `return 0` or `exit 0`.

Flagged:
- a polling loop whose next statement, in the same list, is not one that can
  fail: an `if`, `case` or `&&`/`||` list with a failure in it, a `check` call,
  or `return`/`exit` with a non-zero number. A failure is a call to `no`, `fail`,
  `die`, `bad` or `check`, such a `return`/`exit`, `false`, or an `echo`/`printf`
  that starts "FAIL". The loop's own status does not count: a loop that runs out
  ends with `sleep`'s 0.
- an `if` or `&&` list on a `=~` test that holds a polling loop, with no other
  branch that fails.

Not read: a loop written inside a string or a heredoc, and whether the check
after a loop tests the thing the loop waited for. Waive a finding on a line of
the statement, with the reason: `# poll-fallthrough: <why>`.

    check-poll-fallthrough.py

Run from the repo root (`tests/poll-fallthrough.test.sh` does). The parser is the
`shfmt` the lockfile pins; `CHECK_POLL_FALLTHROUGH_PROJECT` names the uv project
to take it from.

Exit 0 when every suite parsed and nothing was flagged, 1 otherwise."""

import itertools
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "all-audits" / "harness"))
sys.path.insert(0, str(HERE))
import auditlib
import pinned_gate
from pinned_gate import nodes, words

PREFIX = "check-poll-fallthrough"
WAIVER = re.compile(r"#\s*poll-fallthrough:\s*\S")
LOOPS = ("ForClause", "WhileClause")
REPORTERS = ("no", "fail", "die", "bad", "check")


def calls(node):
    for child in nodes(node):
        if child.get("Type") == "CallExpr" and child.get("Args"):
            yield child


def is_nonzero_exit(argv):
    return (
        argv[0] in ("return", "exit")
        and len(argv) > 1
        and argv[1].isdigit()
        and int(argv[1]) != 0
    )


def fails(node):
    """Whether anything under `node` reports a failure."""
    for call in calls(node):
        argv = words(call)
        if argv[0] in REPORTERS or argv[0] == "false" or is_nonzero_exit(argv):
            return True
        if argv[0] in ("echo", "printf") and len(call["Args"]) > 1:
            text = next(
                (n["Value"] for n in nodes(call["Args"][1]) if "Value" in n), ""
            )
            if text.startswith("FAIL"):
                return True
    return False


def is_polling(node):
    """Whether this loop sleeps and can leave before it runs out."""
    if node.get("Type") not in LOOPS:
        return False
    argvs = [words(call) for call in calls(node.get("Do"))]
    return any(a[0] == "sleep" for a in argvs) and any(
        a[0] == "break" or (a[0] in ("return", "exit") and a[1:] == ["0"])
        for a in argvs
    )


def is_checked(stmt):
    """Whether `stmt`, coming after a loop, can fail on what the loop left."""
    cmd = stmt.get("Cmd", {})
    kind = cmd.get("Type")
    if kind in ("IfClause", "CaseClause", "BinaryCmd"):
        return fails(cmd)
    if kind == "CallExpr" and cmd.get("Args"):
        argv = words(cmd)
        return argv[0] == "check" or is_nonzero_exit(argv)
    return False


def has_polling(node):
    return any(is_polling(child) for child in nodes(node))


def is_regex(node):
    return any(
        child.get("Type") == "BinaryTest" and child.get("Op") == "=~"
        for child in nodes(node)
    )


def branches(clause):
    """The statement lists of an `if`, its `elif`s and its `else`."""
    while clause:
        yield clause.get("Then", [])
        clause = clause.get("Else")


def unchecked_loops(tree):
    """The statements of polling loops with no checking statement after them."""
    checked = set()
    stmts = []
    for node in nodes(tree):
        for key in ("Stmts", "Then", "Do"):
            for stmt, after in itertools.pairwise(node.get(key, [])):
                if is_checked(after):
                    checked.add(id(stmt))
        if "Cmd" in node and is_polling(node["Cmd"]):
            stmts.append(node)
    return [stmt for stmt in stmts if id(stmt) not in checked]


def silent_guards(tree):
    """The regex guards around a polling loop with no failing way round it."""
    for node in nodes(tree):
        cmd = node.get("Cmd", {})
        kind = cmd.get("Type")
        if kind == "IfClause" and is_regex(cmd.get("Cond", [])):
            arms = list(branches(cmd))
            if has_polling(arms) and not any(
                fails(arm) for arm in arms if not has_polling(arm)
            ):
                yield node
        elif (
            kind == "BinaryCmd"
            and cmd["Op"] == "&&"
            and is_regex(cmd["X"])
            and has_polling(cmd["Y"])
        ):
            yield node


def check(path, tree, text):
    """`path:line: ...` for each unwaived finding in `path`."""
    lines = text.split("\n")
    found = [
        (stmt, "this polling loop runs out without failing")
        for stmt in unchecked_loops(tree)
    ] + [
        (stmt, "this regex guard skips its wait without failing")
        for stmt in silent_guards(tree)
    ]
    out = []
    for stmt, why in sorted(found, key=lambda f: f[0]["Pos"]["Line"]):
        start, end = stmt["Pos"]["Line"], stmt["End"]["Line"]
        if not any(WAIVER.search(line) for line in lines[start - 1 : end]):
            out.append(f"{path}:{start}: {why}: {lines[start - 1].strip()}")
    return out


def main():
    suites = pinned_gate.scope(
        prefix=PREFIX,
        tracked=auditlib.tracked_source("."),
        base=None,
        widening=(),
        kind="shell suite",
        keep=lambda path: path.endswith(".test.sh"),
    )
    project = os.environ.get("CHECK_POLL_FALLTHROUGH_PROJECT") or str(HERE.parent)
    shfmt = pinned_gate.pinned(PREFIX, "shfmt", project)
    found = [
        line
        for path in sorted(suites)
        for line in check(path, *pinned_gate.parse(PREFIX, shfmt, path))
    ]
    if found:
        print("\n".join(found))
        print(
            f"{PREFIX}: fail by name after the loop, or waive with "
            "`# poll-fallthrough: <why>`"
        )
        return 1
    print(f"{PREFIX}: {len(suites)} suites clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
