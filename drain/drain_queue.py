"""The frontier and queue read: what is ready and what is passed over. The contract:
`drain/CONTRACT.md`.
"""

import collections
import sys
import time
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_errors
import drain_shell
import drain_slices
import frontier
import tracker_core


def read_frontier(ctx, retry=True):
    """`read_queue`, read once more after `FRONTIER_RETRY_SECONDS` when the
    queue came back empty (GitHub's label listing lags a relabel). A queue
    that is still empty is the answer: one retry, never a loop."""
    got = read_queue(ctx)
    if retry and not got[0]:
        time.sleep(drain_config.FRONTIER_RETRY_SECONDS)
        got = read_queue(ctx)
    return got


def read_queue(ctx):
    """`(queue, waiting, stranded, passed, behind)`. `queue` is
    `[(number, title, kind)]`: the unblocked
    ready tickets and the clear spec parents, oldest first; the anchor is the
    first. A slice is neither: it is built when its spec anchors. `waiting` is
    the numbers of specs that have a ready slice and are not in the queue
    (not ready-for-agent, claimed, blocked), which drain cannot start.
    `stranded` is `[(number, why)]`: slices whose spec is closed or in another
    repo, which no spec can anchor (#1485). `passed` is `[(number, why)]`:
    the other open ready tickets, which a drain passes over (human-held,
    claimed, blocked, unresolved, or carrying a non-dispatchable label). `behind` is
    `{spec: [upstream spec]}` for each queued spec that waits on another (#2166). The one read
    also releases each handed-over ticket's kept workspace (`release_handed`, #2317): it needs
    this READY listing, and a second read would shift the label-lag count the retry relies on."""
    listing = drain_shell.asked(ctx.tracker.issues, drain_config.READY)
    drain_claims.release_handed(
        ctx, listing
    )  # before the frontier reads which workspaces are kept
    issues = {i["number"]: i for i in listing}
    try:
        buckets = frontier.frontier(
            ctx.repo, drain_config.READY, tracker=Listed(ctx.tracker, listing)
        )
    except tracker_core.TrackerError as exc:
        raise drain_errors.DrainError(f"frontier: {exc}") from exc
    queue = [
        (t["number"], t["title"], kind)
        for kind, bucket in (
            (drain_config.TICKET, "unblocked"),
            (drain_config.SPEC, "spec"),
        )
        for t in buckets[bucket]
    ]
    queue = sorted(
        (
            t
            for t in queue
            if drain_config.HUMAN not in drain_shell.labels_of(issues[t[0]])
        ),
        key=lambda t: t[0],
    )
    specs = {n for n, _, k in queue if k == drain_config.SPEC}
    if drain_config.backend_of(ctx) == drain_config.AGY:
        barren = dict.fromkeys(specs, drain_config.SPEC_AGY_REASON)
        queue = [t for t in queue if t[0] not in barren]
        behind = {}
    else:
        barren = human_held_specs(ctx, specs)
        barren.update(barren_specs(ctx, issues, buckets, specs - set(barren)))
        queue = [t for t in queue if t[0] not in barren]
        queue, held, behind = order_by_upstream_specs(ctx, issues, buckets, queue)
        barren.update(held)
    waiting = (
        {t["spec"] for t in buckets["slice"]} - {t[0] for t in queue} - set(barren)
    )
    stranded = [(t["number"], t["why"]) for t in buckets["stranded"]]
    return (
        queue,
        sorted(waiting),
        stranded,
        sorted(passed_over(ctx, issues, buckets) + list(barren.items())),
        behind,
    )


def barren_specs(ctx, issues, buckets, specs):
    """`{spec: why}` for each of `specs` (clear spec parents) with no unblocked slice on the
    frontier, so drain would claim it with nothing to build (#1974). A spec whose slices have
    all landed on its branch is not one: its finish is left, which Chris readied again after it
    was handed over. The `why` names the spec's blocked slices
    and their blockers when their parents can be read; a read that fails only shortens it, and
    never keeps a barren spec in the queue."""
    ready = {t["spec"] for t in buckets["slice"]}
    barren = [n for n in sorted(specs) if n not in ready]
    if not barren:
        return {}
    blocked = {
        t["number"]: (name, t)
        for name in ("blocked", "upstream", "unresolved")
        for t in buckets[name]
    }
    held, unread = {n: [] for n in barren}, []
    for n, (name, entry) in blocked.items():
        try:
            parent = frontier.fetch_parent(ctx.tracker, issues[n])
        except tracker_core.TrackerError:
            unread.append(n)
            continue
        if parent and parent["number"] in held:
            held[parent["number"]].append((n, name, entry))
    why = {}
    for spec in barren:
        named = "; ".join(
            f"#{n} "
            + held_reason(
                name, e, native_blockers(ctx, issues[n]) if name == "blocked" else ()
            )
            for n, name, e in held[spec]
        )
        if named:
            why[spec] = f"spec with no dispatchable slice: {named}"
            continue
        none = (
            "spec with no dispatchable slice found (the parent of "
            + drain_shell.refs(unread)
            + " could not be read, so its blocked slices are not named)"
            if unread
            else "spec with no dispatchable slice (it has no ready slice)"
        )
        try:
            left, landed = drain_slices.unlanded(ctx, spec)
        except drain_errors.DrainError as exc:
            why[spec] = f"{none}; whether its finish is due could not be read: {exc}"
            continue
        if left or not landed:
            why[spec] = none
    return why


