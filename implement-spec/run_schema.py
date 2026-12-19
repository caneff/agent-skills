"""What a run file may hold: the shapes and value checks `run_store.load`
reads one against and `run_records` writes through. The file itself:
`runfile.py`."""

import re
from pathlib import Path

# An abbreviated or full git object name. `HEAD`, a branch name or a sha with
# a stray space or newline is not a landing: the run file is what a later
# reader checks a landing against, and a name that moves answers a different
# question.
_SHA = re.compile(r"[0-9a-f]{7,40}\Z")


# What a run file must carry to be read as one at all, top level and per
# clump. The file outlives the code that wrote it, so a shape this module does
# not recognise says so here rather than raising a KeyError three calls later,
# inside the first read a resumed controller does.
_KEYS = ("run_id", "slots", "controller", "clumps")
_CLUMP_KEYS = ("tickets", "workspace", "agent", "landed")


# A clump's parallel-job state. `None` is "nothing on record" — only a file
# written before jobs were recorded has it, since registration records `none`
# — which is not the same fact as "no job": a worker that never declared and
# a worker that declared none read alike to a controller charging cores, and
# silence read as zero is a dispatch into a box already at 25.8 load. Absent
# from a pre-jobs file, so it is filled in on load rather than demanded.
_JOB_STATES = ("running", "none", "done")


# What a clump registered for the first time records: its worker has launched
# nothing yet.
NEW_CLUMP_JOB = {"state": "none", "cores": 0}


# The outcomes `implement/references/review.md` § Review 's dispositions
# sidecar can carry;
# why any other is refused, not skipped: `references/run-file.md`. The
# LEGACY_OUTCOMES are what workers wrote before this set: `counts.py` still
# reads them, so a run that was running when the set changed can close, and
# the merge check never accepts them.
SIDECAR_OUTCOMES = ("fixed", "moved", "disputed")
LEGACY_OUTCOMES = ("filed", "handed-back", "leftover")


# What a clump's worker is: a `herdr` pane, or a background subagent of the
# controller's session, which herdr never lists.
PANE, SUBAGENT = "pane", "subagent"

# Which CLI runs the clump's worker: Claude Code (`claude`) or Antigravity (`agy`).
CLAUDE, AGY = "claude", "agy"
BACKENDS = (CLAUDE, AGY)
SUBAGENT_BRANCH_PREFIX = "subagent-"


# The directory name Claude Code gives an isolation worktree: this, then the
# agent id.
AGENT_TREE_PREFIX = "agent-"


# The holds a ruling could waive; `references/run-file.md` says why
# `shared-file` is still read and `waive` takes only the second.
HOLDS = ("shared-file", "open-blocker")
WAIVABLE = ("open-blocker",)


class RunFileError(Exception):
    """The run file could not be read or written as asked. One stderr line,
    never a traceback: a resumed controller needs the reason, not a stack."""


DEFAULT_SLOTS = 5


def slot_budget(slots):
    """A run's slot budget: a positive count, and not a bool."""
    if isinstance(slots, bool) or not isinstance(slots, int) or slots < 1:
        raise RunFileError(f"not a slot budget: {slots!r}")
    return slots


def positive_int(value, what):
    """A whole number of at least one, never a bool (`True` is an `int`)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise RunFileError(f"not a {what}: {value!r}")
    return value


def ticket_numbers(tickets):
    """A clump's ticket list: at least one positive integer, sorted. The
    lowest is the clump's key — the same one its branch is named for."""
    if not tickets:
        raise RunFileError("a clump names at least one ticket")
    return sorted({positive_int(ticket, "ticket number") for ticket in tickets})


