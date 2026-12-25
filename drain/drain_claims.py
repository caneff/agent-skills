"""`drain`'s claims: anchors, handed-over tickets and resume of claimed work. The contract:
`drain/CONTRACT.md`.
"""

import contextlib
import fcntl
import os
import re
import sys
import time
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_dispatch
import drain_errors
import drain_shell
import drain_spec
import frontier
import runfile
from scratch_run import one_line


def branch_of(n, kind):
    """The branch and workspace name `implement-dispatch` gives an anchor."""
    return f"{'spec' if kind == drain_config.SPEC else 'implement'}-{n}"


def workspace_of(ctx, branch):
    return str(Path(ctx.root, ".claude", "worktrees", branch))


def workspace_path(ctx, n, kind):
    return workspace_of(ctx, branch_of(n, kind))


def _run_of(ctx, n):
    """`(run id, run)` of anchor `n`'s run file in this checkout, or `None` when
    it does not exist or is another repo's (never this repo's worker). A run
    file that exists and cannot be read raises `RunFileError`."""
    run_id = drain_dispatch.run_id(ctx, n)
    if not Path(runfile.path(run_id, runfile.env_root())).exists():
        return None
    run = runfile.load(run_id, runfile.env_root())
    return (run_id, run) if run.get("repo") == os.path.realpath(ctx.root) else None


def other_backend_clump(ctx, branch):
    """`(owner_backend, clump)` when `branch`'s unsettled subagent clump in this checkout
    belongs to another backend, else `None`. A run file that cannot be read raises
    `RunFileError`."""
    found = re.fullmatch(r"implement-(\d+)", branch)
    n = int(found[1]) if found else None
    loaded = _run_of(ctx, n) if found else None
    if not loaded:
        return None
    _, run = loaded
    here = drain_config.backend_of(ctx)
    for entry in run["clumps"]:
        if (
            entry["kind"] == runfile.SUBAGENT
            and not runfile.settled(entry)
            and n in entry["tickets"]
        ):
            owner = entry.get("backend", drain_config.CLAUDE)
            return (owner, entry) if owner != here else None
    return None


def subagent_clump(ctx, branch):
    """`(run id, clump)` of the plain bundle whose branch is `branch`
    (`implement-<anchor>`): its worker's clump in run `drain-<repo>-<anchor>`, which
    names the subagent's agent id and its isolation worktree
    (`.claude/worktrees/agent-<id>`, not `implement-<anchor>`; spec #2583). A spec's finish
    worker is one too, on `spec-<n>`.
    None when the branch is no bundle's or its run file has no clump. A
    run file that exists and cannot be read raises `RunFileError`: it is never
    read as no worker."""
    found = re.fullmatch(r"(?:implement|spec)-(\d+)", branch)
    n = int(found[1]) if found else None
    loaded = _run_of(ctx, n) if found else None
    if not loaded:
        return None
    run_id, run = loaded
    for entry in run["clumps"]:
        if entry["kind"] == runfile.SUBAGENT and n in entry["tickets"]:
            return run_id, entry
    return None


def kept_workspace(ctx, n, kind):
    """The workspace drain keeps for anchor `n`, or None: `implement-<n>` (or
    `spec-<n>`) when it is a directory, else the isolation worktree of the
    plain bundle's unsettled subagent clump when that is one. A run file that
    cannot be read keeps the ticket, named by its run file: an unread one is
    never read as no workspace."""
    branch = branch_of(n, kind)
    if Path(workspace_of(ctx, branch)).is_dir():
        return workspace_of(ctx, branch)
    try:
        found = subagent_clump(ctx, branch)
    except runfile.RunFileError as exc:
        return f"(run file unreadable: {one_line(exc, 100)})"
    if found and not runfile.settled(found[1]) and Path(found[1]["workspace"]).is_dir():
        return found[1]["workspace"]
    return None


