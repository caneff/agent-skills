"""The writes to a run file, each one a locked read-modify-replace, and the
dispositions sidecar reader."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
from run_schema import (
    AGENT_TREE_PREFIX,
    AGY,
    BACKENDS,
    CLAUDE,
    DEFAULT_SLOTS,
    LEGACY_OUTCOMES,
    NEW_CLUMP_JOB,
    PANE,
    SIDECAR_OUTCOMES,
    SUBAGENT,
    WAIVABLE,
    RunFileError,
    checked_sha,
    checked_subagent_branch,
    close_reason,
    hold_record,
    job_record,
    named,
    pr_number,
    slot_budget,
    ticket_numbers,
    waiver_record,
    worker_kind,
)
from run_store import checkout_top, load, locked, path, save, target_repo


def start(run_id, slots=DEFAULT_SLOTS, controller=None, root=None, repo=None):
    """Create the run file of `run_id` with no clumps and return it. `repo` is
    required and is recorded as its primary checkout (`checkout_top`). Raises
    `RunFileError` on a bad slot budget, a `repo` that is not a checkout, or
    a run file that already exists, which a second start would wipe."""
    slots = slot_budget(slots)
    if repo is None:
        raise RunFileError(
            "start needs --repo <checkout>: the run's target repo, which "
            "dispatch and the closing counts are checked against"
        )
    repo = checkout_top(repo)
    if controller is not None:
        controller = named(controller, "herdr agent name")
    target = path(run_id, root)
    with locked(run_id, root):
        if Path(target).exists():
            raise RunFileError(
                f"run {run_id} already has a file at {target} — resume reads "
                "it, and a second start would wipe it"
            )
        run = {
            "run_id": run_id,
            "slots": slots,
            "controller": controller,
            "repo": repo,
            "clumps": [],
            "waivers": [],
            "holds": [],
        }
        save(run, root)
    return run


def clump_entry(run, lowest):
    """The run's clump keyed by its lowest ticket, or a refusal naming it."""
    for entry in run["clumps"]:
        if entry["tickets"][0] == lowest:
            return entry
    raise RunFileError(f"run {run['run_id']} has no clump #{lowest}")


def read_dispositions(sidecar_path, legacy=False):
    """Every line of a dispositions sidecar (`implement/references/review.md` § Review),
    in order, as `(line number, object)`. A line that is not a JSON object
    with one of the three sidecar outcomes is refused by file and line, and
    so is a second line carrying an id an earlier line already used: every
    reader joins on the id, and one of the two would be dropped or counted
    twice. Why a bad line is refused and not skipped:
    `references/run-file.md` § Dispositions and counts. `legacy` also accepts
    `LEGACY_OUTCOMES`, for `counts.py`."""
    try:
        with Path(sidecar_path).open() as fh:
            raw_lines = fh.readlines()
    except OSError as exc:
        raise RunFileError(f"could not read {sidecar_path}: {exc.strerror}") from exc
    out = []
    seen = {}
    for n, raw in enumerate(raw_lines, start=1):
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except ValueError as exc:
            raise RunFileError(
                f"{sidecar_path}:{n} is not readable JSON: {exc}"
            ) from exc
        outcome = obj.get("outcome") if isinstance(obj, dict) else None
        allowed = SIDECAR_OUTCOMES + (LEGACY_OUTCOMES if legacy else ())
        if outcome not in allowed:
            raise RunFileError(
                f"{sidecar_path}:{n} is not a dispositions sidecar line — "
                f"its outcome is {outcome!r}, not one of "
                f"{', '.join(allowed)}"
            )
        fid = obj.get("id")
        if not isinstance(fid, str) or not fid.strip():
            raise RunFileError(
                f"{sidecar_path}:{n} carries no finding id, or one that is "
                f"not a string: {fid!r}"
            )
        if fid in seen:
            raise RunFileError(
                f"{sidecar_path}:{n} repeats finding id {fid!r} from "
                f"line {seen[fid]} — one line per finding"
            )
        seen[fid] = n
        out.append((n, obj))
    return out


