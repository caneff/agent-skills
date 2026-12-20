"""A `$(... timeout ...)` keeps `timeout`'s status, and kills an interactive shell
outright (#3020).

# all.sh: repo-wide (reads every tracked shell file)

On #3010 `timeout -k 1 5 bash -i -c ...` inside `$(...)` with `$?` dropped read a
timed-out probe as an answer: `bash -i` ignores SIGTERM, resumed and printed.
So, in every tracked shell file:

- the substitution's status is read: a plain assignment followed by `$?`, joined
  by `&&` or `||`, used as an `if` or `while` condition, or in a `set -e` file.
  An argument, a `local`/`export` assignment or a command after `timeout` in the
  substitution loses it.
- an interactive shell (`bash -i`) is timed out with `-s KILL`, or its status is
  compared with 124 or 137 on one of the next two statements.

Where the answer itself is checked and no answer is the safe case, waive it with
`# timeout-status: <why>` on the line above the statement or one of its lines.
"""

import re
from pathlib import Path

import pinned_gate
import pytest
from pinned_gate import nodes, parse, parse_source, sets_errexit, words
from tracked_scan import tracked

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "timeout-status"
SHELLS = {"sh", "bash", "zsh", "dash"}
WRAPPERS = {"env", "setsid", "nice", "nohup", "command", "stdbuf", "sudo"}
WAIVER = re.compile(r"#\s*timeout-status:\s*\S")
# A status compared with `timeout`'s 124 or the kill's 137, or a `case` arm.
COMPARED = re.compile(
    r"""(-(lt|le|eq|ne|ge|gt)|[=!<>]=|\s[<>])\s*["']?(124|137)\b|\b(124|137)\s*[|)]"""
)


def timed(call):
    """The words from `timeout` on, or None when `call` does not run it."""
    argv = words(call)
    for i, word in enumerate(argv):
        if word.rsplit("/", 1)[-1] == "timeout" and runs_next(argv[:i]):
            return argv[i:]
    return None


def runs_next(before):
    """Whether the words `before` a command only wrap it, so it runs."""
    if set(before) & {"-v", "-V"}:
        return False
    return all(
        w in WRAPPERS
        or w.startswith("-")
        or "=" in w
        # A word `env` takes: the name after `-u`, or one quoted or expanded.
        or (before[0] == "env" and (w == "" or before[i - 1] == "-u"))
        for i, w in enumerate(before)
    )


def interactive(argv):
    """Whether the command `timeout` runs is a shell given `-i`."""
    for i, word in enumerate(argv):
        if word.rsplit("/", 1)[-1] in SHELLS:
            return any(re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z]*", w) for w in argv[i + 1 :])
    return False


def killed(argv):
    joined = " ".join(argv)
    return bool(re.search(r"(-s ?|--signal[= ])(SIG)?(KILL|9)\b", joined))


def bears_status(stmt, call, pipefail):
    """Whether `call`'s exit status can become `stmt`'s."""
    cmd = stmt.get("Cmd", {})
    if cmd is call:
        return True
    kind = cmd.get("Type")
    if kind == "BinaryCmd":
        sides = (
            [cmd["Y"]] if cmd["Op"] == "|" and not pipefail else [cmd["X"], cmd["Y"]]
        )
        return any(bears_status(side, call, pipefail) for side in sides)
    if kind in ("Subshell", "Block"):
        return bears_status(cmd["Stmts"][-1], call, pipefail)
    return False


def reads_status(tree):
    return any(
        n.get("Type") == "ParamExp" and n.get("Param", {}).get("Value") == "?"
        for n in nodes(tree)
    )


def statement_lists(tree):
    """Every list of statements in the tree: (statements, is a condition)."""
    for node in nodes(tree):
        for key in ("Stmts", "Then", "Else", "Do", "Cond"):
            stmts = node.get(key)
            if isinstance(stmts, list):
                yield stmts, key == "Cond"


def ignores(stmt):
    """Whether `stmt` is `:` or `true`, which drop the status on its left."""
    return words(stmt.get("Cmd", {})) in ([":"], ["true"])


def holders(tree):
    """(statement, consumed, next two) for every statement, `consumed` meaning
    its status is branched on."""
    seen = {}
    for stmts, condition in statement_lists(tree):
        for i, stmt in enumerate(stmts):
            seen[id(stmt)] = (
                stmt,
                condition and i == len(stmts) - 1,
                stmts[i + 1 : i + 3],
            )
    for node in nodes(tree):
        if node.get("Type") == "BinaryCmd" and node["Op"] in ("&&", "||"):
            entry = seen.get(id(node["X"]))
            read = not (node["Op"] == "||" and ignores(node["Y"]))
            seen[id(node["X"])] = (node["X"], read, entry[2] if entry else [])
            seen.setdefault(id(node["Y"]), (node["Y"], False, []))
    return seen.values()


def direct_substitutions(stmt):
    """The `$(...)` of `stmt` that no statement nested in it owns."""
    stack = [stmt.get("Cmd", {})]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            if node.get("Type") == "CmdSubst":
                yield node
            elif "Cmd" not in node:
                stack.extend(node.values())