def anchors(ctx, queue):
    """The queue's tickets that may anchor a bundle: those with no kept
    workspace (`kept_workspace`). A ticket drain handed to Chris keeps its
    workspace, and `implement-dispatch` refuses to start where one exists, so a
    re-readied one would stop every later drain at it."""
    return [t for t in queue if kept_workspace(ctx, t[0], t[2]) is None]


def marks(view):
    """Drain's anchor, withdrawal and hand-over notes on issue view `view`, oldest first."""
    notes = (
        drain_config.ANCHOR_NOTE,
        drain_config.WITHDRAWN_NOTE,
        drain_config.HANDED_NOTE,
    )
    return [c["body"] for c in view["comments"] if c["body"].startswith(notes)]


def last_mark(view):
    """The latest of `marks`, else `""`."""
    return (marks(view) or [""])[-1]


def handed_over(ctx, n):
    """Whether drain's latest note on ticket `n` is its hand-over, not counting an anchor whose
    dispatch claimed nothing (#3210): the ticket was relabelled after it."""
    standing = []
    for note in marks(drain_shell.issue_view(ctx, n, "comments")):
        if note.startswith(drain_config.WITHDRAWN_NOTE):
            if standing and standing[-1].startswith(drain_config.ANCHOR_NOTE):
                standing.pop()
        else:
            standing.append(note)
    return bool(standing) and standing[-1].startswith(drain_config.HANDED_NOTE)


def free_attempt(ctx, n):
    """`attempt-<n>-<k>` for the lowest `k` with no such branch and no such workspace."""
    k = 1
    while True:
        name = f"attempt-{n}-{k}"
        taken = drain_shell.git(
            ["rev-parse", "--verify", "--quiet", f"refs/heads/{name}"],
            cwd=ctx.root,
            ok=(0, 1),
        )
        if not taken and not Path(workspace_of(ctx, name)).exists():
            return name
        k += 1


_KEPT_SAID = set()  # tickets whose `kept:` line is out, so a re-read says nothing twice


def say_kept(n, why):
    if n not in _KEPT_SAID:
        _KEPT_SAID.add(n)
        drain_shell.say(f"kept: #{n} {why}")


def pr_kept_for(ctx, branch):
    """`(pr, why)`: the open PR of `branch` and why its ticket is kept for it, else
    `(None, None)`. A read that fails is `ReadFailed`, never no PR."""
    try:
        pr = drain_shell.open_pr(ctx, branch)
    except drain_errors.DrainError as exc:
        raise drain_errors.ReadFailed(
            f"{branch}'s open PR could not be checked: {one_line(exc, 150)}"
        ) from exc
    if not pr:
        return None, None
    url = pr.get("url", "no url")
    return pr, f"{branch} has an open PR ({url}) and stays: merge or close it first"


def kept_for_pr(ctx, n, kind):
    """Why ticket `n` is not started, or `None`: its branch, here or only on origin, has an open
    PR, whatever its notes say (#3210)."""
    _, why = pr_kept_for(ctx, branch_of(n, kind))
    if why:
        say_kept(n, why)
    return why


def landable(ctx, issue, labels):
    """Whether the open PR of a handed-over, readied ticket is one `drain_landing` lands: a plain
    ticket's, not a spec's finish or a slice's (#2632). A failed read raises `DrainError`."""
    return frontier.SPEC_LABEL not in labels and not drain_spec.is_slice(ctx, issue)


