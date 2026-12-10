#!/usr/bin/env python3
"""The run loop's mechanical steps, so the prose in `implement-spec/SKILL.md`
§ The loop has a reader behind it instead of a rule a controller applies from
memory:

    python3 implement-spec/loop.py seat
    python3 implement-spec/loop.py box [--processes <n>] --committed-gb <g>
    python3 implement-spec/loop.py sweep --run <run-id> | --workers <clumps.json>

The judgment steps stay in the skill. What lives here is what a run got wrong
by hand: which clumps are dispatchable once the live workspaces are excluded,
whether a landing was a hub landing, whether the box has room for one more
worker, which live slots still have a pane behind them, how many free slots a
declared parallel job leaves, and which live workers a resumed controller owes
a message. The counting and the herdr probe behind `box`, `dispatch` and
`sweep` live in `agents.py`.

Why each rule reads the way it does: `references/loop.md`.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import agents
import closure as closure_mod
import runfile
import shellcmd


class LoopError(Exception):
    """The loop cannot proceed as asked. One stderr line, never a traceback:
    a controller needs the reason it is refused, not a stack."""


def origin_default(repo="."):
    """`origin/<default>`, as the checkout at `repo` records it — never
    assumed to be `main`."""
    try:
        return shellcmd.default_branch(repo)
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None


INTEGRATION_BRANCH = re.compile(r"spec-[0-9]+")


def seat(run, default=origin_default):
    """The branch the controller is sitting on, or a refusal saying why this
    seat is not a controller's.

    `run(args) -> stdout` is `git` with the arguments given; `default()` reads
    `origin/<default>`. Three refusals:
    a linked worktree, a detached HEAD, and any branch other than this
    checkout's default. One linked worktree is accepted, and the answer says
    so: a `spec-<n>` branch (#1312). Why each, why that one, and why the
    checkout need not hold the target repo: `references/loop.md`.
    """
    git_dir = os.path.realpath(run(["rev-parse", "--absolute-git-dir"]).strip())
    common = run(["rev-parse", "--git-common-dir"]).strip()
    # `--git-common-dir` answers relative to the cwd in an older git, so it is
    # resolved rather than compared as text.
    common = os.path.realpath(common)
    branch = run(["branch", "--show-current"]).strip()
    if git_dir != common:
        if INTEGRATION_BRANCH.fullmatch(branch):
            return f"{branch} (a spec run's linked worktree: a controller's seat)"
        raise LoopError(
            f"this is a linked worktree ({git_dir}) — inside one, /implement "
            "reads the session as a worker, not a controller. Run the loop "
            "from a primary checkout's default branch."
        )
    if not branch:
        raise LoopError(
            "detached HEAD — neither a controller's seat nor a worker's. "
            "Check out the default branch."
        )
    default = default()
    default = default.split("/", 1)[1] if "/" in default else default
    if branch != default:
        raise LoopError(
            f"on {branch}, not this checkout's default branch ({default}) — "
            "a controller runs from the default branch."
        )
    return branch


def owned(clump):
    """`(key, files)`: the field a clump's files are read from — its resolved
    closure where there is one, its named files where there is not — and the
    set it holds. `closure.py` emits `closure` only in the two modes that
    resolved one — in subtree mode there is no closure, and the exclusion
    below still has to read something.

    A value that is not a non-empty list of non-empty strings is refused
    rather than read: `set("shared.py")` is a set of six letters, which
    intersects no real path set, so a malformed closure would read as a clump
    colliding with nobody and put a second worker in a file a live workspace
    holds. Fails closed, as `closure.py` does one layer down (#891).
    """
    for key in ("closure", "files"):
        value = clump.get(key)
        if value is None:
            continue
        if (
            not isinstance(value, list)
            or not value
            or not all(isinstance(p, str) and p.strip() for p in value)
        ):
            raise LoopError(
                f"clump #{key_of(clump)}: {key} is not a list of paths: {value!r}"
            )
        return key, set(value)
    raise LoopError(f"clump #{key_of(clump)} names no files")


def paths(clump):
    """The files a clump owns; `owned` says where they are read from."""
    return owned(clump)[1]


def check_declared(clump):
    """Raises `LoopError` when a clump's files cannot be read (`owned`);
    returns nothing. For a caller that needs the refusal, not the files."""
    owned(clump)


def _contained(a, b):
    """The files of `b` that sit under a path `a` names as a directory: a
    ticket that lists `examples/hit-counts` holds the files beneath it. A
    path is read as a directory only when another path lies under it, so a
    file never contains anything."""
    return {q for p in paths(a) for q in paths(b) if q.startswith(p.rstrip("/") + "/")}


def overlap(a, b):
    """What holds one clump off a slot beside another: the files they share,
    and the files of one under a directory the other names. A shared parent
    directory holds nothing (#1695): disjoint files under one directory ran
    one slice at a time with the other slots idle. One rule for a live
    workspace and a same-tick pick: `references/loop.md` § The exclusion rule
    and what it costs."""
    return sorted(paths(a) & paths(b) | _contained(a, b) | _contained(b, a))


def key_of(clump):
    """The clump's lowest ticket — the number its branch and workspace are
    named for."""
    return min(clump["tickets"])


def waiver_for(clump, waivers):
    """The shared-file waiver covering this clump, or None. A clump is one
    worker over one set of files, so a waiver on any of its tickets covers
    it."""
    return next((waivers[n] for n in sorted(clump["tickets"]) if n in waivers), None)


def frontier(candidates, in_flight, waivers=None):
    """`(candidates, in_flight, waivers) -> {dispatchable, held, waived}`:
    which clumps may be dispatched right now, and which are held by a live
    workspace and by what.

    `candidates` are already open, labelled, unclaimed and unblocked — that
    is `frontier.py`'s answer, not this one's — and already clumped by
    `closure.py`. What this adds is the rule neither of those can see: a
    clump that `overlap`s a **live workspace's** closure is off the
    frontier, because dispatching it puts two workers in one file. Held
    clumps carry the workspace and what they overlap, so a controller can
    say which worker is holding what. A clump with a shared-file waiver
    (`waivers`, ticket to reason) is never held: its collisions go in
    `waived`, each with the reason.
    """
    waivers = waivers or {}
    dispatchable, held, waived = [], [], []
    for clump in sorted(candidates, key=key_of):
        # Before the inner loop, so a clump whose closure failed to resolve
        # is refused with nothing in flight too — where there is no live
        # workspace to compare it against and the refusal would otherwise
        # never fire.
        check_declared(clump)
        collisions = []
        for live in in_flight:
            over = overlap(clump, live)
            if over:
                collisions.append(
                    {
                        "clump": clump,
                        "workspace": live["workspace"],
                        "holder": key_of(live),
                        "over": over,
                    }
                )
        reason = waiver_for(clump, waivers)
        if collisions and reason is None:
            held.extend(collisions)
        else:
            dispatchable.append(clump)
            waived.extend({**entry, "waived": reason} for entry in collisions)
    return {"dispatchable": dispatchable, "held": held, "waived": waived}


def picks(state, free, waivers=None):
    """`(picked, held)`: the clumps to dispatch, taken from a frontier
    already read — widest closure first, ties broken by lowest ticket, every
    free slot at once — and every clump the same-tick guard skipped, each
    naming the earlier pick it `overlap`s. The walk goes past the free
    slots, so a clump beyond the cut that collides with a pick is held too;
    one that collides with nothing is in neither list. Sorted before the
    guard runs: why widest-first, and what it costs: `references/loop.md`.

    A caller reads the frontier once and passes it here, so the picks and
    what is holding the rest come from one read: two reads of one question
    can disagree while a worker lands between them.
    """
    if free <= 0:
        return [], []
    waivers = waivers or {}
    picked, held = [], []
    # The tie-break is this sort's own key, not borrowed from `frontier`'s
    # pre-sort: a `state` built by some other caller must not silently lose
    # it.
    widest_first = sorted(
        state["dispatchable"], key=lambda c: (-len(paths(c)), key_of(c))
    )
    for clump in widest_first:
        # A clump picked a moment ago is in flight by the time the next one
        # starts, so the same exclusion applies inside one tick. Candidates
        # that collide with each other are normally one clump already — this
        # is the guard for the case where they are not. Unlike a frontier
        # collision, there is no live workspace to name: the holder is
        # another candidate picked this same tick, so the held entry is
        # tagged `same_tick` explicitly rather than distinguished by which
        # keys it happens to carry.
        collisions = [
            {
                "clump": clump,
                "holder": key_of(earlier),
                "over": overlap(clump, earlier),
                "same_tick": True,
            }
            for earlier in picked
            if overlap(clump, earlier)
        ]
        reason = waiver_for(clump, waivers)
        if collisions and reason is None:
            held.append(collisions[0])
            continue
        # Past the free-slot cut the walk goes on so a collision with a pick
        # is still named; a clump that collides with nothing is only out
        # of slots, not held.
        if len(picked) < free:
            picked.append(clump)
            # Past a hold only once it is picked, from a live workspace or
            # an earlier pick: said, so no dispatch does it silently.
            held.extend(e for e in state.get("waived", []) if e["clump"] is clump)
            held.extend({**e, "waived": reason} for e in collisions)
    return picked, held


def hubs(clumps):
    """The files two or more of these clumps' closures share — the hub files
    a landing has to touch for the whole queue's closures to have moved.

    A file in one closure is not a hub however central it looks: nothing else
    in the queue closes over it, so a landing that touches it changes no
    other candidate's answer.
    """
    seen, shared = set(), set()
    for clump in clumps:
        for path in paths(clump):
            if path in seen:
                shared.add(path)
            seen.add(path)
    return shared


def hub_landing(landed_files, hub_files):
    """Whether this landing's diff touched a hub, which is the one trigger
    for a **full** re-exploration.

    Every other landing gets the one-hop re-resolution of the next clump's
    own closure instead. Why one trigger and not a schedule:
    `references/loop.md`.
    """
    return bool(set(landed_files) & set(hub_files))


def job_cores(key, record):
    """A live clump's outstanding parallel job, as cores to charge.

    `None` is not zero. A worker nobody recorded and a worker that declared it
    launched nothing read alike from here, and charging the first as the
    second is a dispatch into a box already at 25.8 load — so the absent
    record is refused by name, one layer under the skill's own rule that
    silence is not zero.
    """
    if record is None:
        raise LoopError(
            f"#{key} is live with no job record — record what that worker has "
            "out with `runfile.py job` (its cores, or --none) before "
            "dispatching, because silence is not zero"
        )
    if not isinstance(record, dict):
        raise LoopError(f"#{key}: not a job record: {record!r}")
    state, cores = record.get("state"), record.get("cores", 0)
    if state not in ("running", "none", "done"):
        raise LoopError(f"#{key}: not a job state: {state!r}")
    if isinstance(cores, bool) or not isinstance(cores, int) or cores < 0:
        raise LoopError(f"#{key}: not a core count: {cores!r}")
    if state != "running":
        return 0
    if cores < 1:
        raise LoopError(f"#{key}: a running job names at least one core")
    return cores


def core_room(free, in_flight):
    """The free slots a run really has, once every outstanding parallel job's
    declared cores are charged against them.

    A slot is one core's worth of machine until a worker says otherwise, so a
    worker that declares an 8-core job is holding eight slots' worth and the
    seven past its own come off the free ones. That is the bridge the trial
    had nothing for: the controller's budget was in slots, the contention was
    in cores, and a run with a free slot dispatched into a box already at
    25.8 load.

    Each declaration is read off the **clump's own** `job` record, which the
    run file holds, so it survives the restart that a declaration living in
    one dispatch's argv would not.
    """
    held = []
    charged = 0
    for clump in sorted(in_flight, key=key_of):
        key = key_of(clump)
        cores = job_cores(key, clump.get("job"))
        if cores > 1:
            charged += cores - 1
            held.append((key, cores))
    return {"room": max(0, free - charged), "held": held, "charged": charged}


def render_cores(state, free):
    """The declared jobs as a controller's status line carries them, or
    nothing to say when no worker declared one."""
    if not state["held"]:
        return ""
    jobs = ", ".join(f"#{key} declared {cores} cores" for key, cores in state["held"])
    return (
        f"cores: {jobs} — {state['charged']} of {free} free "
        f"{'slot' if free == 1 else 'slots'} held, room for "
        f"{state['room']}"
    )


def questions(clump, outstanding):
    """The worker questions still unanswered for this clump, checked before
    anything is ordered around them.

    A bare string is refused rather than iterated: `"is it ok?"` is ten
    characters, so it would read as ten outstanding questions and answer
    none of them — the same fail-closed rule `paths` applies one layer down.
    A question is one line, because each step prints as one.
    """
    if (
        isinstance(outstanding, str)
        or not isinstance(outstanding, (list, tuple))
        or not all(isinstance(q, str) and q.strip() for q in outstanding)
    ):
        raise LoopError(
            f"clump #{key_of(clump)}: not a list of outstanding worker "
            f"questions: {outstanding!r}"
        )
    for question in outstanding:
        if "\n" in question or "\r" in question:
            raise LoopError(
                f"clump #{key_of(clump)}: a question is one line, and this "
                f"one is not: {question!r}"
            )
    return list(outstanding)


def landing_steps(clump, outstanding=()):
    """A landing's tail, listed **answer**, **merge**, **cleanup**. Every
    answer lands before cleanup; the merge may come before or after it.

    Cleanup is the last act because cleanup is what closes the worker's
    pane. A controller once merged, ran `merge-cleanup`, and then sent the
    ruling its worker had asked for in good faith — to an agent that no
    longer existed. Answering before the *merge* is not the rule and would
    write the same bug in a new place: a question answered between merge
    and cleanup is answered, and one answered after cleanup is lost. Why,
    with the rest of the merge tail: `references/merge-tail.md`.
    """
    return [
        {"step": "answer", "agent": clump["agent"], "question": q}
        for q in questions(clump, outstanding)
    ] + [{"step": "merge"}, {"step": "cleanup"}]


def cleanup_ready(clump, outstanding=()):
    """True when nothing is owed this clump's worker, or the refusal naming
    what is — the gate immediately before `merge-cleanup`.

    It names the agent and the questions, not just the count: a controller
    that hits this refusal has to *send* the answers, and a refusal it has
    to go looking behind is a refusal it works around.
    """
    owed = questions(clump, outstanding)
    if owed:
        raise LoopError(
            f"clump #{key_of(clump)}: {clump['agent']} is still owed an "
            f"answer to "
            + "; ".join(repr(q) for q in owed)
            + " — cleanup closes its pane, so the answer goes first"
        )
    return True


# One deadline for the **whole** sweep, not one per probe. A per-probe bound
# composes: N hung panes would hold the controller inside one tool call for N
# timeouts, and a controller in a tool call hears no worker at all. So the
# worst case is this constant, whatever the wave size; a slot the deadline
# did not reach is read on the next wake, which costs nothing because the
# sweep only ever runs on a wake the controller already had.
SWEEP_BUDGET = 10.0


def sweep(clumps, get, budget=SWEEP_BUDGET, clock=time.monotonic, jobs=None):
    """One probe per live slot: which workers herdr still has a pane for, and
    what each of those panes is doing.

    `get(agent, timeout) -> decoded herdr answer` is the caller's probe —
    `herdr agent get <name>`, which the controller runs itself. **Bounded**
    twice over: at most one call per live, unsettled clump, no retry and no
    wait, and the whole sweep inside one `budget` seconds however many slots
    there are. Each probe is handed the budget that is **left**, and a slot
    the deadline did not reach is `unswept` — a slot nobody asked about, read
    on the next wake, which is a different fact from a pane that answered.
    It is the backstop under the wake, not a substitute for it, and it is
    never a timer: a controller inside a tool call hears no worker at all.

    A vanished pane — herdr has no agent by that name — is the one failure
    only this sweep can find, and it is reported as its own verdict rather
    than as an idle worker. What the sweep cannot see is the other shape: a
    pane that is present and busy looks `working` whatever it is busy with.
    A finished pane on a clump with no "PR up" on record (`pr_up`, the run
    file's) is `stalled`, a line that says read the pane — unless it is
    waiting on a job (#2088): `jobs(answer, timeout)` (`agents.live_jobs`)
    finds a live background shell under the worker's session, or the probe
    could not run and the clump's job record is `running`. The verdict is
    `waiting on a job`, naming it. A `running` record with a probe that
    found nothing is `stalled`, the record stale. Nothing about one
    clump ends the sweep: a probe that fails, and a clump the run file left
    with no agent name, are each that one worker's verdict, so a herdr that
    answers for two workers and not the third still tells the controller
    about two.
    """
    workers = [c for c in clumps if not runfile.settled(c)]
    started = clock()
    calls = 0
    read = []
    for clump in workers:
        agent = clump.get("agent")
        if not isinstance(agent, str) or not agent.strip():
            read.append(
                {
                    "agent": "-",
                    "tickets": clump["tickets"],
                    "workspace": clump.get("workspace", ""),
                    "verdict": "unnamed",
                    "detail": "the run file names no herdr agent for this "
                    "clump, and the sweep probes by name",
                }
            )
            continue
        left = budget - (clock() - started)
        if left <= 0:
            read.append(
                {
                    "agent": agent,
                    "tickets": clump["tickets"],
                    "workspace": clump.get("workspace", ""),
                    "verdict": "unswept",
                    "detail": f"the sweep's {budget:g}s deadline expired "
                    "before this slot — read on the next wake",
                }
            )
            continue
        calls += 1
        try:
            answer = get(agent, left)
        except Exception as exc:
            verdict, detail = "unreachable", str(exc)
        else:
            verdict, detail = agents.verdict(answer)
            # A finished turn with no "PR up" on record ended mid-lane, or on
            # a question the controller still owes: either way, read the pane
            # `idle` counts as well as `done`, since focusing a pane turns
            # one into the other. Only a PR number is on record: a
            # hand-built workers file can carry 0 or "x".
            pr = clump.get("pr_up")
            on_record = isinstance(pr, int) and not isinstance(pr, bool) and pr > 0
            if verdict in ("done", "idle") and not on_record:
                waiting, note = agents.running_job(
                    clump, answer, jobs, max(budget - (clock() - started), 0.1)
                )
                if waiting:
                    verdict, detail = "waiting on a job", waiting
                else:
                    verdict, detail = (
                        "stalled",
                        (
                            f"{verdict} with no PR up; read the pane (a worker "
                            "waiting on your answer reads the same)" + note
                        ),
                    )
        read.append(
            {
                "agent": agent,
                "tickets": clump["tickets"],
                "workspace": clump.get("workspace", ""),
                "verdict": verdict,
                "detail": detail,
            }
        )
    return {
        "calls": calls,
        "workers": read,
        "vanished": [w for w in read if w["verdict"] == "vanished"],
    }


def render_sweep(state):
    """The sweep as a controller reads it: one line per live slot, the
    vanished ones named as vanished and not as idle."""
    lines = [
        f"{w['verdict']:<16} #{key_of(w)}  {w['agent']}  {w['workspace']}"
        f"  {w['detail']}".rstrip()
        for w in state["workers"]
    ]
    return "\n".join(lines) or "no live slots to sweep"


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


def without_settled(candidates, run):
    """`(kept, skipped)`: the candidates minus those whose lowest ticket is a
    clump this run has landed or closed, and those lowest tickets in the
    candidates' order. The candidates file is the frozen set and the run file
    is the progress, so a finished clump is not offered again (#1313)."""
    done = {entry["tickets"][0] for entry in run["clumps"] if runfile.settled(entry)}
    kept, skipped = [], []
    for candidate in candidates:
        lowest = key_of(candidate)
        if lowest in done:
            skipped.append(lowest)
        else:
            kept.append(candidate)
    return kept, skipped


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
    instead; a registered clump with no `job` gets `None`, which `job_cores`
    refuses naming `runfile.py job`. `run` is the loaded run file."""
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


def render_dispatch(picked, held, run_id, repo):
    """One `dispatch` line per pick and the `implement-dispatch` command
    under it — carrying `--run <run-id>`, so
    the flag a run owes every plain dispatch (`implement-spec/SKILL.md` § The
    loop step 8) is in the line the controller runs rather than in prose, and
    `--repo <checkout>`, the run's recorded target: `implement-dispatch`
    resolves issue numbers against a checkout, and the controller's cwd may be
    another repo's (#1190)."""
    lines = []
    for c in picked:
        lines.append(
            f"dispatch  #{key_of(c)}  " + ",".join(f"#{n}" for n in c["tickets"])
        )
        # Several numbers are one clump only when the caller says so (#1701).
        clump = " --clump" if len(c["tickets"]) > 1 else ""
        lines.append(
            "command   implement-dispatch "
            + " ".join(str(n) for n in c["tickets"])
            + clump
            + f" --run {run_id} --repo {shlex.quote(repo)}"
        )
    for entry in held:
        # `same_tick` names the other candidate this tick picked ahead of it;
        # otherwise the holder is a live workspace.
        where = "this tick" if entry.get("same_tick") else f"in {entry['workspace']}"
        if "waived" in entry:
            lines.append(
                f"waived    #{key_of(entry['clump'])}  shared-file hold by "
                f"#{entry['holder']} {where}  over {', '.join(entry['over'])}: "
                f"{entry['waived']}"
            )
            continue
        lines.append(
            f"held      #{key_of(entry['clump'])}  by #{entry['holder']} "
            f"{where}  over {', '.join(entry['over'])}"
        )
    return "\n".join(lines) or "nothing to dispatch"


def cmd_seat(args):
    print(seat(git))
    return 0


def cmd_box(args):
    count, counter, _working, _unlisted = agents.agent_count(args)
    verdict = agents.box_check(
        count, args.committed_gb, counter=counter, live=args.live
    )
    if not verdict["ok"]:
        for refusal in verdict["refusals"]:
            print(f"loop.py: {refusal}", file=sys.stderr)
        return 1
    print("box ok")
    return 0


def cmd_dispatch(args):
    """`dispatch`: callable on its own with the parsed arguments, so a test
    builds a namespace and calls it without the parser (#1769). Returns the
    exit status; a refusal raises `LoopError` or returns 1."""
    candidates = read_clumps(args.candidates)
    in_flight = read_clumps(args.in_flight, live=True)
    root = runfile.env_root()
    run = load_run(args.run, root)
    repo = run_target(run)
    total = closure_mod.source_total(repo)
    if total is None:
        print(
            "closure cap: not applied — could not count the tracked source "
            f"files of {repo}"
        )
    else:
        candidates, notes = closure_mod.cap_closures(candidates, total)
        in_flight, live_notes = closure_mod.cap_closures(in_flight, total)
        for note in notes + live_notes:
            print(note)
    in_flight = with_run_jobs(in_flight, run)
    candidates, skipped = without_settled(candidates, run)
    for lowest in skipped:
        print(f"landed #{lowest}: skipped")
    if args.no_workspace_diff:
        # Said, not silent: this run's exclusion reads only the named
        # closures, and its output must not read like one that also
        # read each workspace's diff.
        print(
            "workspace diff: SKIPPED (--no-workspace-diff) — "
            "in-flight closures are the named files only"
        )
    else:
        in_flight = with_workspace_diffs(in_flight)
    free = max(args.free, 0)
    waivers = {
        w["ticket"]: w["reason"] for w in run["waivers"] if w["hold"] == "shared-file"
    }
    # Measured before any early return: a broken herdr or `ps` must
    # refuse here too, not hide behind "nothing to dispatch".
    count, counter, working, unlisted = agents.agent_count(args)
    # A landed clump awaiting cleanup, or one closed with no landing,
    # is not a live worker: it is filtered out before the core
    # accounting, the peak live count, and the frontier all see it,
    # so a run file that sets `landed` without ever clearing `job`
    # reads as a freed slot instead of refusing the whole tick on a
    # job record that will never be recorded — and its dead workspace
    # (the change is on `main`; the next worker branches from there)
    # never blocks a candidate sharing its closure.
    unsettled = [c for c in in_flight if not runfile.settled(c)]
    cores = core_room(free, unsettled)
    cores_line = render_cores(cores, free)
    if cores_line:
        print(cores_line)
    if cores["room"] == 0 and free:
        # The declared jobs hold every free slot. Said here rather
        # than left to the box check, whose refusal would name a
        # process cap that is not what is holding the slot — and with
        # the held-clump lines, which a controller reads to see which
        # live workspace holds which candidate whatever stopped the
        # dispatch.
        print("nothing to dispatch: every free slot is held by a declared job")
        held = frontier(candidates, unsettled, waivers)["held"]
        print(render_dispatch([], held, args.run, repo))
        return 0
    live = len(unsettled)
    room, refusals = agents.box_room(
        count, args.committed_gb, cores["room"], counter, live
    )
    if refusals:
        for refusal in refusals:
            print(f"loop.py: {refusal}", file=sys.stderr)
        return 1
    print(agents.render_peak(count, live, room, working, unlisted))
    state = frontier(candidates, unsettled, waivers)
    picked, same_tick_held = picks(state, room, waivers)
    lines = render_dispatch(picked, state["held"] + same_tick_held, args.run, repo)
    if room < cores["room"]:
        lines = f"box: room for {room} of {cores['room']}\n{lines}"
    print(lines)
    return 0


def cmd_landing(args):
    if args.clump < 1:
        raise LoopError(f"not a ticket number: {args.clump}")
    if not args.agent.strip():
        raise LoopError(
            "no agent named — the refusal's whole job is to name the "
            "worker that is owed an answer"
        )
    clump = {"tickets": [args.clump], "agent": args.agent}
    owed = [
        step
        for step in landing_steps(clump, args.outstanding)
        if step["step"] == "answer"
    ]
    if owed:
        # The answers, and a refusal saying they are the whole list.
        # `merge` and `cleanup` are not printed here: an exit code
        # refuses, a printed step list does not, and anything reading
        # this list would be handed `cleanup` on the one path where
        # running it closes the pane the answer is owed on.
        print(
            f"refused: {len(owed)} answer"
            f"{'' if len(owed) == 1 else 's'} owed before cleanup"
        )
        for step in owed:
            print(f"answer    {step['agent']}  {step['question']}")
    else:
        for step in landing_steps(clump, args.outstanding):
            print(step["step"])
    cleanup_ready(clump, args.outstanding)
    return 0


def cmd_sweep(args):
    # Checked once, before any probe: without it every slot reads
    # `unreachable`, which is a dead roster and a missing tool telling
    # the same story — and § Parking would park the run on it.
    if shutil.which("herdr") is None:
        raise LoopError(
            "herdr is not on PATH, so the sweep has nothing to ask — "
            "this is a broken controller box, not a roster of dead "
            "workers"
        )
    budget = float(os.environ.get("SPEC_RUN_SWEEP_BUDGET") or SWEEP_BUDGET)
    if args.run:
        workers = load_run(args.run, runfile.env_root())["clumps"]
    else:
        workers = read_clumps(args.workers, closure=False)
    print(
        render_sweep(
            sweep(workers, agents.herdr_get, budget=budget, jobs=agents.live_jobs)
        )
    )
    return 0


def cmd_hub(args):
    landed = [p for p in args.landed.replace(",", " ").split() if p]
    hub_files = hubs(read_clumps(args.candidates))
    if hub_landing(landed, hub_files):
        print(
            "re-explore: this landing touched "
            + ", ".join(sorted(set(landed) & hub_files))
        )
    else:
        print(
            "no hub touched: re-resolve the next clump's own "
            "closure, one hop, and dispatch"
        )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="loop.py",
        description=(
            "The run loop's mechanical steps. Sending is SendMessage, which "
            "the controller calls itself — and so is `landing`'s answer "
            "step, which is why `landing` reports what is owed and gates "
            "cleanup rather than answering anything."
        ),
    )
    subs = parser.add_subparsers(dest="command", required=True)
    agent_help = (
        "Override for the agent count this run's cap check reads "
        "(Claude sessions, subagents included), not OS processes; "
        "never `ps | wc -l`. Default: "
        + agents.HERDR_COUNTER
        + ", falling back to "
        + agents.AGENT_COUNTER
        + " only when herdr cannot answer."
    )
    subs.add_parser(
        "seat", help="refuse unless this is a controller's seat"
    ).set_defaults(func=cmd_seat)
    box = subs.add_parser("box", help="room on the box for one more worker")
    box.add_argument("--processes", type=agents.process_count, help=agent_help)
    box.add_argument("--committed-gb", type=float, required=True)
    box.add_argument(
        "--live",
        type=agents.live_count,
        required=True,
        help="workers already running, each held at its peak; "
        "0 is a count you took, not a default",
    )
    box.set_defaults(func=cmd_box)
    dispatch = subs.add_parser("dispatch", help="which clumps go into the free slots")
    dispatch.add_argument("--candidates", required=True)
    dispatch.add_argument(
        "--in-flight",
        required=True,
        help="the live clumps file; an empty list says no "
        "worker is live, an omitted one is refused",
    )
    dispatch.add_argument(
        "--run",
        required=True,
        help="the run id: each in-flight clump's job "
        "record is read from that run file, by the "
        "clump's lowest ticket; a `job` field in "
        "--in-flight is ignored. Required: an "
        "optional run id is the one a controller "
        "forgets",
    )
    dispatch.add_argument("--free", type=int, required=True)
    dispatch.add_argument(
        "--no-workspace-diff",
        action="store_true",
        help="skip reading each in-flight workspace's git "
        "diff into its closure (#1212). For fixtures "
        "whose workspaces are not real checkouts; a "
        "controller never passes it",
    )
    # Measured when omitted, so the box check cannot be skipped by a
    # controller who does not know what number to pass.
    dispatch.add_argument("--processes", type=agents.process_count, help=agent_help)
    dispatch.add_argument("--committed-gb", type=float, required=True)
    dispatch.set_defaults(func=cmd_dispatch)
    sweep_cmd = subs.add_parser(
        "sweep", help="one herdr probe per live slot, the backstop under the wake"
    )
    roster = sweep_cmd.add_mutually_exclusive_group(required=True)
    roster.add_argument(
        "--run", help="the run id; its clumps are read from the run file"
    )
    roster.add_argument(
        "--workers", help="the run's clumps, as the run file holds them"
    )
    sweep_cmd.set_defaults(func=cmd_sweep)
    hub = subs.add_parser("hub", help="whether a landing asks for full re-exploration")
    hub.add_argument("--candidates", required=True)
    hub.add_argument(
        "--landed",
        required=True,
        help="comma-separated paths the landing's diff touched",
    )
    hub.set_defaults(func=cmd_hub)
    landing = subs.add_parser(
        "landing", help="a landing's tail, and whether cleanup may run yet"
    )
    landing.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    landing.add_argument("--agent", required=True, help="the worker's herdr agent name")
    landing.add_argument(
        "--outstanding",
        action="append",
        default=[],
        help="a worker question still unanswered; repeatable",
    )
    landing.set_defaults(func=cmd_landing)
    return parser


def run(argv):
    """Parse `argv` and run the subcommand's handler (`set_defaults(func=...)`),
    turning a `LoopError` into a refusal on stderr."""
    args = build_parser().parse_args(argv[1:])
    try:
        return args.func(args)
    except (LoopError, agents.AgentError) as exc:
        print(f"loop.py: {exc}", file=sys.stderr)
        return 1


def main(argv):
    """`run`, plus the reader that closed early.

    A pipe makes stdout block-buffered, so `loop.py landing ... | head -1`
    usually breaks at the flush — which the interpreter does after `run` has
    returned, where no handler inside it can reach. Past the buffer it
    breaks inside `run` instead, on a `print`. Both are the same dead
    reader, so both are handled here, and pointing the fd at /dev/null keeps
    the interpreter's own exit-time flush off the dead pipe, where it would
    print the traceback this module promises never to print.

    The status is whatever `run` decided — stderr is a different fd, and a
    refusal printed there arrived whatever happened to stdout — or, when
    `run` never got to decide, the refusing one: a command whose output
    nobody read cleared nothing, and a caller reading the exit code must not
    take a dead pipe for permission.
    """
    status = 1
    try:
        status = run(argv)
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return status


def git(args, cwd=None, timeout=None):
    """`git` with the arguments given, from `cwd` (the cwd the controller is in
    by default) — the seat check's runner and, with a workspace, the diff's.
    Its stdout; a failure is a `LoopError`."""
    try:
        return shellcmd.git(args, cwd=cwd, timeout=timeout or shellcmd.TIMEOUT).stdout
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None


if __name__ == "__main__":
    sys.exit(main(sys.argv))