def waived(lines, stmt):
    above = max(stmt["Pos"]["Line"] - 2, 0)
    return any(WAIVER.search(line) for line in lines[above : stmt["End"]["Line"]])


def findings(tree, text):
    """The line of each `$(... timeout ...)` that breaks either rule."""
    errexit = sets_errexit(tree, text)
    pipefail = "pipefail" in text
    lines = text.split("\n")
    found = set()
    for stmt, branched, after in holders(tree):
        cmd = stmt.get("Cmd", {})
        assigns = cmd.get("Type") == "CallExpr" and not cmd.get("Args")
        # The waiver covers a dropped status only, never a soft kill.
        dropped_ok = waived(lines, stmt)
        kept = assigns and (
            branched or errexit or bool(after and reads_status(after[0]))
        )
        checked = any(COMPARED.search(lines[s["Pos"]["Line"] - 1]) for s in after)
        for subst in direct_substitutions(stmt):
            inner = subst.get("Stmts", [])
            read_inside = reads_status(subst)
            for call in [n for n in nodes(subst) if n.get("Type") == "CallExpr"]:
                argv = timed(call)
                if argv is None:
                    continue
                borne = bool(inner) and bears_status(inner[-1], call, pipefail)
                dropped = not (kept and borne) and not read_inside and not dropped_ok
                soft = interactive(argv) and not killed(argv) and not checked
                if dropped or soft:
                    found.add(call["Pos"]["Line"])
    return sorted(found)


def shfmt():
    return pinned_gate.pinned(PREFIX, "shfmt", str(ROOT))


def shell_files():
    files = [
        p
        for raw in tracked(ROOT)
        if "fixtures" not in (p := raw.decode()).split("/")
        and (ROOT / p).is_file()
        and pinned_gate.is_shell(PREFIX, str(ROOT / p))
    ]
    assert files, "git tracks no shell file, so nothing was checked"
    return files


def test_every_timed_substitution_keeps_its_status():
    binary = shfmt()
    bad = [
        f"{path}:{line}"
        for path in shell_files()
        for line in findings(*parse(PREFIX, binary, ROOT / path))
    ]
    assert bad == [], (
        "read the status of each `$(... timeout ...)`, and give an interactive "
        "shell `-s KILL`"
    )


def check(tmp_path, source):
    return findings(*parse_source(PREFIX, ROOT, tmp_path, source))


@pytest.mark.parametrize(
    "source",
    [
        'out=$(timeout 5 x)\necho "$out"\n',
        'echo "$(timeout 5 x)"\n',
        "f() {\n  local out=$(timeout 5 x); rc=$?\n}\n",
        "out=$(timeout 5 x | head -1); rc=$?\n",
        "out=$(timeout 5 x; echo done); rc=$?\n",
        "out=$(timeout -k 1 5 bash -i -c y); rc=$?\n",
        'out=$(env -u BASH_ENV SHELL="$s" timeout 5 x)\n',
        "# timeout-status:\nout=$(timeout 5 x)\n",
        "out=$(timeout 5 x) || :\n",
        "out=$(timeout 5 x) || true\n",
        "# timeout-status: checked below\nout=$(timeout 5 bash -i -c y)\n",
        "out=$(timeout 5 bash -i -c y); rc=$?\nsleep 124\n",
        "out=$(HOME=/h setsid -w timeout 5 bash --rcfile f -i -c y) || exit 1\n",
        "set -e\nout=$(timeout 5 bash -ic y)\n",
    ],
)
def test_a_lost_status_or_a_soft_kill_is_reported(tmp_path, source):
    assert len(check(tmp_path, source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        "out=$(timeout 5 x); rc=$?\n",
        "out=$(timeout 5 x)\nrc=$?\n",
        'out="$(timeout 5 x 2>&1)" || exit 1\n',
        "if ! out=$(timeout 5 x); then exit 1; fi\n",
        "set -euo pipefail\nout=$(timeout 5 x)\n",
        "out=$( (sleep 9 | timeout 5 x) 2>/dev/null); rc=$?\n",
        'out=$(timeout 5 x; echo "rc=$?")\n',
        "out=$(timeout -s KILL 5 bash -i -c y </dev/null); rc=$?\n",
        'out=$(timeout 5 bash -i -c y); rc=$?\n[ "$rc" -lt 124 ] || out=\n',
        "out=$(timeout 5 bash -i -c y); rc=$?\ncase $rc in 124 | 137) out= ;; esac\n",
        "out=$(timeout 5 x) || echo no\n",
        'p=$(command -v timeout)\necho "$(date)"\ntimeout 5 x\n',
        'x=$(row "$f" outcome timeout)\necho "$x"\n',
        "# timeout-status: no answer is checked below\nout=$(timeout 5 x)\n",
    ],
)
def test_a_kept_status_passes(tmp_path, source):
    assert check(tmp_path, source) == []