def job(run_id, lowest, state, cores=0, root=None):
    """Record what parallel job a clump's worker has out: `running` with its
    core count, `none` when the worker declared it launched none, or `done`
    when it reports the job finished.

    The declaration lives here and not in a dispatch's argv, because a
    controller that restarts mid-run has only this file: a hold that lived in
    one command line is a hold a resume cannot recover, and the free slot it
    then dispatches into is the over-dispatch contention."""
    record = job_record({"state": state, "cores": cores})
    with locked(run_id, root):
        run = load(run_id, root)
        clump_entry(run, lowest)["job"] = record
        save(run, root)
        return run


def pr_up(run_id, lowest, pr, root=None):
    """Record the PR a clump's worker reported "PR up" on, which the sweep
    reads (`implement-spec/references/liveness-rules.md` § Liveness). It lives
    here and not in the controller's context, because a resumed controller's
    sweep has only this file. A later "PR up" naming another PR replaces it: unlike a squash sha,
    a PR number is not final — a worker can close one and open another.
    `pr=None` clears it, when the controller hands findings back: the PR
    stays open through a fix round, so only the clear makes a worker that
    stops mid-fix read `stalled` again."""
    pr = None if pr is None else pr_number(pr)
    with locked(run_id, root):
        run = load(run_id, root)
        clump_entry(run, lowest)["pr_up"] = pr
        save(run, root)
        return run


def clump(
    run_id,
    tickets,
    workspace,
    agent,
    root=None,
    backend=CLAUDE,
    subagent_branch=None,
):
    """Register a clump under its lowest ticket: its ticket list, its
    workspace, and the worker's **herdr agent name** (or subagent id). A
    session name does not survive a restart; the herdr agent name does. On
    `claude` (default), a subagent worker is named by its agent id and
    registered with its own worktree, which is what records its kind
    (`worker_kind`); another agent's worktree is refused, since it would read
    as a pane herdr has lost. On `agy`, `kind` is always `subagent` and
    `subagent_branch` records the initial `subagent-*` branch name for
    `merge-cleanup`.

    Registering the same lowest ticket again moves the workspace and the agent
    and keeps the landing sha — a clump redispatched after a park is the same
    clump — and reopens a closed one, which now has a worker again. A new clump
    records job `none`: its worker has launched nothing yet. A ticket that
    already sits in another clump is refused: one ticket in two clumps is
    two workers in the same files."""
    tickets = ticket_numbers(tickets)
    workspace = named(workspace, "workspace path")
    agent = named(agent, "herdr agent name")
    if backend not in BACKENDS:
        raise RunFileError(f"not a backend: {backend!r} — one of {', '.join(BACKENDS)}")
    if backend == AGY:
        if subagent_branch is None:
            raise RunFileError("--backend agy requires --subagent-branch <subagent-*>")
        subagent_branch = checked_subagent_branch(subagent_branch)
        kind = SUBAGENT
    else:
        if subagent_branch is not None:
            raise RunFileError("--subagent-branch only goes with --backend agy")
        kind = worker_kind(workspace, agent)
        if kind == PANE and Path(workspace).name.startswith(AGENT_TREE_PREFIX):
            raise RunFileError(
                f"{workspace} is a subagent's worktree, but not of agent {agent!r}: "
                f"--agent is the id after `{AGENT_TREE_PREFIX}`"
            )
    with locked(run_id, root):
        run = load(run_id, root)
        same = next((c for c in run["clumps"] if c["tickets"][0] == tickets[0]), None)
        for other in run["clumps"]:
            shared = sorted(set(other["tickets"]) & set(tickets))
            if other is not same and shared:
                raise RunFileError(
                    f"ticket(s) {', '.join(f'#{n}' for n in shared)} are "
                    f"already in clump #{other['tickets'][0]}"
                )
        if same:
            dropped = sorted(set(same["tickets"]) - set(tickets))
            if dropped:
                raise RunFileError(
                    f"clump #{tickets[0]} already holds "
                    f"{', '.join(f'#{n}' for n in dropped)} — re-registering "
                    "may grow a clump, never drop a ticket out of the run"
                )
        entry = {
            "tickets": tickets,
            "workspace": workspace,
            "agent": agent,
            "kind": kind,
            "backend": backend,
            "subagent_branch": subagent_branch,
            "landed": same["landed"] if same else None,
            # A closed clump registered again is dispatched again.
            "closed": None,
            # A re-registration keeps a declared job.
            "job": same["job"] if same else NEW_CLUMP_JOB,
            # A new agent has sent no "PR up" of its own.
            "pr_up": same["pr_up"] if same and same["agent"] == agent else None,
        }
        run["clumps"] = sorted(
            [c for c in run["clumps"] if c is not same] + [entry],
            key=lambda c: c["tickets"][0],
        )
        save(run, root)
    return run