def upstream_specs(ctx, issues, buckets, specs):
    """`({spec: {upstream spec: [blocked slice]}}, {spec: why})` for each of `specs` (clear spec
    parents). The first maps a spec with a blocked slice that waits on a slice of another spec
    merged into that spec's integration branch and not yet on main (#2166): such a blocker is
    open until its spec's PR lands, and only a run of that spec lands it. The second names each
    spec whose blockers could not be read, so it is held and never anchored unchecked. A blocked
    ticket whose own parent declaration is malformed is skipped, as `barren_specs` does: it is
    not a slice of any queued spec, and one malformed ticket must not hold them all. A parent
    read that did not answer stops the drain (`DrainError`), as `human_held_specs` does (#2301)."""
    out, failed, parents, landed = {}, {}, {}, {}
    if not specs:
        return out, failed

    def parent_spec(issue):
        parent = frontier.fetch_parent(ctx.tracker, issue)
        return (
            parent["number"]
            if parent and frontier.SPEC_LABEL in tracker_core.labels(parent)
            else None
        )

    for t in [*buckets["blocked"], *buckets["upstream"]]:
        issue = issues[t["number"]]
        try:
            spec = parent_spec(issue)
        except tracker_core.TrackerError as exc:
            if drain_errors.is_malformed_parent(exc):
                continue
            raise drain_errors.DrainError(f"parent of #{t['number']}: {exc}") from exc
        if spec not in specs or spec in failed:
            continue
        try:
            for b in t["blockers"] or ctx.tracker.native_blockers(issue):
                if tracker_core.is_foreign_blocker(b):
                    continue  # it lives in another repo: no spec here to walk to
                if b not in parents:
                    parents[b] = parent_spec(ctx.tracker.issue(b))
                up = parents[b]
                if up is None or up == spec:
                    continue
                if up not in landed:
                    landed[up] = frontier.fetch_landed(
                        ctx.tracker, drain_slices.branch_of(up, drain_config.SPEC)
                    )
                if b in landed[up]:
                    slices = out.setdefault(spec, {}).setdefault(up, [])
                    if t["number"] not in slices:
                        slices.append(t["number"])
        except tracker_core.TrackerError as exc:
            failed[spec] = (
                f"spec whose slice #{t['number']} could not be checked against other specs' "
                f"branches: {exc}"
            )
    return out, failed


def order_by_upstream_specs(ctx, issues, buckets, queue):
    """`(queue, held, behind)`: `queue` with each spec behind the specs its blocked slices wait on
    (`upstream_specs`), `{spec: why}` for each spec dropped from it (its blockers could not
    be read, or an upstream spec cannot be anchored: not in the queue, held itself, in a cycle,
    or with a kept workspace, which `anchors` skips), and `{spec: [upstream spec]}` for each
    spec left in the queue behind another (#2301)."""
    specs = {n for n, _, k in queue if k == drain_config.SPEC}
    up, failed = upstream_specs(ctx, issues, buckets, specs)
    open_specs = {
        n for n, _, k in drain_claims.anchors(ctx, queue) if k == drain_config.SPEC
    }
    ok = {}

    def startable(n, trail=()):
        if n not in ok:
            ok[n] = (
                n not in trail
                and n not in failed
                and all(
                    u in open_specs and startable(u, (*trail, n)) for u in up.get(n, {})
                )
            )
        return ok[n]

    def why_not(u):
        if u not in specs:
            return "it is not in the queue (not ready, claimed, blocked or held)"
        if u not in open_specs:
            return "its workspace is kept"
        return "it is held itself or in a cycle"

    held = dict(failed)
    for n in sorted(specs - set(failed)):
        if not startable(n):
            held[n] = "; ".join(
                f"{'slice' if len(sl) == 1 else 'slices'} {drain_shell.refs(sl)} wait on spec #{u} "
                f"(branch {drain_slices.branch_of(u, drain_config.SPEC)}), merged there and not on main, and "
                f"spec #{u} cannot be anchored: {why_not(u)}"
                for u, sl in sorted(up[n].items())
                if not (u in open_specs and startable(u))
            )
    first, seen = [], set()

    def emit(t):
        if t[0] in seen or t[0] in held:
            return
        seen.add(t[0])
        for u in sorted(up.get(t[0], {})):
            emit(next(x for x in queue if x[0] == u))
        first.append(t)

    for t in queue:
        emit(t)
    return first, held, {n: sorted(u) for n, u in up.items() if n not in held and u}


