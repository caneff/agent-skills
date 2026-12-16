"""What `dispatch` reads and prints: the clump files, the run file, each live
workspace's diff, and the dispatch lines. Why: `references/loop.md`.
"""

import json
import os
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runfile
from holds import LoopError, key_of, owned, paths
from seat_box import INTEGRATION_BRANCH, git, origin_default


def read_clumps(path, live=False, closure=True):
    """A clump list from a JSON file — `closure.py --json`'s output, each
    entry with the `workspace` an in-flight one sits in.

    `live=True` for the in-flight list, whose entries are also named in
    every held-clump line and so must carry a `workspace`. `closure=False`
    for the sweep's list, which is the run file's own entries: the sweep asks
    about panes and not about files, and a run file holds no closure.

    Validated field by field, as `runfile.py` validates its own state: a
    hand-built or half-written file is the normal case here, and it reaches
    this reader while a controller is recovering, which needs the reason and
    not a stack.
    """
    try:
        with Path(path).open() as fh:
            clumps = json.load(fh)
    except (OSError, ValueError) as exc:
        raise LoopError(f"could not read {path}: {exc}") from exc
    if not isinstance(clumps, list):
        raise LoopError(f"{path} is not a list of clumps")
    for entry in clumps:
        if not isinstance(entry, dict):
            raise LoopError(f"{path} holds something that is not a clump: {entry!r}")
        tickets = entry.get("tickets")
        if (
            not isinstance(tickets, list)
            or not tickets
            or not all(
                isinstance(n, int) and not isinstance(n, bool) and n > 0
                for n in tickets
            )
        ):
            raise LoopError(f"{path}: not a clump's ticket list: {tickets!r}")
        if (live and not isinstance(entry.get("workspace"), str)) or (
            live and not entry.get("workspace", "").strip()
        ):
            raise LoopError(
                f"{path}: clump #{min(tickets)} names no workspace, and an "
                "in-flight clump is reported by the workspace holding it"
            )
        if closure:
            paths(entry)
    return clumps


def without_claimed(candidates, run):
    """`(kept, landed, in_flight)`: the candidates the run has not claimed,
    then the lowest tickets of the ones skipped, each list in the candidates'
    order. The candidates file is the frozen set and the run file is the
    progress, so a finished clump is not offered again (#1313). `landed` is
    the candidates sharing any ticket with a clump landed or closed;
    `in_flight` is those sharing one with an unsettled clump, which has a
    worker already (#2623)."""
    done, live = set(), set()
    for entry in run["clumps"]:
        (done if runfile.settled(entry) else live).update(entry["tickets"])
    kept, landed, in_flight = [], [], []
    for candidate in candidates:
        if done.intersection(candidate["tickets"]):
            landed.append(key_of(candidate))
        elif live.intersection(candidate["tickets"]):
            in_flight.append(key_of(candidate))
        else:
            kept.append(candidate)
    return kept, landed, in_flight


def load_run(run_id, root=None):
    """The run file for `run_id`, its refusal as a `LoopError`."""
    try:
        return runfile.load(run_id, root)
    except runfile.RunFileError as exc:
        raise LoopError(str(exc)) from exc


def slice_base(run):
    """`origin/spec-<p>` when the checkout's branch is a slice, one whose
    dispatch recorded `branch.<name>.base` as `spec-<p>`; else None. The
    branch already holds every slice landed on `spec-<p>`, so those files are
    not its own. A recorded base that is not a `spec-<n>` branch is no slice,
    as `implement/fix_check.py` reads it. A detached HEAD has no branch to
    record one on. A slice whose `origin/spec-<p>` is gone is refused: the
    over-held diff it would fall back to is what this removes."""
    branch = run(["branch", "--show-current"]).strip()
    if not branch:
        return None
    # `--default ""` makes an unset key an empty answer, so a git failure
    # stays an error instead of reading as "no recorded base".
    recorded = run(
        ["config", "--default", "", "--get", f"branch.{branch}.base"]
    ).strip()
    if not INTEGRATION_BRANCH.fullmatch(recorded):
        return None
    base = f"origin/{recorded}"
    try:
        run(["rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"])
    except LoopError:
        raise LoopError(
            f"branch.{branch}.base records {recorded}, but {base} is gone: "
            "its spec has ended or the ref was never fetched, so this "
            "slice's diff has no base"
        ) from None
    return base


def workspace_diff(workspace):
    """The files a workspace's branch really changes against its origin's
    default branch: `git diff --name-only origin/<default>...HEAD` run inside
    it, plus its uncommitted and untracked files. A slice branch is diffed
    against `origin/spec-<p>` instead (`slice_base`). Refuses when git cannot
    answer — a workspace whose diff could not be read is not one that changed
    nothing.
    """

    def in_workspace(args):
        try:
            return git(args, cwd=workspace, timeout=30)
        except LoopError as exc:
            raise LoopError(f"could not read {workspace}'s diff: {exc}") from None

    # A workspace path whose `.git` is gone resolves to the checkout around it
    # (workspaces sit under the primary's `.claude/worktrees/`), whose diff is
    # empty on the default branch — an absent workspace read as no change.
    top = in_workspace(["rev-parse", "--show-toplevel"]).strip()
    if os.path.realpath(top) != os.path.realpath(workspace):
        raise LoopError(
            f"{workspace} is not a checkout root (git resolves it "
            f"to {top}), so its diff is not its own"
        )
    base = slice_base(in_workspace) or origin_default(workspace)
    # NUL-separated, as `closure.py` reads `git ls-files`: the default output
    # C-quotes a non-ASCII name, which then matches no raw path. Committed
    # history, then what the worker has edited but not committed, then what it
    # has created but not added: all three are files it has reached.
    names = []
    for args in (
        ["diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD"],
        ["diff", "--name-only", "-z", "--no-renames", "HEAD"],
        ["ls-files", "-z", "--others", "--exclude-standard"],
    ):
        names += [n for n in in_workspace(args).split("\0") if n]
    return list(dict.fromkeys(names))