def release_handed(ctx, listing):
    """Move aside the kept workspace and branch of each ready ticket drain handed to Chris and
    Chris relabelled `ready-for-agent`, so the next build starts fresh (#2317):
    `implement-dispatch` refuses to start where either exists, and a removed workspace leaves
    its branch behind. The branch is renamed `attempt-<n>-<k>` and the workspace, when there is
    one, moved with it. A ticket whose branch has an open PR is not moved: its build exists. A
    handed-over plain ticket's is landed (`drain_landing`); any other, whatever its notes say,
    gets a `kept:` line naming the PR. A move that fails is rolled back and said, and the ticket
    stays kept. `listing` is `read_queue`'s one READY read, so the move adds none."""
    for issue in listing:
        n, labels = issue["number"], drain_shell.labels_of(issue)
        if (
            issue.get("pull_request")
            or drain_config.HUMAN in labels
            or drain_config.CLAIMED in labels
        ):
            continue
        branch = branch_of(
            n,
            drain_config.SPEC if frontier.SPEC_LABEL in labels else drain_config.TICKET,
        )
        kept = workspace_of(ctx, branch)
        has_workspace = Path(kept).is_dir()
        try:  # a plain bundle's subagent worktree is locked: it stays, its clump is closed
            worker = None if has_workspace else subagent_clump(ctx, branch)
        except runfile.RunFileError as exc:
            drain_shell.say(f"not moved aside: #{n} {branch} ({one_line(exc, 200)})")
            continue
        if worker and runfile.settled(worker[1]):
            worker = None
        try:
            has_branch = bool(
                drain_shell.git(
                    ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
                    cwd=ctx.root,
                    ok=(0, 1),
                )
            )
        except (
            drain_errors.DrainError
        ):  # no readable repo: nothing to move, and the dispatch says why
            has_branch = False
        if not (has_workspace or has_branch or worker):
            continue
        handed = handed_over(ctx, n)
        try:  # a read that fails is never read as no PR: a rebuild goes over it
            pr, why = pr_kept_for(ctx, branch)
            lands = bool(pr) and handed and landable(ctx, issue, labels)
        except (drain_errors.ReadFailed, drain_errors.DrainError) as exc:
            say_kept(n, one_line(exc, 200))
            continue
        if pr:
            if not lands:
                say_kept(n, why)
            continue
        if not handed:
            continue
        attempt = free_attempt(ctx, n)
        try:
            if has_branch:
                drain_shell.git(["branch", "-m", branch, attempt], cwd=ctx.root)
            if has_workspace:
                try:
                    drain_shell.git(
                        ["worktree", "move", kept, workspace_of(ctx, attempt)],
                        cwd=ctx.root,
                    )
                except drain_errors.DrainError:
                    if has_branch:  # the branch goes back, so nothing is half moved
                        drain_shell.git(["branch", "-m", attempt, branch], cwd=ctx.root)
                    raise
            if worker:
                runfile.close(
                    worker[0],
                    worker[1]["tickets"][0],
                    f"handed to Chris, then readied again: its worktree "
                    f"{worker[1]['workspace']} stays on {attempt}",
                    runfile.env_root(),
                )
        except (drain_errors.DrainError, runfile.RunFileError) as exc:
            drain_shell.say(f"not moved aside: #{n} {branch} ({one_line(exc, 200)})")
            continue
        drain_shell.say(
            f"moved aside: #{n} {'workspace and ' if has_workspace else ''}branch "
            f"{branch} -> {attempt} (handed to Chris, then readied again: a fresh build)"
        )


def refuse_behind(want, behind):
    """Refuse `--anchor` on a spec `order_by_upstream_specs` placed behind another: it anchors
    only after that spec (#2166), and `put_first` would move it ahead (#2301)."""
    if want in behind:
        up = ", ".join(f"#{u}" for u in behind[want])
        raise drain_errors.DrainError(
            f"--anchor #{want} waits on spec {up} (its blocked slices wait on slices merged "
            f"there and not on main): anchor {up} first"
        )


def put_first(queue, want):
    """`queue` with ticket `want` first; refused when it is not in it. The
    queue is the unblocked ready tickets, so `want` is open, ready and unblocked
    exactly when it is there."""
    chosen = [t for t in queue if t[0] == want]
    if not chosen:
        raise drain_errors.DrainError(
            f"--anchor #{want} is not an open, ready, unblocked ticket without a kept workspace"
        )
    return chosen + [t for t in queue if t[0] != want]


