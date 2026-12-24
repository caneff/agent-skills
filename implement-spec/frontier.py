#!/usr/bin/env python3
"""The frontier of a ticket queue: `python3 implement-spec/frontier.py <owner/repo>
<label>` prints the open, unclaimed, dispatchable tickets split seven ways —

    unblocked   <n> <title>
    blocked     <n> <title>  (blocked by #a, #b)
    upstream    <n> <title>  (blocked by #a, landed on another spec's branch)
    unresolved  <n> <title>  (<why>)
    spec        <n> <title>  (a spec parent: dispatch with ... --spec <n> ...)
    slice       <n> <title>  (a slice of spec #<p>: hand off with ... --spec <p> ...)
    stranded    <n> <title>  (a slice whose spec is closed or in another repo)

Three sources, in order: the tracker's native dependencies where it has them
(`issue_dependencies_summary.blocked_by`, open blockers only, the live gate),
then the `## Blocked by` section grammar in the ticket body, then nothing —
and nothing is **unblocked**, as if the section said `None` (Chris's ruling
2026-11-28, #2060). A declaration this reader cannot resolve (declared twice,
unreadable, naming a ticket whose state cannot be read) stays **unresolved**.
Reads only.

Why silence is safe to read as None, and the grammar `body_grammar.py`
parses, are in `references/frontier.md`.
"""

import functools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import tracker as tracker_mod
import tracker_core
from body_grammar import (  # noqa: F401 (re-exported: importers read them here)
    AMBIGUOUS,
    HEADING,
    MalformedParent,
    blocked_by_section,
    key_line,
    section,
    section_blockers,
    unfenced,
    visible,
)
from frontier_fetch import (
    cross_repo_open,
    fetch_landed,
    fetch_parent,
    settled_listing,
)

CLAIMED_LABEL = tracker_core.CLAIMED_LABEL

# Labels that put a ticket off the frontier by its own nature rather than by
# a blocking relationship. `implement-dispatch` refuses each of them on the
# label alone (`flow/lane/src/bin/implement_dispatch/run/preflight.rs`), so
# a ticket carrying one is not work this reader may offer, however its
# blockers read.
# `needs-info` waits on grilling; reporting it as `unresolved` says "a human
# must determine this ticket's blocking state", which is the wrong question
# about it and costs a controller a decision it cannot act on.
# `in-progress` is refused too, and is handled as a claim instead: an
# assignee says the same thing without a label.
NON_DISPATCHABLE_LABELS = frozenset({"needs-info"})

# A spec parent is neither of those things. `implement-dispatch` refuses it
# in plain mode while naming the route that does take it,
# `drain --anchor <n>`, so it is dispatchable work in a different mode.
# Dropping it hides real work from the only reader that surfaces it, and
# calling it `unresolved` says a human must determine its blocking state
# when what it needs is a different verb. Both would be a lie about what the
# entry is, so it gets its own bucket.
SPEC_LABEL = "spec"


def _is_claimed(issue):
    return bool(issue.get("assignees")) or CLAIMED_LABEL in tracker_core.labels(issue)


def _is_non_dispatchable(issue):
    """A ticket no run may dispatch whatever its blockers say, because a
    label puts it out of reach. Read before any bucket is decided: the
    question a bucket answers does not apply to it."""
    return bool(tracker_core.labels(issue) & NON_DISPATCHABLE_LABELS)


def _native(issue):
    """`True`/`False` for blocked, or `None` when the tracker holds no
    dependency edges for this ticket. `total_blocked_by` counts every
    blocker and `blocked_by` the open ones, so a zero total is silence."""
    summary = issue.get("issue_dependencies_summary")
    if not isinstance(summary, dict):
        return None
    if not (summary.get("total_blocked_by") or 0):
        return None
    return bool(summary.get("blocked_by") or 0)


def _handoff(number):
    """The one command a spec is run by, for a spec parent's own
    entry and for each of its slices'."""
    return f"`drain --repo <checkout> --anchor {number}`"


def _stranded_reason(parent, repo):
    """Why a spec parent cannot run its slices, `""` when it can: it is in
    another repo (named with it, since a bare number is a different issue
    here), its repo or state could not be read, or it is closed. Given no
    `repo`, only the state is checked."""
    where = str(parent.get("repository_url") or "")
    if repo and not where:
        return (
            f"a slice of spec #{parent['number']}, whose repo could not be "
            "read: no dispatch verb is safe to copy"
        )
    if repo and not where.lower().endswith(f"/repos/{repo}".lower()):
        other = where.split("/repos/", 1)[-1]
        return (
            f"a slice of spec {other}#{parent['number']}, which is in another "
            "repo: remove the slice's `## Parent` line and sub-issue link, "
            "or run the spec there"
        )
    if parent.get("state") != "open":
        return (
            f"a slice of spec #{parent['number']}, which is closed or its "
            "state unread: reopen the spec or remove the slice's "
            "`## Parent` line and sub-issue link"
        )
    return ""


