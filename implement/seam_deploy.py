"""The seam section's `Deploy` line: reading it, running it and carrying what it
leaves owed. The CLI over it is `selector_check.py deploy`.

`deploy_of` reads the optional `- **Deploy**: `<command>`` line and its
`- **Owed marker**:` line (#1726) for `drain`'s post-merge step; neither is gate
text, so editing them never owes a merge a seam run.
"""

import collections
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
from closing_ticket import declaration
from seam_declaration import agents_text, command_of, leading_spans

sys.path.insert(0, str(_HERE.parent / "common"))
import scratch_run
import shellcmd

# What a deploy's output line starts with to be carried into drain's report
# when the repo declares no `Owed marker` of its own; a declared one adds to it.
DEFAULT_OWED = "owed:"

# `command` is the declared deploy command, `markers` the line starts that name
# what it leaves owed (the declared ones, then `DEFAULT_OWED`).
Deploy = collections.namedtuple("Deploy", "command markers")


def deploy_in(text):
    """`(Deploy, None)`, `(None, None)` when no `Deploy` line is declared, or
    `(None, why)` when the section or the line cannot be read, never "no
    deploy" (class 1). The grammar is `implement-spec/references/closing-ticket.md`'s."""
    found = declaration(text)
    if found is None:
        return None, "AGENTS.md has no `## End-to-end seam` section"
    if "deploy" not in found:
        return None, None
    command = command_of(found["deploy"])
    if not command:
        return None, "the `Deploy` line names no command"
    # the leading run of backticked spans only: later prose may quote other words
    return Deploy(
        command, (*leading_spans(found.get("owed marker", "")), DEFAULT_OWED)
    ), None


def deploy_of(root, rev=None):
    """`deploy_in` for `root/AGENTS.md` (at `rev`); an unreadable file is
    `(None, why)`, never "no deploy"."""
    text, why = agents_text(root, rev)
    return (None, why) if why else deploy_in(text)


# How long a merge's deploy may run before its process group is killed and it
# is reported failed; `drain` reads the same bound.
DEPLOY_SECONDS = float(os.environ.get("DRAIN_DEPLOY_SECONDS", 1800))


def owed_lines(deploy, lines):
    """Every output line starting with one of `deploy`'s owed markers, case
    ignored, stripped: what the deploy still owes by eye. `drain` reads the
    same."""
    markers = tuple(m.lower() for m in deploy.markers)
    return [x.strip() for x in lines if x.strip().lower().startswith(markers)]


def deploy_refusal(root, before):
    """Why a deploy at `root` with `{before}` set to `before` must not run, or
    None: `before` is not a commit there (empty, or a placeholder never
    filled), or the checkout is not on its default branch, which is the tree
    the deploy would ship. `drain` refuses both (class 1)."""
    found = shellcmd.git(
        ["-C", root, "rev-parse", "--verify", "--quiet", f"{before}^{{commit}}"],
        ok=(0, 1),
    )
    if not before.strip() or found.returncode:
        return (
            f"`--before` {before!r} is not a commit here, so `{{before}}` has no value"
        )
    try:
        local = shellcmd.default_branch(root).split("/", 1)[-1]
    except shellcmd.CmdError as exc:
        return str(exc)
    current = shellcmd.git(["-C", root, "branch", "--show-current"]).stdout.strip()
    if current != local:
        return f"the checkout is on {current or 'a detached HEAD'}, not {local}"
    return None


def run_deploy(root, before):
    """`deploy --root <dir> --before <sha>` (#2296): the merge routes other than
    `drain` (`/implement`, a `--chris-merges` hand-over) run the repo's `Deploy`
    line the way `drain` does. It runs the command from `<dir>` with `{before}`
    filled, prints its output, then each line starting with an `Owed marker` as
    `deploy: <line>`. Exit 0 when the deploy exited 0, or printing `no deploy
    declared` when the repo declares none; 1 printing `deploy failed: <why>` for
    a refused `--before` or checkout (`deploy_refusal`), a non-zero exit, a
    timeout (its process group killed) or a command that would not start; 2
    with the reason on stderr when the declaration cannot be read, never "no
    deploy" (class 1)."""
    deploy, why = deploy_of(root)
    if why:
        print(f"selector_check.py deploy: {why}", file=sys.stderr)
        return 2
    if deploy is None:
        print("no deploy declared")
        return 0
    try:
        refused = deploy_refusal(root, before)
    except shellcmd.CmdError as exc:
        refused = f"git could not read the checkout: {exc}"
    if refused:
        print(f"deploy failed: {refused}: `{deploy.command}`")
        return 1
    command = deploy.command.replace("{before}", before)
    try:
        status, text = scratch_run.run_group(
            ["sh", "-c", command], root, DEPLOY_SECONDS
        )
    except scratch_run.ScratchError:
        print(
            f"deploy failed: timed out after {DEPLOY_SECONDS:g} s "
            f"(its process group was killed): `{command}`"
        )
        return 1
    except OSError as exc:
        print(f"deploy failed: could not start: {exc}: `{command}`")
        return 1
    print(f"deploy: ran `{command}`")
    lines = text.splitlines()
    for line in lines:
        print(line)
    for line in owed_lines(deploy, lines):
        print(f"deploy: {line}")
    if status:
        print(f"deploy failed: exited {status}")
        return 1
    return 0
