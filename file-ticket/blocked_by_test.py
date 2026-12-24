"""`/file-ticket`'s issue template, classified by `implement-spec/frontier.py`, its reader.

A ticket the skill files must land in `unblocked` or `blocked`, never `unresolved` (a
cross-repo blocker reads `unresolved` until its native edge exists): on `agent-skills`
seven of the eight unresolved `ready-for-agent` tickets on 2026-09-20 were filed ad hoc
during builds, each costing a controller a decision by hand.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "file-ticket" / "SKILL.md"

sys.path.insert(0, str(ROOT / "implement-spec"))
import frontier as F

TEMPLATE = re.compile(r"--body \"\$\(cat <<'EOF'\n(?P<body>.*?)\nEOF\n", re.DOTALL)

BODY = (
    "The label mapping and the tracker doc name different defaults, so a "
    "filer picks one by eye. `docs/agents/triage-labels.md`, grep "
    "`needs-triage`.\n\nFiled from a review of PR #906."
)


def template():
    found = TEMPLATE.search(SKILL.read_text())
    assert found, "file-ticket/SKILL.md has no `gh issue create` body heredoc"
    return found.group("body")


def filed(body):
    return template().replace("<body>", body)


def classify(body, states=None, deps=None):
    """The frontier reader's bucket for this filed ticket. No native dependency data by
    default: the fallback grammar is what the body has to satisfy."""
    states = states or {}
    issue = {
        "number": 42,
        "title": "a filed finding",
        "body": body,
        "assignees": [],
        "labels": [{"name": "ready-for-agent"}],
    }
    if deps:
        issue["issue_dependencies_summary"] = deps
    buckets = F.classify([issue], lambda n: states.get(n), lambda ticket: None)
    named = [name for name, entries in buckets.items() if entries]
    return named[0] if named else "no bucket"


NONE_LINE = "- None — can start immediately."


def blocked_body():
    return filed(BODY).replace(NONE_LINE, "- #890")


def cross_repo_body():
    return filed(BODY).replace(NONE_LINE, "- caneff/sudokumaker#906")


def test_template_as_shipped_is_unblocked():
    assert classify(filed(BODY)) == "unblocked"


def test_one_open_blocker_blocks():
    assert classify(blocked_body(), {890: "open"}) == "blocked"


def test_blocker_since_closed_is_unblocked():
    assert classify(blocked_body(), {890: "closed"}) == "unblocked"


def test_prose_reference_without_the_section_reads_as_none_not_as_its_prose():
    # Only the section answers: a blocker named only in prose reads as silence, silence is
    # `unblocked`, and the ticket dispatches early.
    assert classify(BODY, {906: "open"}) == "unblocked"


def test_blockquoted_evidence_heading_does_not_speak_for_the_ticket():
    quoted = filed(
        BODY + "\n\nThe ticket it came from says:\n\n> ## Blocked by\n>\n> - #906"
    )
    assert classify(quoted, {906: "open"}) == "unblocked"


def test_bare_evidence_heading_makes_the_ticket_ambiguous():
    # Two visible declarations, so neither is read as the ticket's own: what the skill's
    # quoting rule exists to stop.
    bare = filed(BODY + "\n\nThe ticket it came from says:\n\n## Blocked by\n\n- #906")
    assert classify(bare, {906: "open"}) == "unresolved"


def test_unterminated_evidence_fence_swallows_the_section():
    # Everything after the open fence is quoted, the appended section too: a real blocker
    # reads as silence and the ticket would dispatch before it lands.
    swallowed = blocked_body().replace("## Blocked by", "```\nboom\n\n## Blocked by")
    assert classify(swallowed, {890: "open"}) == "unblocked"


def test_fenced_evidence_below_the_body_is_quoted_material():
    fenced = filed(BODY + "\n\n```\n## Blocked by\n\n- #906\n```")
    assert classify(fenced, {906: "open"}) == "unblocked"


def test_cross_repo_blocker_without_a_native_edge_is_unresolved():
    # The grammar refuses the full `owner/repo#N` form on purpose: never gated on an unrelated
    # local #N, never unblocked.
    assert classify(cross_repo_body(), {906: "open"}) == "unresolved"


def test_cross_repo_blocker_with_a_native_edge_is_blocked():
    deps = {"total_blocked_by": 1, "blocked_by": 1}
    assert classify(cross_repo_body(), deps=deps) == "blocked"
