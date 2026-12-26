"""The suites the narrowed command selects: the listing run, its state file and the
`selector:` comment a merge leaves on its PR; also the failed suites a seam log
names. The CLI over it is `selector_check.py`.

The worker's green run records the selection: `revalidate.py` keeps its comment in
`listing_file(sha)` and `pr_tail.py` posts it. A merge that makes the run itself
runs `list` before it and `comment` after. The comment is one line, then the
suites one per line in a fence:

    selector: listed <k> suites from `<listing command>`
    selector: not checked: <why>    no readable listing

The comment judges nothing; the nightly backstop reads it. A repeated run posts
again, and the last `selector:` comment of a PR is the run it landed on. Both
subcommands exit 0 whatever they recorded, and a failed post is said on stdout,
so no caller has a status to read as a reason to hold or allow a merge.

A repo with no `Narrowed` line gets no listing run (`list` exits 3 and writes no
state) and no comment. For a slice's scope (`--slice`) read `Slice` for `Narrowed`.

The listing command is the section's `Listing` line, else the narrowed command
with `--list` appended when that is one plain command, else none
(`implement-spec/references/closing-ticket.md`). A listing past `LISTING_SECONDS`
has its whole process group killed, and so does one whose caller dies.

A `cache:` section follows when the gating run's row in the repo's
`seam-runs.jsonl` (`$SEAM_RUNS_LOG`, else `$XDG_CACHE_HOME` or `~/.cache`,
`/<repo name>/seam-runs.jsonl`) has a `reused` field (a JSON list of Pants addresses):

    cache: reused <n> suites    the addresses follow, one per line in a fence
    cache: not checked: <why>   the log is there and the run's row is not

`comment` reads only the rows added since `list` that carry the tree's `HEAD`.
No log, or a row with no `reused` field, adds no section.

An absent listing is `not checked`, never an empty selection (class 1): one that
exited non-zero, printed nothing, was never run or whose state file is gone. A
suite is a whole line, since the runner labels a suite with its command.
"""

import collections
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
from closing_ticket import declaration
from seam_declaration import against, agents_text, command_of

sys.path.insert(0, str(_HERE.parent / "common"))
import scratch_run
import shellcmd
import tracker as issue_tracker
import tracker_core

LISTING_SECONDS = 600
_FAIL = re.compile(r"^FAIL (\S.*?)\s*$")


# `command` is the command that lists, or `None` with `error` saying why there
# is none.
Listing = collections.namedtuple("Listing", "command error", defaults=(None,))


# What makes a command more than one plain command, quoted or not: appended to
# such a line, `--list` reaches at most its last part and the rest runs for
# real. Read this widely on purpose, since a false match only costs a
# listing.
_NOT_PLAIN = re.compile(r"[;&|<>()#]")


def listing_in(text, base=None, scoped=False):
    """`None` when `text` (an `AGENTS.md`) declares no `Narrowed` line (no
    comment is owed), else a `Listing`: the `Listing` line's command as
    declared, or the `Narrowed` command with `--list` appended when that is one
    plain command. Anything else names no listing command, and says why.
    `scoped` reads the `Slice` line in place of `Narrowed`."""
    found = declaration(text)
    run = "slice" if scoped else "narrowed"
    if not found or run not in found:
        return None
    key, value = run, found[run]
    if "listing" in found:
        key, value = "listing", found["listing"]
    command = command_of(value)
    if not command:
        return Listing(None, f"the `{key.title()}` line names no command")
    command = against(command, base)
    if key == "listing":
        return Listing(command)
    found_in = _NOT_PLAIN.search(command)
    if found_in:
        return Listing(
            None,
            f"`{command}` is not one plain command (it holds `{found_in.group()}`), "
            "so `--list` is not appended to it; declare a `Listing` line",
        )
    return Listing(f"{command} --list")


def runs_log(root):
    named = os.environ.get("SEAM_RUNS_LOG")
    if named:
        return Path(root) / named
    try:
        slug = shellcmd.origin_slug(root)
    except shellcmd.CmdError:
        return None
    cache = os.environ.get("XDG_CACHE_HOME") or Path("~/.cache").expanduser()
    return Path(cache) / slug.split("/")[1] / "seam-runs.jsonl" if slug else None


def log_end(path):
    try:
        return path.stat().st_size if path else 0
    except OSError:
        return 0


def read_listing(root, rev=None, base=None, scoped=False):
    """`listing_in` for `root/AGENTS.md` (at `rev`); no file declares
    nothing."""
    text, _ = agents_text(root, rev)
    return None if text is None else listing_in(text, base, scoped)


def record_listing(root, state_path, rev=None, base=None, scoped=False):
    """Run the listing and write the state file. Returns False when the repo
    declares no such line (`listing_in`): nothing is written. Any state an
    earlier run left is removed first, so a run that dies before writing is read
    as "no listing record", never as the previous merge's listing."""
    if Path(state_path).is_file():
        Path(state_path).unlink()
    lister = read_listing(root, rev, base, scoped)
    if lister is None:
        return False
    state = {
        "command": lister.command,
        "status": None,
        "listing": [],
        "error": lister.error,
        "runs_log_at": log_end(runs_log(root)),
    }
    if lister.command:
        try:
            status, out = scratch_run.run_group(
                ["sh", "-c", lister.command],
                root,
                LISTING_SECONDS,
                stderr=subprocess.DEVNULL,
                lifeline=True,
            )
            state["status"] = status
            state["listing"] = [x.strip() for x in out.splitlines() if x.strip()]
        except (OSError, scratch_run.ScratchError) as exc:
            state["error"] = (
                f"the listing command could not run ({' '.join(str(exc).split())[:150]})"
            )
    with Path(state_path).open("w") as f:
        json.dump(state, f)
    return True