def job_record(value):
    """A clump's job state as the run file holds it: `None` when nothing is
    on record, else `{"state": <running|none|done>, "cores": <n>}`. A running
    job names at least one core; the other two states name none."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise RunFileError(f"not a job record: {value!r}")
    state, cores = value.get("state"), value.get("cores", 0)
    if state not in _JOB_STATES:
        raise RunFileError(
            f"not a job state: {state!r} — one of {', '.join(_JOB_STATES)}"
        )
    if isinstance(cores, bool) or not isinstance(cores, int) or cores < 0:
        raise RunFileError(f"not a core count: {cores!r}")
    if state == "running" and cores < 1:
        raise RunFileError("a running job names at least one core")
    if state != "running" and cores:
        raise RunFileError(
            f"a {state} job holds no cores, so it names none, not {cores}"
        )
    return {"state": state, "cores": cores}


def pr_number(value):
    return positive_int(value, "PR number")


def named(value, what):
    """A workspace path or a herdr agent name. Blank is not an answer: the
    agent name is the only way to reach that worker after a restart, and the
    workspace path the only way to read what it did."""
    if not isinstance(value, str) or not value.strip():
        raise RunFileError(f"not a {what}: {value!r}")
    return value


def checked_subagent_branch(branch):
    """Initial branch name `agy` created for a `Workspace: "share"` subagent:
    starts with `subagent-`, non-empty suffix, no whitespace or control chars."""
    if (
        not isinstance(branch, str)
        or not branch.startswith(SUBAGENT_BRANCH_PREFIX)
        or len(branch) == len(SUBAGENT_BRANCH_PREFIX)
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in branch)
    ):
        raise RunFileError(f"invalid `subagent_branch` in clump: {branch!r}")
    return branch


def worker_kind(workspace, agent):
    """`SUBAGENT` when `workspace` is the isolation worktree of `agent`
    (`.claude/worktrees/agent-<id>`), else `PANE`. Read from the path
    `git worktree list` gives, so no flag has to be remembered."""
    return SUBAGENT if Path(workspace).name == AGENT_TREE_PREFIX + agent else PANE


def checked_sha(sha):
    if not isinstance(sha, str) or not _SHA.match(sha):
        raise RunFileError(f"not a squash sha: {sha!r}")
    return sha


def close_reason(reason):
    """Why a clump closed with no landing: one non-blank line with no line
    break (a CommonMark line ends at LF or a lone CR), since `render_resume`
    prints it on one line."""
    if (
        not isinstance(reason, str)
        or not reason.strip()
        or "\n" in reason
        or "\r" in reason
    ):
        raise RunFileError(f"not a close reason: {reason!r}")
    return reason


def ruling_reason(reason, what):
    """A ruling's reason: non-empty text on one line."""
    if (
        not isinstance(reason, str)
        or not reason.strip()
        or "\n" in reason
        or "\r" in reason
    ):
        raise RunFileError(f"not a {what} reason: {reason!r}")
    return reason


def hold_record(value):
    """One hold request as the run file holds it: the ticket and the ruling's
    reason on one line."""
    if not isinstance(value, dict):
        raise RunFileError(f"not a hold request: {value!r}")
    return {
        "ticket": positive_int(value.get("ticket"), "ticket number"),
        "reason": ruling_reason(value.get("reason"), "hold"),
    }


def waiver_record(value):
    """One waiver as the run file holds it: the ticket, which hold, and the
    ruling's reason on one line."""
    if not isinstance(value, dict):
        raise RunFileError(f"not a waiver: {value!r}")
    hold, reason = value.get("hold"), value.get("reason")
    if hold not in HOLDS:
        raise RunFileError(f"not a hold: {hold!r} — one of {', '.join(HOLDS)}")
    ruling_reason(reason, "waiver")
    return {
        "ticket": positive_int(value.get("ticket"), "ticket number"),
        "hold": hold,
        "reason": reason,
    }