@contextlib.contextmanager
def claim_lock(ctx):
    """The lock `implement-dispatch` holds around its own claims, so a spec
    run dispatching at the same moment cannot claim the same ticket."""
    path = Path(
        "~/.implement-dispatch-claim-" + ctx.repo.replace("/", "__") + ".lock"
    ).expanduser()
    with path.open("a") as lock:
        for _ in range(
            90
        ):  # past `implement-dispatch`'s own retried reads under its lock (#2133)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(1)
        else:
            raise drain_errors.DrainStop(f"could not get {path} in 90s")
        yield


_ANCHOR_NOTE = re.compile(
    re.escape(drain_config.ANCHOR_NOTE) + r" (implement|spec)-(\d+)"
)


def anchor_kind(note, n):
    """`SPEC` or `TICKET` for the issue `n`'s own anchor note, `None` for a note
    that is not exactly what `note_anchor` writes: an unreadable note is never
    resumed as a ticket by default."""
    m = _ANCHOR_NOTE.fullmatch(
        note.strip().removesuffix(drain_config.STATUS_MARKER).strip()
    )
    return (
        {"implement": drain_config.TICKET, "spec": drain_config.SPEC}[m.group(1)]
        if m and int(m.group(2)) == n
        else None
    )


def note_anchor(ctx, anchor, kind):
    """True when the anchor is still ready and drain left its `drain anchor:`
    note, False when another claim took it since the pick (read again under the
    lock, as `implement-dispatch` does). The claim itself is `implement-dispatch`'s
    and comes after: the note first, so a kill between the two leaves a ready
    ticket with a stray note, which the next pick simply notes again, where the
    other order leaves an in-progress ticket no rerun resumes."""
    with claim_lock(ctx):
        view = drain_shell.issue_view(ctx, anchor, "state,labels")
        if (
            view["state"].lower() != "open"
            or drain_config.READY not in drain_shell.labels_of(view)
            or drain_config.CLAIMED in drain_shell.labels_of(view)
        ):
            return False
        note = drain_config.status(
            f"{drain_config.ANCHOR_NOTE} {branch_of(anchor, kind)}"
        )
        drain_shell.asked(ctx.tracker.comment, anchor, note)
    return True


def withdraw_anchor(ctx, anchor, refused=False):
    """Say the anchor's note is no claim of drain's, when its dispatch claimed nothing: a hand
    dispatch that claims the ticket later would else read as drain's to resume (#2301). A ticket
    the dispatch did claim keeps its note; after a `refused` one, a claim is another session's.
    The claim is read under the lock `implement-dispatch` claims under. A note that cannot be
    posted is said, never a reason to fail the bundle: the dispatch's own outcome is the one
    reported. A drain killed before it gets here leaves the note `note_anchor` documents."""
    try:
        with claim_lock(ctx):
            if refused or drain_config.CLAIMED not in drain_shell.labels_of(
                drain_shell.issue_view(ctx, anchor, "labels")
            ):
                note = drain_config.status(
                    f"{drain_config.WITHDRAWN_NOTE} its dispatch claimed nothing"
                )
                drain_shell.asked(ctx.tracker.comment, anchor, note)
    except drain_errors.DrainError as exc:
        drain_shell.say(
            f"warning: #{anchor}'s drain anchor note was not withdrawn ({one_line(exc, 150)}); "
            "a hand dispatch of it would be taken over by the next drain"
        )


def claimed_issues(ctx):
    """The open in-progress tickets, lowest first, with pull requests and human-held tickets
    dropped."""
    claimed = drain_shell.asked(ctx.tracker.claimed)
    return sorted(
        (
            i
            for i in claimed
            if not i.get("pull_request")
            and drain_config.HUMAN not in drain_shell.labels_of(i)
        ),
        key=lambda i: i["number"],
    )


