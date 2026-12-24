"""A spec parent, driven slice by slice and then finished: its integration branch, its claim,
and which bundle is next. Each slice, and the finish, is then an ordinary bundle. The contract:
`drain/CONTRACT.md`."""

import collections
import subprocess
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import closing_ticket
import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_queue
import drain_shell
import frontier
import frontier_fetch
import tracker_core
from scratch_run import one_line

# What `next_bundle` answers. `number` is the ticket to work, a slice (`kind` `TICKET`) or the
# spec itself for its finish (`SPEC`), `None` when there is none to work now and `why` says so;
# `resumed` is whether a drain already started it; `ctx` is the drain's with the base its PR
# goes to.
Step = collections.namedtuple("Step", "number kind resumed ctx why")

# The surface a one-slice spec's closing check names: the generator must be told of one or told
# there is none, and drain cannot judge either, so the worker answers it.
SURFACE = (
    "each user-visible surface of this spec the seam is blind to (the PR names each one, or "
    "says there is none)"
)


def own_anchor(ctx, n):
    """The kind drain's latest note anchors issue `n` as, `None` when it is no drain's."""
    note = drain_claims.last_mark(drain_shell.issue_view(ctx, n, "comments"))
    return drain_claims.anchor_kind(note, n)


def in_progress(ctx, n):
    """Whether `--anchor <n>` names a spec a drain claimed and has not finished, and says so:
    the same line typed again after a drain that stopped mid-spec resumes it. `agy` drives
    no spec."""
    if drain_config.backend_of(ctx) == drain_config.AGY:
        return False
    if all(i["number"] != n for i in drain_claims.claimed_issues(ctx)):
        return False
    if own_anchor(ctx, n) != drain_config.SPEC:
        return False
    drain_shell.say(f"resuming: spec #{n} is already in progress")
    return True


def is_slice(ctx, issue):
    """Whether `issue`'s parent is a spec, which then says when the slice is worked
    (`next_bundle`)."""
    try:
        parent = frontier.fetch_parent(ctx.tracker, issue)
    except tracker_core.TrackerError as exc:
        if drain_errors.is_malformed_parent(exc):
            return False
        raise drain_errors.DrainError(f"parent of #{issue['number']}: {exc}") from exc
    return bool(parent) and frontier.SPEC_LABEL in drain_shell.labels_of(parent)


def integration_branch(ctx, spec):
    """`spec-<n>` on origin, made or reused by `implement-dispatch --branch-only`, or `None`
    for a one-slice spec, which has none. It claims nothing."""
    out = subprocess.run(
        [
            "implement-dispatch",
            "--repo",
            ctx.root,
            "--spec",
            str(spec),
            "--branch-only",
        ],
        capture_output=True,
        text=True,
    )
    said = one_line(out.stderr or out.stdout, 250)
    if out.returncode == drain_dispatch.READ_FAILED_EXIT:
        raise drain_errors.ReadFailed(said)
    if out.returncode == drain_dispatch.TICKET_REFUSED_EXIT:
        raise drain_errors.TicketRefused(said)
    if out.returncode:
        raise drain_errors.DrainStop(
            f"implement-dispatch --branch-only refused: {said}"
        )
    if "none (1 slice)" in out.stdout:
        return None
    return drain_claims.branch_of(spec, drain_config.SPEC)


def claim(ctx, spec):
    """Claim the spec as `implement-dispatch` claims a ticket: labelled and assigned, under
    the lock it claims under. A spec another session took meanwhile stops the drain."""
    with drain_claims.claim_lock(ctx):
        view = drain_shell.issue_view(ctx, spec, "labels")
        if drain_config.CLAIMED in drain_shell.labels_of(view):
            raise drain_errors.DrainStop(
                f"#{spec} was claimed while drain was starting it"
            )
        drain_shell.asked(
            lambda: ctx.tracker.relabel(
                spec, [drain_config.CLAIMED], [drain_config.READY], assign="@me"
            )
        )


def begin(ctx, spec, resumed):
    """The drain's ctx for the spec's slices: `spec` set, and `default` its integration branch
    when it has one, so every check of a slice's PR reads the branch it merges into. A spec
    not `resumed` is claimed, once its branch exists; a failure before the claim withdraws the
    anchor note."""
    try:
        branch = integration_branch(ctx, spec)
        if not resumed:
            claim(ctx, spec)
    except (
        drain_errors.ReadFailed,
        drain_errors.TicketRefused,
        drain_errors.DrainStop,
        drain_errors.DrainError,
    ):
        if not resumed:
            drain_claims.withdraw_anchor(ctx, spec)
        raise
    return ctx._replace(
        spec=spec, default=f"origin/{branch}" if branch else ctx.default
    )