def validate_run(run, run_id, target):
    """Check the parsed run file `target` field by field, filling in what an
    older file lacks, or raise `RunFileError`."""
    if not isinstance(run, dict):
        raise RunFileError(f"{target} holds {type(run).__name__}, not a run")
    missing = [key for key in _KEYS if key not in run]
    if missing:
        raise RunFileError(f"{target} is missing {', '.join(missing)}")
    if not isinstance(run["clumps"], list):
        raise RunFileError(
            f"{target} holds clumps as {type(run['clumps']).__name__}, not a list"
        )
    # Every field, not just the keys: a resumed controller meeting a run file
    # the code no longer recognises needs a diagnostic, and a `slots` that is
    # a string reaches arithmetic in `reconcile` two calls later.
    try:
        if run["run_id"] != run_id:
            raise RunFileError(
                f"{target} says it is run {run['run_id']!r}, not {run_id!r}"
            )
        slot_budget(run["slots"])
        if run["controller"] is not None:
            named(run["controller"], "herdr agent name")
        for entry in run["clumps"]:
            if not isinstance(entry, dict):
                raise RunFileError(f"holds a clump as {type(entry).__name__}")
            absent = [key for key in _CLUMP_KEYS if key not in entry]
            if absent:
                raise RunFileError(f"has a clump missing {', '.join(absent)}")
            if not isinstance(entry["tickets"], list):
                raise RunFileError("has a clump whose tickets are not a list")
            ticket_numbers(entry["tickets"])
            named(entry["workspace"], "workspace path")
            named(entry["agent"], "herdr agent name")
            # Filled in from the worktree's name: a run file written before
            # kinds were recorded.
            backend = entry.get("backend")
            if backend is None:
                backend = CLAUDE
            elif backend not in BACKENDS:
                raise RunFileError(f"has a clump of no known backend: {backend!r}")
            entry["backend"] = backend
            subagent_branch = entry.get("subagent_branch")
            if subagent_branch is not None:
                checked_subagent_branch(subagent_branch)
            entry["subagent_branch"] = subagent_branch
            kind = entry.get("kind")
            if backend == AGY:
                if kind != SUBAGENT:
                    raise RunFileError(
                        f"has an agy clump whose kind is {kind!r}, not {SUBAGENT!r}"
                    )
                if subagent_branch is None:
                    raise RunFileError("has an agy clump missing `subagent_branch`")
            elif kind is None:
                kind = worker_kind(entry["workspace"], entry["agent"])
            elif kind not in (PANE, SUBAGENT):
                raise RunFileError(f"has a clump of no known kind: {kind!r}")
            entry["kind"] = kind
            # Filled in rather than demanded: a run file written before jobs
            # were recorded is still that controller's run.
            entry["job"] = job_record(entry.get("job"))
            # Filled in the same way: the PR a worker's "PR up" named, or
            # `None` when none reached the controller.
            pr = entry.get("pr_up")
            entry["pr_up"] = None if pr is None else pr_number(pr)
            if entry["landed"] is not None:
                checked_sha(entry["landed"])
            # Filled in the same way: a clump closed with no landing.
            closed = entry.get("closed")
            entry["closed"] = None if closed is None else close_reason(closed)
            if entry["landed"] is not None and closed is not None:
                raise RunFileError(
                    f"has clump #{entry['tickets'][0]} both landed and closed"
                )
        # Filled in with `None` the same way; `target_repo` refuses it.
        repo = run.get("repo")
        if repo is not None and (
            not isinstance(repo, str) or not Path(repo).is_absolute()
        ):
            raise RunFileError(
                f"holds a target repo that is not an absolute path: {repo!r}"
            )
        run["repo"] = repo
        # Filled in the same way: a run file from before waivers has none.
        waivers = run.get("waivers", [])
        if not isinstance(waivers, list):
            raise RunFileError(f"holds waivers as {type(waivers).__name__}")
        run["waivers"] = [waiver_record(w) for w in waivers]
        # Filled in the same way: a run file from before hold requests has none.
        holds = run.get("holds", [])
        if not isinstance(holds, list):
            raise RunFileError(f"holds hold requests as {type(holds).__name__}")
        run["holds"] = [hold_record(h) for h in holds]
    except RunFileError as exc:
        raise RunFileError(f"{target}: {exc}") from None