def human_held_specs(ctx, specs):
    """`{spec: why}` for each of `specs` (clear spec parents) with an open slice that waits on
    Chris: a `ready-for-human` slice's PR needs Chris's merge (#2006), and a `needs-info` slice
    cannot be built yet (#2333). Slices are serial, so the spec would stop at either. One that
    has landed on the spec's branch holds nothing, whatever label Chris left on it.
    Read from each label's listing, not the frontier: such a slice usually lacks
    `ready-for-agent`, and a blocked one waits in a frontier bucket that a landing unblocks mid-drain.
    A read that fails stops the drain, since a spec not known to be clear of such a slice must
    not anchor. A `needs-info` issue whose own parent line is malformed is skipped, as
    `upstream_specs` skips one: with no sub-issue link it is no queued spec's slice, and one
    rough draft must not stop every drain."""
    if not specs:
        return {}
    whys = collections.defaultdict(list)
    # (label, whether a malformed parent line is skipped rather than a stop)
    for label, skips_malformed in (
        (drain_config.HUMAN, False),
        (drain_config.NEEDS_INFO, True),
    ):
        held = collections.defaultdict(list)
        try:
            for issue in ctx.tracker.issues(label):
                if issue.get("pull_request"):
                    continue
                try:
                    parent = frontier.fetch_parent(ctx.tracker, issue)
                except tracker_core.TrackerError as exc:
                    if skips_malformed and drain_errors.is_malformed_parent(exc):
                        continue
                    raise
                if parent and parent["number"] in specs:
                    held[parent["number"]].append(issue["number"])
            for spec, ns in held.items():
                branch = drain_slices.branch_of(spec, drain_config.SPEC)
                held[spec] = sorted(
                    set(ns) - frontier.fetch_landed(ctx.tracker, branch)
                )
        except tracker_core.TrackerError as exc:
            raise drain_errors.DrainError(f"{label} slices: {exc}") from exc
        for spec, ns in held.items():
            if not ns:
                continue
            whys[spec].append(
                f"slice #{ns[0]} is {label}"
                if len(ns) == 1
                else f"slices {', '.join(f'#{n}' for n in ns)} are {label}"
            )
    return {spec: "; ".join(why) for spec, why in whys.items()}


def native_blockers(ctx, issue):
    """The open native blockers of `issue` (a foreign one as `owner/repo#N`), `()` when the tracker
    cannot list them: the reason then stays unnamed, not wrong."""
    try:
        return ctx.tracker.native_blockers(issue)
    except tracker_core.TrackerError:
        return ()


class Listed:
    """`inner` with `issues(label)` answering the one listing drain already read, so the frontier
    classifies the very issues `passed_over` names rather than a second read that could differ.
    Every other call goes to `inner`, which is never changed."""

    def __init__(self, inner, listing):
        self._inner, self._listing = inner, listing

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def issues(self, label):
        return list(self._listing)


UNRESOLVED = "blocker state unresolved:"  # opens `held_reason`'s wording for an `unresolved` entry


def held_reason(bucket, entry, native=()):
    """Why a `blocked`, `upstream` or `unresolved` frontier entry is held, the
    one wording `passed_over` and `barren_specs` share. `native` is the open native blockers read for an entry whose
    own list is empty (a native dependency)."""
    if bucket == "unresolved":
        return f"{UNRESOLVED} {entry['why']}"
    named = entry["blockers"] or list(native)
    if named:
        return "blocked by " + ", ".join(tracker_core.blocker_name(n) for n in named)
    return f"blocked: {entry['why']}"


def passed_over(ctx, issues, buckets):
    """`[(number, why)]` for each open ready ticket that is not in the queue and
    not a slice (its spec anchors it, or `waiting:` / `stranded:` name it)."""
    why = {}
    for name in ("blocked", "upstream", "unresolved"):
        for t in buckets[name]:
            # only an entry with no listed blocker is held by a native dependency
            unlisted = name == "blocked" and not t["blockers"]
            native = native_blockers(ctx, issues[t["number"]]) if unlisted else ()
            why[t["number"]] = held_reason(name, t, native)
    placed = {t["number"] for bucket in buckets.values() for t in bucket}
    for n, issue in issues.items():
        labels = drain_shell.labels_of(issue)
        if issue.get("pull_request") or (
            n in placed and n not in why and drain_config.HUMAN not in labels
        ):
            continue
        if drain_config.HUMAN in labels:
            why[n] = drain_config.HUMAN
        elif n not in why:
            held = labels & frontier.NON_DISPATCHABLE_LABELS
            if drain_config.CLAIMED in labels:
                why[n] = f"claimed ({drain_config.CLAIMED})"
            elif issue.get("assignees"):
                why[n] = "claimed (assigned)"
            elif held:
                why[n] = f"label {', '.join(sorted(held))}"
            else:
                why[n] = "left off the frontier, reason not read"
    return sorted(why.items())
