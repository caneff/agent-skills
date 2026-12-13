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

Why silence is safe to read as None, and the grammar this parses, are in
`references/frontier.md`.
"""

import functools
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import tracker as tracker_mod

# An ATX heading whose text is exactly "Blocked by", any level, any case —
# `##` is what `/to-tickets` emits and what the grammar specifies.
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+blocked by[ \t]*:?[ \t]*$", re.IGNORECASE)
# The one heading rule every ticket reader uses: CommonMark's ATX heading,
# up to three spaces before the `#`. `closing_ticket` imports it and
# `closure` reads through `section`, rather than either carrying its own.
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+\S")
# The inline forms the tree also writes: `Blocked by: #7, #8` at the top of a
# /wayfinder child (docs/agents/issue-tracker.md), and `**Blocked by:** ...`
# in to-tickets' local ticket template. Anchored at the line start and
# allowing no `#` before the words, so a heading is never read as one of
# these and prose that merely says "blocked by #7" mid-sentence is not a
# declaration. All three allow at most three spaces of indent: four or more
# is an indented code block in CommonMark, a quotation and not a declaration.
_INLINE = re.compile(
    r"^ {0,3}(?![ \t])[*_]{0,2}[ \t]*blocked by[ \t]*:?[ \t]*[*_]{0,2}[ \t]*:?[ \t]*(.*)$",
    re.IGNORECASE,
)
# A bare `#NNN`. The lookbehind keeps `owner/repo#7` and `abc#7` out: a
# cross-repo reference is outside the grammar, and reading its tail as a
# local number would gate a ticket on an unrelated issue.
_REFERENCE = re.compile(r"(?<![0-9A-Za-z_/#-])#(\d+)")
# "None", however it is dressed: `None`, `- None`, `None — can start
# immediately.` The stated way to say a ticket has no blockers.
_NONE = re.compile(r"^[-*\s]*none\b", re.IGNORECASE)

# A fenced region — ``` or ~~~ — is quoted material, never a declaration.
# `to-tickets/SKILL.md` ships a fenced issue template containing a
# `## Blocked by` heading, and a ticket quoting the grammar carries one too;
# reading either as this ticket's own answer dispatches a worker on an
# example. The whole run is captured, not three characters, because
# CommonMark closes a fence only on the same character with a run at least
# as long: a ```` fence is exactly what quotes content that itself contains
# ```, and reading that inner line as the closer hands the rest of the
# quotation back to the reader as live document.
#
# CommonMark recognises a fence marker only at up to three spaces of
# indentation; four spaces or a tab is indented code, not a fence. A marker
# past that bound is quotation like any other indented line, and
# `visible()`'s own `_QUOTED` bound below already knows to drop it — this
# bound has to agree with that one, or a quoted fence with no matching
# closer swallows every real line after it, declaration included.
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")

CLAIMED_LABEL = tracker_mod.CLAIMED_LABEL

# Labels that put a ticket off the frontier by its own nature rather than by
# a blocking relationship. `implement-dispatch` refuses each of them on the
# label alone (`flow/lane/src/bin/implement_dispatch.rs`), so a ticket
# carrying one is not work this reader may offer, however its blockers read.
# `needs-info` waits on grilling; reporting it as `unresolved` says "a human
# must determine this ticket's blocking state", which is the wrong question
# about it and costs a controller a decision it cannot act on.
# `in-progress` is refused too, and is handled as a claim instead: an
# assignee says the same thing without a label.
NON_DISPATCHABLE_LABELS = frozenset({"needs-info"})

# A spec parent is neither of those things. `implement-dispatch` refuses it
# in plain mode while naming the route that does take it — a spec run,
# `--spec <n> --slots <k>` — so it is dispatchable work in a different mode.
# Dropping it hides real work from the only reader that surfaces it, and
# calling it `unresolved` says a human must determine its blocking state
# when what it needs is a different verb. Both would be a lie about what the
# entry is, so it gets its own bucket.
SPEC_LABEL = "spec"

# A slice is the other half of that verb. The spec parent need not carry the
# queried label — it may carry `spec` alone — so the parent never reaches
# this reader as a candidate, and its slices would read as ordinary
# unblocked tickets and be built one by one. The slice is found from its
# side: its parent, by the sub-issue endpoint or a `Part of #<n>` line,
# carries `spec`. `/to-tickets` writes it under a `## Parent` heading as
# `Part of [Spec: ...](https://github.com/<o>/<r>/issues/<n>).`, and a bare
# `#<n>` under that heading is the same declaration.
_PART_OF = re.compile(r"^ {0,3}Part of\b(?:\s+#(\d+)\b)?", re.IGNORECASE)
_PARENT_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+parent[ \t]*$", re.IGNORECASE)
_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)|https?://\S+")  # text and URL: not a bare #<n>
_ISSUE_LINK = r"https://github\.com/{repo}/issues/(\d+)\b"
# Any repo's issue, as a URL or `owner/repo#<n>`: on a `Part of` line that
# names none in this repo, it is a declaration this reader cannot resolve.
_ANY_ISSUE = re.compile(
    r"https://github\.com/[^/\s]+/[^/\s]+/issues/\d+|[\w.-]+/[\w.-]+#\d+"
)


def unfenced(lines):
    """Every line outside a fenced code block, as `(index, line)`."""
    fence = None
    for i, line in enumerate(lines):
        if fence is None:
            opener = _FENCE_OPEN.match(line)
            if opener:
                fence = opener.group(1)  # an opener may carry an info string
                continue
            yield i, line
            continue
        closer = _FENCE.match(line)  # a closer may not, per CommonMark
        if closer:
            run = closer.group(1)
            if run[0] == fence[0] and len(run) >= len(fence):
                fence = None


AMBIGUOUS = object()  # `blocked_by_section`'s answer to two declarations


# An indented code block or a blockquote line is quotation, whatever it
# says: four or more spaces or a tab of indent, or a `>` within three.
_QUOTED = re.compile(r"^(?: {4}|\t| {0,3}>)")


def visible(lines):
    """`unfenced` minus indented code and blockquote lines: what this ticket
    says in its own voice. One test for declaration detection and for the
    lines a section collects, so a quotation cannot be dropped from the one
    and still feed the other."""
    return [(i, line) for i, line in unfenced(lines) if not _QUOTED.match(line)]


# `- **Directive**: <value>` — a key in optional emphasis, then a colon. The
# colon may sit inside the emphasis (`**Directive:**`): that closing run is
# consumed whatever follows it, since the key's own emphasis is balanced and
# `**Directive:**`#include <path>`` is a valid line. A colon after the
# emphasis (`**Directive**:`) keeps a bold value's markers, `**Directive**:**x**`
# reading as the value `**x**`. One grammar for `closure.py` and
# `implement-spec/closing_ticket.py`: two copies drifted once.
_KEY = re.compile(
    r"^[ \t]*[-*+][ \t]*(?:"
    r"[*_]{1,2}(?P<inside>[A-Za-z][A-Za-z -]*?)[ \t]*:[*_]{1,2}"
    r"|[*_]{0,2}(?P<outside>[A-Za-z][A-Za-z -]*?)[*_]{0,2}[ \t]*:"
    r")[ \t]*(?P<value>.*?)[ \t]*$"
)


def key_line(line):
    """`(key, value)` for a `- **Key**: value` line, the key stripped and
    lowercased and the value stripped, or `None` when the line is no key."""
    match = _KEY.match(line)
    if not match:
        return None
    key = match.group("inside") or match.group("outside")
    return key.strip().lower(), match.group("value").strip()


def sections(lines, heading_re):
    """The text under every heading in `lines` (`visible()` output) that
    `heading_re` matches, in order: the lines up to the next heading of any
    level, stripped. The section reader `section` and `blocked_by_section`
    share."""
    found = []
    for pos, (_, line) in enumerate(lines):
        if not heading_re.match(line):
            continue
        body = []
        for _, rest in lines[pos + 1 :]:
            if HEADING.match(rest):
                break
            body.append(rest)
        found.append("\n".join(body).strip())
    return found


def section(text, heading_re):
    """The lines under the first visible heading `heading_re` matches, up to
    the next heading, or `None` when the document has no such heading —
    silence, which is not an empty section."""
    found = sections(visible((text or "").splitlines()), heading_re)
    return found[0] if found else None


def blocked_by_section(body):
    """What the ticket states about its blockers, or `None` when it states
    nothing at all — a ticket that never mentions the relationship is not a
    ticket that says it has none. `AMBIGUOUS` when it states it more than
    once: which one is the ticket's own cannot be told from the text, and a
    quotation of another ticket's declaration reads the same as the real one.

    Three written forms, the section listed first as the canonical one
    `/to-tickets` emits: the lines under a `## Blocked by` heading up to the
    next heading of any level, or the rest of an inline `Blocked by:` /
    `**Blocked by:**` line in the preamble. Every visible occurrence of
    either form is one declaration."""
    lines = visible((body or "").splitlines())
    answers = sections(lines, _HEADING)
    for _, line in lines:
        if HEADING.match(line):
            break
        inline = _INLINE.match(line)
        if inline:
            answers.append(inline.group(1).strip())
    if len(answers) > 1:
        return AMBIGUOUS
    return answers[0] if answers else None


def section_blockers(section):
    """`(references, why)` for one section's text: the `#NNN` numbers it
    names, or `None` references plus the reason when the section says
    nothing this grammar can read."""
    if not section:
        return None, "the ticket's `Blocked by` states nothing"
    references = [int(n) for n in _REFERENCE.findall(section)]
    if references:
        return list(dict.fromkeys(references)), None
    if _NONE.match(section):
        return [], None
    return None, "`Blocked by` names no `#NNN` and does not say None"


def _is_claimed(issue):
    return bool(issue.get("assignees")) or CLAIMED_LABEL in tracker_mod.labels(issue)


def _is_non_dispatchable(issue):
    """A ticket no run may dispatch whatever its blockers say, because a
    label puts it out of reach. Read before any bucket is decided: the
    question a bucket answers does not apply to it."""
    return bool(tracker_mod.labels(issue) & NON_DISPATCHABLE_LABELS)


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
    """The one verb a spec run is dispatched by, for a spec parent's own
    entry and for each of its slices'."""
    return f"`implement-dispatch --spec {number} --slots <k>`"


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
    native_blockers_of=None,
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
    `native_blockers_of(ticket) -> [numbers]` carry the landed-blocker rule,
    stated in `references/frontier.md`; either raises `TrackerError` when it
    cannot answer, and neither supplied means no blocker has landed.
    `issue_of(number) -> issue` reads a blocker to find its own spec; without
    it nothing is `upstream`.

    `stranded` is a slice whose parent spec cannot run it: the spec is
    closed, or lives in a repo other than `repo`, where `implement-dispatch
    --spec <n>` would name a different issue. It carries no verb to copy,
    and drain names it instead of leaving it behind."""
    buckets = {name: [] for name in BUCKETS}

    def landed_numbers(issue):
        """`(numbers, why)`: the blockers landed on the integration branch of
        this ticket's own parent spec. `why` names a lookup that failed, and the
        ticket then stays blocked with that reason in its entry."""
        if landed_of is None:
            return set(), ""
        try:
            parent = parent_of(issue)
            if not parent or SPEC_LABEL not in tracker_mod.labels(parent):
                return set(), ""
            return landed_of(f"spec-{parent['number']}"), ""
        except tracker_mod.TrackerError as exc:
            return set(), f" (landing lookup failed: {exc})"

    def spec_of(issue):
        parent = parent_of(issue)
        if parent and SPEC_LABEL in tracker_mod.labels(parent):
            return parent["number"]
        return None

    def landed_elsewhere(issue, open_blockers):
        """`({blocker: spec}, why)` when every open blocker landed on the branch
        of a spec that is not this ticket's own, else `(None, why)`: the ticket
        is still blocked, and `why` names a lookup that failed."""
        if landed_of is None or issue_of is None or not open_blockers:
            return None, ""
        try:
            own = spec_of(issue)
            found = {}
            for n in open_blockers:
                spec = spec_of(issue_of(n))
                if spec in (None, own) or n not in landed_of(f"spec-{spec}"):
                    return None, ""
                found[n] = spec
        except tracker_mod.TrackerError as exc:
            return None, f" (landing lookup failed: {exc})"
        return found, ""

    def upstream(entry, found):
        entry["blockers"] = list(found)
        entry["why"] = (
            "blocked by "
            + ", ".join(f"#{n} landed on spec-{s}" for n, s in found.items())
            + ", not on this ticket's own spec branch: that spec's PR frees it"
        )
        return "upstream", True

    def native_open(issue, landed):
        """`(open native blockers not landed, why)`. The list is `None` when
        the blockers could not be read, or came back empty against a summary
        that counted an open one: an unknown blocker is not a met one. `why`
        then names which of the two happened (#1976), else it is empty."""
        try:
            listed = native_blockers_of(issue)
        except tracker_mod.TrackerError as exc:
            return None, f" (the native blocker list could not be read: {exc})"
        if not listed:
            return None, (
                " (the summary counts an open blocker but the blocker list listed none)"
            )
        return [n for n in listed if n not in landed], ""

    def rank(issue, entry):
        """`(bucket, stated)` from this ticket's blocking state alone.
        `stated` is whether the ticket said anything about blockers at all,
        not whether it said it was blocked: silence and an unreadable
        declaration are both `unresolved`, and the spec override below is
        the one caller that has to tell them apart."""
        native = _native(issue)
        if native is not None:
            entry["why"] = "native dependencies"
            if native and native_blockers_of is not None:
                landed, failed = landed_numbers(issue)
                open_native, unread = native_open(issue, landed)
                if open_native == []:
                    entry["why"] += ", all landed on the integration branch"
                    native = False
                else:
                    found, other = landed_elsewhere(issue, open_native)
                    if found:
                        return upstream(entry, found)
                    entry["why"] += failed + unread + (other if other != failed else "")
            return ("blocked" if native else "unblocked"), True
        section = blocked_by_section(issue.get("body"))
        if section is None:
            entry["why"] = (
                "no native dependencies and no `Blocked by` of any form, read as None"
            )
            return "unblocked", False
        if section is AMBIGUOUS:
            entry["why"] = (
                "the ticket's `Blocked by` is declared more than "
                "once, so which one is its own is ambiguous"
            )
            return "unresolved", True
        references, why = section_blockers(section)
        if references is None:
            entry["why"] = why
            return "unresolved", True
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
        if open_blockers:
            found, other = landed_elsewhere(issue, open_blockers)
            if found:
                return upstream(entry, found)
            failed += other if other != failed else ""
            entry["blockers"] = open_blockers
            entry["why"] = "`Blocked by` names an open ticket" + failed
            return "blocked", True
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
        if SPEC_LABEL in tracker_mod.labels(issue) and _is_clear(name, stated):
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
            except tracker_mod.TrackerError as exc:
                entry["why"] = f"its parent could not be read ({exc})"
                name = "unresolved"
            else:
                if parent and SPEC_LABEL in tracker_mod.labels(parent):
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


_CLOSES = re.compile(r"^[ \t]*Closes[ \t]+#(\d+)[ \t]*$", re.IGNORECASE | re.MULTILINE)


def fetch_landed(tracker, integration_branch):
    """The ticket numbers whose PR merged into `integration_branch`: each
    merged PR's bare `Closes #<n>` body lines, which a clump's PR carries
    once per ticket. GitHub's own closing references stay empty for a PR
    into a non-default branch, so the body is the record. Raises
    `TrackerError` when the list cannot be read."""
    return {
        int(n)
        for body in tracker.merged_bodies(integration_branch)
        for n in _CLOSES.findall(body)
    }


def fetch_parent(tracker, ticket, issue_of=None):
    """The parent issue of `ticket`, `None` when it has none. The tracker's
    sub-issue link first; none there means the body's parent line
    (`_parent_number`) is the fallback the tree writes where sub-issues are
    not enabled. Any other failure raises `TrackerError`: a call that did
    not answer is not an answer of "no parent". `issue_of` reads the issue a
    body line names (default `tracker.issue`)."""
    link = tracker.parent_link(ticket)
    if link is not None:
        return link
    parent = _parent_number(ticket.get("body") or "", tracker.repo)
    return None if parent is None else (issue_of or tracker.issue)(parent)


class MalformedParent(tracker_mod.TrackerError):
    """A ticket's own parent declaration that `_parent_number` cannot resolve: the ticket is
    malformed, as opposed to a call that did not answer (a plain `TrackerError`, which a caller
    may retry)."""


def _parent_number(body, repo):
    """The parent issue number a ticket body declares in this repo, or `None`:
    a `Part of #<n>` line, a `Part of [..](<this repo's issue URL>)` line, or
    the first `#<n>` / this repo's issue URL under a `## Parent` heading.

    A `## Parent` section that names no such issue — empty, prose, another
    repo's link — raises `TrackerError`: a declaration this reader cannot
    resolve is not "no parent". `None` under it, as `Blocked by` says it, is
    no parent. A `Part of` line outside the heading that names another
    repo's issue and none in this one raises too; a `Part of` line naming no
    issue at all is prose.

    `flow/lane/src/bin/implement_dispatch.rs` `body_parent` reads the same
    grammar and names the same number; a change to one is a change to both.
    Its doc states where its "no number" answers differ from this one's.
    """
    link = re.compile(_ISSUE_LINK.format(repo=re.escape(repo)), re.IGNORECASE)
    in_parent = False
    unread = None  # the `## Parent` section's text while it names nothing
    foreign = None  # a `Part of` line naming only another repo's issue
    for _, line in visible(body.splitlines()):
        part = _PART_OF.match(line)
        if part and part.group(1):
            return int(part.group(1))
        if HEADING.match(line):
            in_parent = bool(_PARENT_HEADING.match(line))
            if in_parent and unread is None:
                unread = ""
            continue
        found = link.search(line)
        if found and (part or in_parent):
            return int(found.group(1))
        if part and not in_parent and foreign is None and _ANY_ISSUE.search(line):
            foreign = line.strip()
        if in_parent:
            ref = _REFERENCE.search(_LINK.sub("", line))
            if ref:
                return int(ref.group(1))
            unread += line.strip() + " "
    if unread is not None and not _NONE.match(unread):
        raise MalformedParent(
            f"`## Parent` names no issue in {repo}"
            + (f": {unread.strip()[:80]}" if unread.strip() else "")
        )
    if foreign is not None:
        raise MalformedParent(f"`Part of` names no issue in {repo}: {foreign[:80]}")
    return None


# Pause between the two listing reads: the lag #1897 saw was seconds long,
# so an immediate second read could meet the same stale listing.
# `FRONTIER_SETTLE_SECONDS` lets a test shorten it (drain's suite does, #1954:
# the pause cost every drain case 3 s per frontier read, ~17 min for the file).
SETTLE_SECONDS = float(os.environ.get("FRONTIER_SETTLE_SECONDS", 3.0))


def settled_listing(tracker, label):
    """The queue's issues, read twice (#1897): a listing taken right after a
    label edit has dropped a clear ticket from every bucket, then listed it
    seconds later. The reads are `SETTLE_SECONDS` apart. The second read wins for every ticket it lists. A ticket
    only the first listed is read on its own: it stays when still open and
    carrying `label`, and is dropped when it left the queue between the
    reads. A read that fails raises, so an unreadable ticket is never an
    absent one."""
    first = tracker.issues(label)
    time.sleep(SETTLE_SECONDS)
    second = tracker.issues(label)
    listed = {i["number"] for i in second}
    kept = list(second)
    for issue in first:
        if issue["number"] in listed:
            continue
        now = tracker.issue(issue["number"])
        state = now.get("state")
        if state not in ("open", "closed"):
            raise tracker_mod.TrackerError(
                f"issue #{issue['number']}: re-read answered state {state!r}"
            )
        if state == "open" and label in tracker_mod.labels(now):
            kept.append(now)
    return sorted(kept, key=lambda i: i["number"])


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
    return classify(
        settled_listing(tracker, label),
        state_of,
        lambda ticket: fetch_parent(tracker, ticket, issue_of),
        landed,
        tracker.native_blockers,
        repo=repo,
        issue_of=issue_of,
    )


def render(buckets):
    lines = []
    for name in BUCKETS:
        for entry in buckets[name]:
            note = ""
            if name == "blocked":
                if entry["blockers"]:
                    note = (
                        "  (blocked by "
                        + ", ".join(f"#{n}" for n in entry["blockers"])
                        + ")"
                    )
            elif name != "unblocked":
                note = f"  ({entry['why']})"
            lines.append(f"{name:<11} {entry['number']} {entry['title']}{note}")
    return "\n".join(lines)


def main(argv):
    if len(argv) != 3:
        print("usage: frontier.py <owner/repo> <label>", file=sys.stderr)
        return 2
    try:
        buckets = frontier(argv[1], argv[2])
    except tracker_mod.TrackerError as exc:
        print(f"frontier.py: {exc}", file=sys.stderr)
        return 1
    print(
        render(buckets)
        or f"nothing on the frontier for label `{argv[2]}` in {argv[1]}: no open "
        "issue carries it, or each one is claimed, `needs-info` or a PR"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