def slices_of(ctx, spec):
    """The sub-issues of `spec`, open and closed, lowest first."""
    slices = drain_shell.asked(ctx.tracker.sub_issues, spec)
    if not slices:  # `--branch-only` counted at least one: an empty list is no answer
        raise drain_errors.DrainError(f"spec #{spec}: its sub-issues came back empty")
    return sorted(slices, key=lambda i: i["number"])


def unlanded(ctx, spec):
    """`({number: slice}, landed)`: the open slices of `spec` that no PR merged into its
    integration branch closes, and the numbers those PRs do close."""
    landed = drain_shell.asked(
        frontier_fetch.fetch_landed,
        ctx.tracker,
        drain_claims.branch_of(spec, drain_config.SPEC),
    )
    return {
        i["number"]: i
        for i in slices_of(ctx, spec)
        if i["state"] == "open" and i["number"] not in landed
    }, landed


def next_bundle(ctx, spec, resumed, ended, refused):
    """The `Step` of `spec`: the slice a drain left in flight, else its lowest ready one, else
    its finish once every slice has landed, else none with the reason. Slices are serial, so
    an unlanded slice nobody but Chris or another session can move (`ready-for-human`,
    `needs-info`, claimed elsewhere, deferred: it is in `ended`) starts none past it. A slice
    has landed when a PR merged into the integration branch closes it: its ticket stays open
    until the integration PR. `refused` is why each ticket this drain passed over was not
    started."""
    plain, ctx = ctx, begin(ctx, spec, resumed)
    left, landed = unlanded(ctx, spec)

    def no(why):
        return Step(None, None, False, ctx, why)

    if not left and not landed:  # nothing to put in an integration PR
        return no("every slice is closed and none landed on its branch: close by hand")
    if not left:  # the finish's PR goes to the default branch: the drain's own ctx
        started = bool(drain_claims.bundle_notes(ctx, spec))
        return Step(spec, drain_config.SPEC, started, plain, "")
    labels = {n: drain_shell.labels_of(i) for n, i in left.items()}
    claimed = [
        n
        for n, i in left.items()
        if drain_config.HUMAN not in labels[n]
        and (drain_config.CLAIMED in labels[n] or i.get("assignees"))
    ]
    for n in claimed:
        if n in ended:
            return no(f"slice #{n} was worked by this drain and has not landed")
        if own_anchor(ctx, n) != drain_config.TICKET:
            return no(f"slice #{n} is claimed by another session")
        return Step(n, drain_config.TICKET, True, ctx, "")
    held = [
        f"slice #{n} is {label}"
        for n in left
        for label in (drain_config.HUMAN, drain_config.NEEDS_INFO)
        if label in labels[n]
    ]
    if held:
        return no("; ".join(held))
    return ready_slice(ctx, spec, left, no, refused)


def ready_slice(ctx, spec, left, no, refused):
    """The lowest slice of `left` the frontier calls ready, its anchor note left on it; else
    `no(why)`. The ready listing is what `release_handed` moves a readied slice's old workspace
    aside from."""
    listing = drain_shell.asked(ctx.tracker.issues, drain_config.READY)
    drain_claims.release_handed(ctx, listing)
    try:
        buckets = frontier.frontier(
            ctx.repo,
            drain_config.READY,
            tracker=drain_queue.Listed(ctx.tracker, listing),
        )
    except tracker_core.TrackerError as exc:
        raise drain_errors.DrainError(f"frontier: {exc}") from exc
    ready = [t["number"] for t in buckets["slice"] if t["number"] in left]
    if ready:
        n = ready[0]
        if n in refused:
            return no(f"slice #{n}: {refused[n]}")
        if drain_claims.kept_workspace(ctx, n, drain_config.TICKET):
            return no(f"slice #{n}'s workspace is kept")
        why = drain_claims.kept_for_pr(ctx, n, drain_config.TICKET)
        if why:
            return no(f"slice #{n}: {why}")
        if not drain_claims.note_anchor(ctx, n, drain_config.TICKET):
            return no(f"slice #{n} was taken, closed or unreadied before it started")
        return Step(n, drain_config.TICKET, False, ctx, "")
    issues = {i["number"]: i for i in listing}
    why = list(drain_queue.barren_specs(ctx, issues, buckets, {spec}).values())
    why += [f"#{n} is not {drain_config.READY}" for n in left if n not in issues]
    return no("; ".join(why))