def resumable(ctx, ended):
    """`(taken, mixed)`: `taken` is `(number, kind)` of the lowest open in-progress
    ticket or spec whose latest drain comment is its anchor note, or `None`. A worker
    `implement-dispatch` started has none, a ticket drain handed to Chris
    ends in `HANDED_NOTE`, and an anchor whose dispatch claimed nothing ends in
    `WITHDRAWN_NOTE`, so none of them is taken.
    When a ticket's `drain-<repo>-<anchor>` clump belongs to another backend, it is
    resumed only when its PR is already open; otherwise (or when its run file
    cannot be read) it is passed over, and `mixed` maps it to why (the caller
    keeps that so it is announced once). A slice is never returned: its spec is, and
    `drain_spec.next_bundle` resumes the slice (a landed one is still in progress).
    The open list can still carry a ticket just closed, so each candidate's
    state and labels are read again, and an anchor in `ended` (taken up by
    this drain and not since released as deferred) is never taken twice."""
    mixed_tickets = {}
    for issue in claimed_issues(ctx):
        if issue["number"] in ended:
            continue
        view = drain_shell.issue_view(ctx, issue["number"], "state,labels,comments")
        if view[
            "state"
        ].lower() != "open" or drain_config.CLAIMED not in drain_shell.labels_of(view):
            continue
        kind = anchor_kind(last_mark(view), issue["number"])
        if not kind:
            continue
        if (
            kind == drain_config.SPEC
            and drain_config.backend_of(ctx) == drain_config.AGY
        ):
            continue
        if kind == drain_config.TICKET:
            if drain_spec.is_slice(ctx, issue):
                continue
            branch = branch_of(issue["number"], kind)
            try:
                mixed = other_backend_clump(ctx, branch)
            except runfile.RunFileError as exc:
                reason = f"run file unreadable ({one_line(exc, 150)})"
                drain_shell.say(f"passed over: #{issue['number']} {reason}")
                mixed_tickets[issue["number"]] = reason
                continue
            if mixed and not drain_shell.open_pr(ctx, branch):
                reason = f"in-progress under --backend {mixed[0]} with no open PR"
                drain_shell.say(f"passed over: #{issue['number']} {reason}")
                mixed_tickets[issue["number"]] = reason
                continue
        return (issue["number"], kind), mixed_tickets
    return None, mixed_tickets


def bundle_notes(ctx, anchor):
    """The `drain bundle:` comments posted after the anchor's latest `drain anchor:` one. A
    spec has one from the moment its finish worker is handed over, so an empty list is a
    finish not started."""
    comments = drain_shell.issue_view(ctx, anchor, "comments")["comments"]
    start = max(
        (
            i
            for i, c in enumerate(comments)
            if c["body"].startswith(drain_config.ANCHOR_NOTE)
        ),
        default=-1,
    )
    return [
        c["body"]
        for c in comments[start + 1 :]
        if c["body"].strip().startswith(drain_config.BUNDLE_NOTE)
    ]


def noted(ctx, anchor):
    """The numbers in `drain bundle:` comments posted after the anchor's latest
    claim: what the agent says it took. Digits are read with `findall`, so a
    note that wraps lines or ends in punctuation still parses; the
    `(of <k> candidates)` count is cut first, since it is not a ticket."""
    return {
        int(x)
        for note in bundle_notes(ctx, anchor)
        for x in re.findall(r"\d+", drain_config.CANDIDATES.sub("", note))
    } - {anchor}


def bundle_of(ctx, anchor):
    """The anchor plus the tickets it is still holding: those the agent named, each read
    live, so a closed, human-held or unclaimed one is not the bundle's. A ticket the PR closes
    and no `drain bundle:` note names is never drain's to relabel (#2301): a spec whose finish
    failed is handed over alone, its landed slices left as they are."""
    held = []
    for n in sorted(noted(ctx, anchor)):
        view = drain_shell.issue_view(ctx, n, "state,labels")
        if (
            view["state"].lower() == "open"
            and drain_config.CLAIMED in drain_shell.labels_of(view)
            and drain_config.HUMAN not in drain_shell.labels_of(view)
        ):
            held.append(n)
    return [anchor, *held]