def _require_commit(repo, sha):
    """Refuse a sha that is no commit in the run's target repo (#1979): a
    typed one would be recorded, then refuse its own correction as a second
    sha. A repo git cannot read is its own refusal, never "not a commit"."""
    try:
        shellcmd.git(["-C", repo, "rev-parse", "--git-dir"], timeout=30)
        done = shellcmd.git(
            ["-C", repo, "cat-file", "-e", f"{sha}^{{commit}}"],
            ok=(0, 1, 128),
            timeout=30,
        )
    except shellcmd.CmdError as exc:
        raise RunFileError(f"cannot check {sha} in {repo}: {exc}") from None
    if done.returncode != 0:
        raise RunFileError(
            f"{sha} is not a commit in {repo} (a real squash sha the "
            "checkout has not fetched yet is also refused: fetch, then retry)"
        )


def land(run_id, lowest, sha, root=None):
    """Record a clump's squash sha, which must be a commit in the run's target
    repo. The sha is final: a second, different one is a stale writer, not a
    correction."""
    checked_sha(sha)
    with locked(run_id, root):
        run = load(run_id, root)
        entry = clump_entry(run, lowest)
        if entry["landed"] != sha:
            _require_commit(target_repo(run), sha)
        if entry["landed"] not in (None, sha):
            raise RunFileError(f"clump #{lowest} already landed at {entry['landed']}")
        if entry["closed"] is not None:
            raise RunFileError(
                f"clump #{lowest} is closed without a landing ({entry['closed']})"
            )
        entry["landed"] = sha
        save(run, root)
        return run


def close(run_id, lowest, reason, root=None):
    """Record that a clump closed with no landing of its own — its ticket
    found already fixed on the default branch. A landed clump is refused;
    closing again with the same reason is a no-op, with another reason is
    refused. Why a close and not a `land` at `main`'s tip, and the hand
    recovery when one was recorded anyway: `references/run-file.md`."""
    reason = close_reason(reason)
    with locked(run_id, root):
        run = load(run_id, root)
        entry = clump_entry(run, lowest)
        if entry["landed"] is not None:
            raise RunFileError(f"clump #{lowest} already landed at {entry['landed']}")
        if entry["closed"] not in (None, reason):
            raise RunFileError(f"clump #{lowest} is already closed: {entry['closed']}")
        entry["closed"] = reason
        save(run, root)
        return run


def hold(run_id, ticket, reason, root=None):
    """Record a ruling that this ticket's clump waits while it overlaps a live
    workspace or an earlier pick. The same ticket again replaces the reason."""
    record = hold_record({"ticket": ticket, "reason": reason})
    with locked(run_id, root):
        run = load(run_id, root)
        kept = [h for h in run["holds"] if h["ticket"] != ticket]
        run["holds"] = sorted([*kept, record], key=lambda h: h["ticket"])
        save(run, root)
        return run


def waive(run_id, ticket, hold, reason, root=None):
    """Record a ruling that dispatch goes past one hold on one ticket. The
    same ticket and hold again replaces the reason."""
    if hold not in WAIVABLE:
        raise RunFileError(
            f"{hold!r} is no hold a ruling waives: {', '.join(WAIVABLE)}"
            + (
                " (a shared file holds nothing unless `hold` asks)"
                if hold == "shared-file"
                else ""
            )
        )
    record = waiver_record({"ticket": ticket, "hold": hold, "reason": reason})
    with locked(run_id, root):
        run = load(run_id, root)
        kept = [w for w in run["waivers"] if (w["ticket"], w["hold"]) != (ticket, hold)]
        run["waivers"] = sorted([*kept, record], key=lambda w: (w["ticket"], w["hold"]))
        save(run, root)
        return run
