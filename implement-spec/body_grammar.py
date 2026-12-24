"""The Markdown grammar of a ticket body, the part of the frontier reader that
needs no tracker but `TrackerError`: fences and quotation (`unfenced`,
`visible`), headed sections, `- **Key**: value` lines, the `Blocked by`
declaration and the parent declaration. `frontier.py` re-exports the names
other modules import from it.

The grammar is stated in `references/frontier.md`.
`flow/lane/src/ticket_body.rs` ports the blocked-by half of it.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import tracker_core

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


# A bare `#NNN`. The lookbehind keeps `owner/repo#7` and `abc#7` out:
# reading a cross-repo reference's tail as a local number would gate a ticket
# on an unrelated issue.
_REFERENCE = re.compile(r"(?<![0-9A-Za-z_/#-])#(\d+)")


# Another repo's issue. Only the ticket's native edge to it can answer it, so
# the reader is handed the whole name and never the bare number.
_FOREIGN = re.compile(r"[0-9A-Za-z_.-]+/[0-9A-Za-z_.-]+#[0-9]+")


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


# A slice is a ticket a spec run hands out (`frontier.py`'s `slice` bucket). The spec parent need not carry the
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
    r"https://github\.com/[^/\s]+/[^/\s]+/issues/\d+|" + _FOREIGN.pattern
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
# reading as the value `**x**`. `implement-spec/closing_ticket.py`
# reads it too: two copies drifted once.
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


def section_blockers(section, repo=None):
    """`(references, why)` for one section's text: each `#NNN` it names as a
    number, then each cross-repo `owner/repo#NNN` as written (the two forms
    `tracker_core.is_foreign_blocker` tells apart). One that names `repo`, the
    ticket's own, in any case is its number. `None` references plus the reason
    when the section says nothing this grammar can read. `flow/lane/src/ticket_body.rs`
    `section_blockers` ports it; a change to one is a change to both."""
    if not section:
        return None, "the ticket's `Blocked by` states nothing"
    references = [int(n) for n in _REFERENCE.findall(section)]
    for ref in _FOREIGN.findall(section):
        slug, number = ref.split("#")
        own = repo is not None and slug.lower() == repo.lower()
        references.append(int(number) if own else ref)
    if references:
        return list(dict.fromkeys(references)), None
    if _NONE.match(section):
        return [], None
    return (
        None,
        "`Blocked by` names no `#NNN` or `owner/repo#NNN` and does not say None",
    )


class MalformedParent(tracker_core.TrackerError):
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

    `flow/lane/src/bin/implement_dispatch/base/mod.rs` `body_parent` reads
    the same grammar and names the same number; a change to one is a change
    to both. Its doc states where its "no number" answers differ from this
    one's.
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
