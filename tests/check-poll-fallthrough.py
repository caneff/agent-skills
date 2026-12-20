#!/usr/bin/env python3
"""The poll-fallthrough gate (#3029, defect class 1). A suite that waits in a
loop and runs out of tries goes on as if the thing it waited for had happened;
so does one whose regex precondition skips the wait with no failing way out.

Checked: every tracked `*.test.sh`. A polling loop is a `for`, `while` or
`until` (shfmt reads `until` as a while) that runs `sleep` and either leaves
early on `break`, `return 0` or `exit 0`, or, for `while` and `until`, counts
its tries in the condition.

Flagged:
- a polling loop whose next statement, in the same list, cannot fail when the
  wait ran out. It can when it is: an `||` list whose right side fails; an `&&`
  list on a negated test whose right side fails; an `if` that fails in an
  `elif` or `else`, or in its `then` when the condition is negated; a `case`
  whose `*` arm fails; a `check` call; or `return`/`exit` with a non-zero
  number. A failure is a call to `no`, `fail`, `die`, `bad` or `check`, such a
  `return`/`exit`, `false`, or an `echo`/`printf` that starts "FAIL". The
  loop's own status does not count: a loop that runs out ends with `sleep`'s 0.
- a `=~` guard that can skip a polling loop without failing: an `if` around it
  with no other branch that fails, an `&&` list with no failing `||` after it,
  an `||` list holding it, or `|| exit 0` (or `return 0`) before it.

Not checked: a loop written inside a string or a heredoc, whether the failure
names the state it waited for, and whether the test after a loop is of the
thing the loop waited for. Waive a finding on a line of the statement, with the
reason: `# poll-fallthrough: <why>`.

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
COUNTS = ("-lt", "-le", "-gt", "-ge")
NEGATIONS = ("!", "!=", "-z")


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


def is_counted(cond):
    """Whether a loop condition counts, so the loop can run out."""
    return any(
        child.get("Type") == "ArithmCmd"
        or child.get("Op") in COUNTS
        or (child.get("Type") == "CallExpr" and set(words(child)) & set(COUNTS))
        for child in nodes(cond)
    )


def is_polling(node):
    """Whether this loop sleeps and can end without what it waited for."""
    if node.get("Type") not in LOOPS:
        return False
    argvs = [words(call) for call in calls(node.get("Do"))]
    return any(a[0] == "sleep" for a in argvs) and (
        is_counted(node.get("Cond", []))
        or any(
            a[0] == "break" or (a[0] in ("return", "exit") and a[1:] == ["0"])
            for a in argvs
        )
    )


def is_negated(node):
    """Whether this condition is true when the thing tested is missing."""
    return any(
        child.get("Negated") or child.get("Op") in NEGATIONS for child in nodes(node)
    ) or any(set(words(call)) & set(NEGATIONS) for call in calls(node))


def is_checked(stmt):
    """Whether `stmt`, coming after a loop, can fail on what the loop left."""
    cmd = stmt.get("Cmd", {})
    kind = cmd.get("Type")
    if kind == "BinaryCmd":
        if cmd["Op"] == "||":
            return fails(cmd["Y"])
        return cmd["Op"] == "&&" and is_negated(cmd["X"]) and fails(cmd["Y"])
    if kind == "IfClause":
        first, *rest = branches(cmd)
        return any(fails(arm) for arm in rest) or (
            is_negated(cmd.get("Cond", [])) and fails(first)
        )
    if kind == "CaseClause":
        return any(
            fails(item.get("Stmts", []))
            for item in cmd.get("Items", [])
            if ["*"] in [[p.get("Value") for p in w["Parts"]] for w in item["Patterns"]]
        )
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


def is_quiet_exit(stmt):
    return any(
        words(call)[0] in ("return", "exit") and words(call)[1:] in ([], ["0"])
        for call in calls(stmt)
    )


def silent_guards(tree):
    """The `=~` guards that can skip a polling loop without failing."""
    named = set()  # `&&` lists a failing `||` follows
    for node in nodes(tree):
        cmd = node.get("Cmd", {})
        if cmd.get("Type") == "BinaryCmd" and cmd["Op"] == "||" and fails(cmd["Y"]):
            named.add(id(cmd["X"]))
        for key in ("Stmts", "Then", "Do"):
            for i, stmt in enumerate(node.get(key, [])):
                guard = stmt.get("Cmd", {})
                if (
                    guard.get("Type") == "BinaryCmd"
                    and guard["Op"] == "||"
                    and is_regex(guard["X"])
                    and is_quiet_exit(guard["Y"])
                    and has_polling(node[key][i + 1 :])
                ):
                    yield stmt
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
            and cmd["Op"] in ("&&", "||")
            and id(node) not in named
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
            f"{PREFIX}: fail after the loop, naming what never came, or waive with "
            "`# poll-fallthrough: <why>`"
        )
        return 1
    print(f"{PREFIX}: {len(suites)} suites clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