def _is_clear(name, stated):
    """Whether a ticket's own blocking state leaves it free to be handed off
    by a verb: unblocked, or silent. `blocked` outranks the verb, and a
    stated declaration this reader could not resolve is not silence."""
    return name == "unblocked" or (name == "unresolved" and not stated)


# The buckets `classify` fills, in the order `render` prints them.
BUCKETS = (
    "unblocked",
    "blocked",
    "upstream",
    "unresolved",
    "spec",
    "slice",
    "stranded",
)


def classify(
    issues,
    state_of,
    parent_of,
    landed_of=None,
    native_edges_of=None,
    repo=None,
    issue_of=None,
):
    """`{unblocked, blocked, upstream, unresolved, spec, slice, stranded}` over
    GitHub issue objects. `state_of(number) -> "open" | "closed" | None` reads a blocker's
    state; `None` means it could not be read, which is unresolved rather than
    a guess. `parent_of(ticket) -> issue | None` reads the ticket's parent
    issue, `None` being a ticket with no parent; it raises `TrackerError`
    for a parent that could not be read, which is unresolved too. A claimed
    ticket, a ticket carrying a non-dispatchable label, and anything that is
    really a PR, is in no bucket at all — each is off the frontier by its own
    nature, not by a blocking relationship.

    `landed_of(integration_branch) -> {numbers}` and
    `native_edges_of(ticket) -> {number or `owner/repo#N`: "open" | "closed"}`
    carry the landed-blocker rule,
    stated in `references/frontier.md`; either raises `TrackerError` when it
    cannot answer, and neither supplied means no blocker has landed.
    `native_edges_of` also answers a cross-repo ref in the body: without it
    such a ref is unresolved.
    `issue_of(number) -> issue` reads a blocker to find its own spec; without
    it nothing is `upstream`.

    `stranded` is a slice whose parent spec cannot run it: the spec is
    closed, or lives in a repo other than `repo`, where `implement-dispatch
    --spec <n>` would name a different issue. It carries no verb to copy,
    and drain names it instead of leaving it behind."""
    buckets = {name: [] for name in BUCKETS}

    def spec_of(issue):
        parent = parent_of(issue)
        if parent and SPEC_LABEL in tracker_core.labels(parent):
            return parent["number"]
        return None

    def landed_numbers(issue):
        """`(numbers, why)`: the blockers landed on the integration branch of
        this ticket's own parent spec. `why` names a lookup that failed, and the
        ticket then stays blocked with that reason in its entry."""
        if landed_of is None:
            return set(), ""
        try:
            spec = spec_of(issue)
            return (set() if spec is None else landed_of(f"spec-{spec}")), ""
        except tracker_core.TrackerError as exc:
            return set(), f" (landing lookup failed: {exc})"

    def landed_elsewhere(issue, open_blockers):
        """`({blocker: spec}, why)`: the open blockers that landed on the branch
        of a spec other than this ticket's own. `why` names a failed lookup."""
        found = {}
        if landed_of is None or issue_of is None:
            return found, ""
        try:
            own = spec_of(issue)
            for n in open_blockers:
                spec = spec_of(issue_of(n))
                if spec not in (None, own) and n in landed_of(f"spec-{spec}"):
                    found[n] = spec
        except tracker_core.TrackerError as exc:
            return {}, f" (landing lookup failed: {exc})"
        return found, ""

    def still_blocked(issue, entry, open_blockers, failed, foreign=()):
        """The bucket of a ticket with open blockers: `upstream` when every one
        landed on another spec's branch, else `blocked`, its entry naming any
        that did and any lookup that failed. `foreign` is the open blockers in
        another repo: no spec here frees them, so they keep it `blocked`."""
        found = {}
        if not failed:
            found, failed = landed_elsewhere(issue, open_blockers)
        landed = ", ".join(f"#{n} landed on spec-{s}" for n, s in found.items())
        if found and len(found) == len(open_blockers) and not foreign:
            entry["blockers"] = list(found)
            entry["why"] = (
                f"blocked by {landed}, not on this ticket's own spec branch: "
                "that spec's PR frees it"
            )
            return "upstream"
        if found:
            entry["elsewhere"] = landed
            entry["why"] += f"; {landed}"
        entry["why"] += failed
        if foreign:
            entry["why"] += "; blocked by " + ", ".join(
                f"{tracker_core.blocker_name(n)} (open)" for n in foreign
            )
        return "blocked"

    def native_open(issue, landed):
        """`(open native blockers not landed, why)`. The list is `None` when
        the blockers could not be read, or came back empty against a summary
        that counted an open one: an unknown blocker is not a met one. `why`
        then names which of the two happened (#1976), else it is empty."""
        try:
            listed = tracker_core.open_blockers(native_edges_of(issue))
        except tracker_core.TrackerError as exc:
            return None, f" (the native blocker list could not be read: {exc})"
        if not listed:
            return None, (
                " (the summary counts an open blocker but the blocker list listed none)"
            )
        # `landed` holds in-repo numbers: a blocker in another repo never matches
        return [n for n in listed if n not in landed], ""

    def rank(issue, entry):
        """`(bucket, stated)` from this ticket's blocking state alone.
        `stated` is whether the ticket said anything about blockers at all,
        not whether it said it was blocked: silence and an unreadable
        declaration are both `unresolved`, and the spec override below is
        the one caller that has to tell them apart."""
        native = _native(issue)
        held = None  # the native answer when it frees the ticket but names a landing
        if native is not None:
            entry["why"] = "native dependencies"
            if native and native_edges_of is not None:
                landed, failed = landed_numbers(issue)
                open_native, unread = native_open(issue, landed)
                if open_native == []:
                    entry["why"] += ", all landed on the integration branch"
                    native = False
                else:
                    foreign = [
                        n
                        for n in open_native or []
                        if tracker_core.is_foreign_blocker(n)
                    ]
                    local = [n for n in open_native or [] if n not in foreign]
                    bucket = still_blocked(issue, entry, local, failed, foreign)
                    entry["why"] += unread
                    if bucket == "blocked":
                        return bucket, True
                    held = bucket  # `upstream`: the body may still block it
            elif native:
                return "blocked", True
            # Native edges free the ticket (or only name another spec's
            # landing): the body's `Blocked by` still counts, as a union.
            body_entry = {"blockers": [], "why": ""}
            bucket, stated = body_rank(issue, body_entry)
            if bucket != "unblocked":
                entry.update(body_entry)
                return bucket, stated
            if stated:
                entry["why"] += "; " + body_entry["why"]
            return held or "unblocked", True
        return body_rank(issue, entry)

    def body_rank(issue, entry):
        """`(bucket, stated)` from the body's `Blocked by` alone."""
        stated = blocked_by_section(issue.get("body"))
        if stated is None:
            entry["why"] = (
                "no native dependencies and no `Blocked by` of any form, read as None"
            )
            return "unblocked", False
        if stated is AMBIGUOUS:
            entry["why"] = (
                "the ticket's `Blocked by` is declared more than "
                "once, so which one is its own is ambiguous"
            )
            return "unresolved", True
        references, why = section_blockers(stated, repo)
        if references is None:
            entry["why"] = why
            return "unresolved", True
        cross = [r for r in references if tracker_core.is_foreign_blocker(r)]
        foreign, unanswered = cross_repo_open(issue, cross, native_edges_of)
        if unanswered:
            entry["why"] = unanswered
            return "unresolved", True
        references = [r for r in references if r not in cross]
        entry["blockers"] = references
        states = [(n, state_of(n)) for n in references]
        unreadable = [n for n, state in states if state is None]
        if unreadable:
            entry["why"] = (
                "`Blocked by` names "
                + ", ".join(f"#{n}" for n in unreadable)
                + ", whose state could not be read"
            )
            return "unresolved", True
        open_blockers = [n for n, state in states if state == "open"]
        failed = ""
        if open_blockers:
            landed, failed = landed_numbers(issue)
            open_blockers = [n for n in open_blockers if n not in landed]
        if open_blockers or foreign:
            entry["blockers"] = open_blockers
            entry["why"] = "`Blocked by` names an open ticket"
            return still_blocked(issue, entry, open_blockers, failed, foreign), True
        entry["why"] = "`Blocked by` names only closed or landed tickets"
        return "unblocked", True

    for issue in sorted(issues, key=lambda i: i.get("number") or 0):
        if (
            issue.get("pull_request")
            or _is_claimed(issue)
            or _is_non_dispatchable(issue)
        ):
            continue
        entry = {
            "number": issue.get("number"),
            "title": issue.get("title"),
            "blockers": [],
            "why": "",
        }
        name, stated = rank(issue, entry)
        if SPEC_LABEL in tracker_core.labels(issue) and _is_clear(name, stated):
            # The prerequisites are checked *first*, so `blocked` outranks
            # `spec` on one entry: both are true claims, but only `spec`
            # carries a dispatch verb, and a controller copies lines like
            # that — onto a whole spec run over blocked work.
            #
            # An unreadable declaration stays `unresolved` for the same
            # reason. Silence is the case ruled into `spec`; a stated
            # prerequisite this reader could not resolve is not silence,
            # and an unknown prerequisite is not a met one.
            entry["blockers"] = []
            entry["why"] = "a spec parent: dispatch with " + _handoff(entry["number"])
            name = "spec"
        elif _is_clear(name, stated):
            # Same ordering as above: a blocked slice stays `blocked`, since
            # only `slice` carries a verb to copy. Silence is ruled in for
            # the reason it is for `spec` — the spec run orders its own
            # slices — and a parent that cannot be read is not "no parent".
            try:
                parent = parent_of(issue)
            except tracker_core.TrackerError as exc:
                entry["why"] = f"its parent could not be read ({exc})"
                name = "unresolved"
            else:
                if parent and SPEC_LABEL in tracker_core.labels(parent):
                    entry["blockers"] = []
                    entry["spec"] = parent["number"]
                    stranded = _stranded_reason(parent, repo)
                    entry["why"] = stranded or (
                        f"a slice of spec #{parent['number']}: hand off with "
                        + _handoff(parent["number"])
                        + ", never as its own ticket"
                    )
                    name = "stranded" if stranded else "slice"
        buckets[name].append(entry)
    return buckets