def run_target(run):
    """`runfile.target_repo` with its refusal as a `LoopError`."""
    try:
        return runfile.target_repo(run)
    except runfile.RunFileError as exc:
        raise LoopError(str(exc)) from exc


def with_workspace_diffs(in_flight, diff=workspace_diff):
    """The in-flight clumps with each live workspace's real diff unioned into
    the files it owns. A closure resolved from the ticket's named files is
    frozen at what the controller wrote by hand; the worker's diff is what it
    actually reached, so the exclusion reads both. A landed or closed clump
    is skipped: its change is on the default branch, or there is none, and
    its workspace holds nothing.

    `diff(workspace) -> [path]`; its `LoopError` is re-raised naming the
    workspace. The clumps passed in are not mutated.
    """
    out = []
    for clump in in_flight:
        if runfile.settled(clump):
            out.append(clump)
            continue
        try:
            changed = diff(clump["workspace"])
        except LoopError as exc:
            raise LoopError(f"clump #{key_of(clump)}: {exc}") from exc
        key, files = owned(clump)
        out.append({**clump, key: sorted(files | set(changed))})
    return out


def with_run_jobs(in_flight, run):
    """The in-flight clumps with each `job`, and `closed`, read from the
    run file, matched by the clump's lowest ticket. `closure.py --json`
    carries neither, so the records `runfile.py job` and `runfile.py close`
    wrote are the only source; a clump the run file
    holds no record for is refused here by name, `runfile.py clump` being the
    fix — unless its tickets overlap a clump registered under another key,
    which `runfile.py clump` would refuse, so that refusal names the overlap
    instead; a registered clump with no `job` gets `None`, which
    `seat_box.job_cores` refuses naming `runfile.py job`. `run` is the loaded
    run file."""
    run_id = run["run_id"]
    entries = {min(entry["tickets"]): entry for entry in run["clumps"]}
    owner = {
        n: min(entry["tickets"]) for entry in run["clumps"] for n in entry["tickets"]
    }
    with_jobs = []
    for clump in in_flight:
        key = key_of(clump)
        if key not in entries:
            shared = sorted({owner[n] for n in clump["tickets"] if n in owner})
            if shared:
                # `runfile.py clump` would refuse these tickets as held.
                raise LoopError(
                    f"#{key} is live but overlaps registered clump(s) "
                    + ", ".join(f"#{k}" for k in shared)
                    + f" in run {run_id} under another key — the in-flight "
                    "list and the run file disagree on this clump's "
                    "tickets; fix the stale one before dispatching"
                )
            raise LoopError(
                f"#{key} is live but not registered in run "
                f"{run_id} — register it with `runfile.py clump` "
                "before dispatching, which records the job as `none`; "
                "`runfile.py job` alone fails on an unregistered clump"
            )
        entry = entries[key]
        with_jobs.append({**clump, "job": entry["job"], "closed": entry["closed"]})
    return with_jobs


def dispatch_command(clump, run_id, repo):
    """The `implement-dispatch` argv for one pick."""
    command = ["implement-dispatch", *(str(n) for n in clump["tickets"])]
    # Several numbers are one clump only when the caller says so (#1701).
    if len(clump["tickets"]) > 1:
        command.append("--clump")
    return command + ["--run", run_id, "--repo", repo]


def render_dispatch(picked, notes, run_id, repo):
    """One `dispatch` line per pick and the `implement-dispatch` command
    under it — carrying `--run <run-id>`, so
    the flag a run owes every plain dispatch (`implement-spec/SKILL.md` § The
    loop step 8) is in the line the controller runs rather than in prose, and
    `--repo <checkout>`, the run's recorded target: `implement-dispatch`
    resolves issue numbers against a checkout, and the controller's cwd may be
    another repo's (#1190). `notes` are the `held` lines and the `overlap`
    lines of clumps dispatched past an overlap."""
    lines = []
    for c in picked:
        lines.append(
            f"dispatch  #{key_of(c)}  " + ",".join(f"#{n}" for n in c["tickets"])
        )
        lines.append(
            "command   " + shlex.join(dispatch_command(c, run_id, repo))
        )
    for entry in notes:
        # `same_tick` names the other candidate this tick picked ahead of it;
        # otherwise the holder is a live workspace.
        where = "this tick" if entry.get("same_tick") else f"in {entry['workspace']}"
        if entry.get("dispatched"):
            lines.append(
                f"overlap   #{key_of(entry['clump'])}  dispatched past "
                f"#{entry['holder']} {where}  over {', '.join(entry['over'])}: "
                "the later lander merges the integration branch"
            )
            continue
        lines.append(
            f"held      #{key_of(entry['clump'])}  by #{entry['holder']} "
            f"{where}  over {', '.join(entry['over'])}: {entry['reason']}"
        )
    return "\n".join(lines) or "nothing to dispatch"