def failing_suites(log_path):
    """`(suites, None)` in first-seen order, or `([], why)`: the suites a seam log
    names as failed, for the nightly backstop. `FAIL <suite>` is read only at the
    start of a line, since a failing suite's output and a reprinted child failure
    are indented, and takes the rest of the line, since a suite is labelled with
    its whole command."""
    try:
        with Path(log_path).open(errors="replace") as f:
            found = [m.group(1) for m in (_FAIL.match(x) for x in f) if m]
    except OSError as exc:
        return (
            [],
            f"the seam's log could not be read ({' '.join(str(exc).split())[:100]})",
        )
    if not found:
        return [], "the seam's log has no `FAIL <suite>` line"
    return list(dict.fromkeys(found)), None


def fenced(head, lines):
    return f"{head}\n\n```\n" + "\n".join(lines) + "\n```" if lines else head


def counted(verb, suites):
    noun = "suite" if len(suites) == 1 else "suites"
    return f"{verb} {len(suites)} {noun}"


# The reader of `reuse_text`, and of the section saying it was not checked.
_REUSED = re.compile(r"^cache: reused \d+ suites?\n\n```\n(.*?)\n```$", re.M | re.S)
_UNCHECKED = re.compile(r"^cache: not checked: (.*)$", re.M)


def not_checked(part, why):
    return f"{part}: not checked: {why}"


def reuse_text(suites):
    """The `cache:` section naming `suites`."""
    return fenced(f"cache: {counted('reused', suites)}", suites)


def reuse_in(body):
    """`(suites, None)` from a comment's `cache:` section, none for a comment
    without one, or `([], why)` when it says it was not checked."""
    unread = _UNCHECKED.search(body)
    if unread:
        return [], unread.group(1)
    found = _REUSED.search(body)
    return [x.strip() for x in found.group(1).splitlines()] if found else [], None


def reused_section(root, state_path):
    path = runs_log(root)
    if path is None or not path.is_file():
        return None

    try:
        with Path(state_path).open() as f:
            since = json.load(f)["runs_log_at"]
        head = shellcmd.git(["rev-parse", "HEAD"], cwd=root).stdout.strip()
        with path.open("rb") as f:
            f.seek(since)
            added = f.read().decode(errors="replace").splitlines()
    except (OSError, ValueError, KeyError, TypeError, shellcmd.CmdError) as exc:
        return not_checked(
            "cache",
            f"the run's record could not be looked for ({type(exc).__name__})",
        )
    rows = []
    for line in added:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("sha") == head:
            rows.append(row)
    if not rows:
        return not_checked("cache", f"no `seam-runs.jsonl` record for {head}")
    lists = [r["reused"] for r in rows if "reused" in r]
    if not lists:
        return None
    if not all(
        isinstance(x, list) and all(isinstance(a, str) for a in x) for x in lists
    ):
        return not_checked("cache", "a record's `reused` is not a list of addresses")
    return reuse_text(list(dict.fromkeys(a for x in lists for a in x)))


def record(state_path):
    """The `selector:` part of one merge's comment: the listing the narrowed
    run selected."""

    def unchecked(why):
        return not_checked("selector", why)

    try:
        with Path(state_path).open() as f:
            state = json.load(f)
    except FileNotFoundError:
        return unchecked("no listing record (the narrowed listing step did not run)")
    except (OSError, ValueError) as exc:
        return unchecked(
            f"the listing record could not be read ({' '.join(str(exc).split())[:100]})"
        )
    try:
        listing = list(state["listing"])
    except (KeyError, TypeError):
        return unchecked("the listing record has no listing")
    if state.get("error"):
        return unchecked(state["error"])
    if state.get("status") != 0:
        return unchecked(f"`{state.get('command')}` exited {state.get('status')}")
    if not listing:
        return unchecked(f"`{state.get('command')}` printed nothing")
    return fenced(
        f"selector: {counted('listed', listing)} from `{state['command']}`", listing
    )


def comment_body(root, state_path):
    """The whole comment for the run made in `root` since `list` wrote `state_path`."""
    reused = reused_section(root, state_path)
    return record(state_path) + (f"\n\n{reused}" if reused else "")


def listing_file(name):
    """`name`'s place in this worktree's private git directory: the listing
    state, and the comment of the green run at a sha. Never in the work tree."""
    where = ["rev-parse", "--path-format=absolute", "--git-path", f"selector-{name}"]
    return Path(shellcmd.git(where).stdout.strip())


def post(pr, repo, body, tracker=None):
    """`None` when posted, else why not: said, never raised. `tracker` is the issue module's
    adapter for `repo`, the `gh` one unless a test passes the in-memory one."""
    try:
        (tracker or issue_tracker.GhTracker(repo)).comment(pr, body)
    except tracker_core.TrackerError as exc:
        # The error reads `<command>: <why>` and the command carries the whole body: the tail is the reason.
        return " ".join(str(exc).split())[-150:]
    return None