def frontier(repo, label, tracker=None):
    """`(repo, label) -> {bucket: entries}` over `BUCKETS`, read
    through `tracker` (default: `gh`). Each blocker's state is read once
    however many tickets name it, and so is each parent issue a `Part of`
    line names: slices of one spec share it. The sub-issue link call itself
    is one per ticket, which no cache shortens."""
    tracker = tracker or tracker_mod.GhTracker(repo)
    state_of = functools.cache(tracker.state)
    issue_of = functools.cache(tracker.issue)  # a failed read raises and is not kept
    landed = functools.cache(
        lambda integration_branch: fetch_landed(tracker, integration_branch)
    )
    parents = {}  # by ticket number; a failed read raises and is not kept

    def parent_of(ticket):
        n = ticket["number"]
        if n not in parents:
            parents[n] = fetch_parent(tracker, ticket, issue_of)
        return parents[n]

    edges = {}  # by ticket number, kept as `parents` is

    def native_edges_of(ticket):
        n = ticket["number"]
        if n not in edges:
            edges[n] = tracker.native_edges(ticket)
        return edges[n]

    return classify(
        settled_listing(tracker, label),
        state_of,
        parent_of,
        landed,
        native_edges_of,
        repo=repo,
        issue_of=issue_of,
    )


def render(buckets):
    lines = []
    for name in BUCKETS:
        for entry in buckets[name]:
            note = ""
            if name == "blocked":
                said = []
                if entry["blockers"]:
                    named = ", ".join(f"#{n}" for n in entry["blockers"])
                    said.append(f"blocked by {named}")
                if "elsewhere" in entry:
                    said.append(entry["elsewhere"])
                if said:
                    note = f"  ({'; '.join(said)})"
            elif name != "unblocked":
                note = f"  ({entry['why']})"
            lines.append(f"{name:<11} {entry['number']} {entry['title']}{note}")
    return "\n".join(lines)


def main(argv):
    if len(argv) != 3:
        print("usage: frontier.py <owner/repo> <label>", file=sys.stderr)
        return 2
    tracker = tracker_mod.GhTracker(argv[1])
    try:
        said = render(frontier(argv[1], argv[2], tracker))
        if not said:
            why = (
                "each open issue carrying it is claimed, `needs-info` or a PR"
                if tracker.issues(argv[2])
                else "no open issue carries it"
            )
            said = f"nothing on the frontier for label `{argv[2]}` in {argv[1]}: {why}"
    except tracker_core.TrackerError as exc:
        print(f"frontier.py: {exc}", file=sys.stderr)
        return 1
    print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