def post_closing_check(ctx, n):
    """Post the closing check on the only slice `n` of a one-slice spec, before its worker
    starts, since no integration PR carries it (`implement-spec/references/finish.md` § The
    closing check). A slice dispatched again already has it. A repo that declares no seam is a
    `Hold`: no worker can fix that."""
    try:
        section = closing_ticket.body(
            ctx.root,
            ctx.spec,
            [SURFACE],
            default=drain_config.base_name(ctx),
            one_slice=True,
        )
    except closing_ticket.SeamError as exc:
        raise drain_errors.Hold(
            f"the closing check could not be written: {exc}"
        ) from exc
    view = drain_shell.issue_view(ctx, n, "comments")
    if not any(c["body"].strip() == section.strip() for c in view["comments"]):
        drain_shell.asked(ctx.tracker.comment, n, section)


# What the finish worker is briefed by, as a worker in any repo reads it.
FINISH_BRIEF = "~/.agents/skills/implement-spec/references/finish.md"
# The implementation tier, as a ticket's worker is (`flow/claude/subagent-tiers.md`).
FINISH_MODEL = "sonnet"


def finish_prompt(ctx, spec):
    """The finish worker's brief: its spec, its branch and the file that says the rest."""
    return (
        f"Read {FINISH_BRIEF} and finish spec #{spec} of {ctx.repo} by it: every slice has "
        f"landed on spec-{spec}. --run {drain_dispatch.run_id(ctx, spec)} --clump {spec} -- Scratch: sibling "
        "workers share your session's scratchpad, so keep every scratch file you would put "
        f"there under `<scratchpad>/{spec}/`, <scratchpad> being the directory your "
        "environment names. -- First step, before anything else: git fetch origin, then "
        f"git switch spec-{spec}"
    )


def dispatch_finish(ctx, spec):
    """Start the finish worker of `spec`, whose slices have all landed on `spec-<n>`, as a
    subagent of the host session. `implement-dispatch` prepares tickets only, so drain waits
    for a slot itself and writes the brief; the spec is drain's claim already. The `drain
    bundle:` note goes up just before the prompt: it is what tells the next drain that the
    finish was started, so one is never started twice."""
    while drain_dispatch.await_slot(ctx):
        drain_shell.say(f"waiting: #{spec}'s finish, no room for a worker")
    host = drain_dispatch.ensure_host(ctx)
    drain_dispatch.ensure_run(ctx, spec)
    hand = drain_dispatch.host_prompt(
        ctx, [spec], FINISH_MODEL, finish_prompt(ctx, spec)
    )
    drain_shell.asked(
        ctx.tracker.comment,
        spec,
        drain_config.status(f"{drain_config.BUNDLE_NOTE} {spec}"),
    )
    drain_dispatch.hand_over(ctx, host, spec, hand)


def take(ctx, prog, spec, resumed):
    """The `Step` of `spec`. With nothing to work now, the spec is parked until
    another bundle has ended, since one may free a slice, and its line is said when it
    changed. `prog` is the drain's `Progress`."""
    step = next_bundle(ctx, spec, resumed, prog.ended, prog.refused)
    if step.number is None:
        prog.parked.add(spec)
        if prog.specs.get(spec) != step.why:
            drain_shell.say(f"spec: #{spec} {step.why}")
        prog.specs[spec] = step.why
        return step
    what = "its finish" if step.kind == drain_config.SPEC else f"slice #{step.number}"
    prog.specs[spec] = f"{what} started, not finished"
    return step


def after_bundle(spec, n, results):
    """Where `spec` stands once its slice `n`, or its finish (`n` the spec), has ended, until
    `next_bundle` reads it again: the summary's line of a drain that stops here."""
    how = results[0]["outcome"] if results else "handed to Chris"
    if n == spec:
        return f"its finish {how}"
    if any(spec in r["tickets"] for r in results or ()):
        return f"closed with its only slice #{n}"
    return f"slice #{n} {how}; the next drain takes the spec up from there"
