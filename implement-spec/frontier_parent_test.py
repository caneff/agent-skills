"""Tests for reading a ticket's parent, by the sub-issue link or the body line."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import tracker as T
from frontier_testlib import (
    NO_BLOCKERS,
    gh_frontier,
    gh_tracker,
    issue,
    no_settle_pause,  # noqa: F401 (autouse)
    numbers,
    read,
    spec_parent,
)


def gh_answers(table):
    """A `gh_json` stand-in: `table` maps the api path to an answer or an
    exception to raise."""

    def run(args):
        if args[-1] not in table:
            raise AssertionError(f"unexpected gh call: {args[-1]}")
        answer = table[args[-1]]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return run


def test_fetch_parent_reads_the_sub_issue_parent_endpoint():
    run = gh_answers({"repos/owner/repo/issues/491/parent": spec_parent(483)})
    got = F.fetch_parent(gh_tracker(run), issue(491))
    assert got["number"] == 483, got


def test_fetch_parent_falls_back_to_a_part_of_line_on_a_404():
    run = gh_answers(
        {
            "repos/owner/repo/issues/491/parent": T.TrackerError(
                "gh: Not Found (HTTP 404)"
            ),
            "repos/owner/repo/issues/483": spec_parent(483),
        }
    )
    got = F.fetch_parent(gh_tracker(run), issue(491, body="Part of #483\n\nBody."))
    assert got["number"] == 483, got


def test_fetch_parent_with_no_parent_anywhere_is_none():
    run = gh_answers(
        {
            "repos/owner/repo/issues/491/parent": T.TrackerError(
                "gh: Not Found (HTTP 404)"
            ),
        }
    )
    assert F.fetch_parent(gh_tracker(run), issue(491, body="plain")) is None


def test_fetch_parent_does_not_read_a_failed_call_as_no_parent():
    # The fallback's target is answerable, so a 502 read as a 404 returns a
    # parent and trips the assertion below instead of a missing-key error.
    run = gh_answers(
        {
            "repos/owner/repo/issues/491/parent": T.TrackerError("gh: HTTP 502"),
            "repos/owner/repo/issues/483": spec_parent(483),
        }
    )
    with pytest.raises(T.TrackerError) as excinfo:
        F.fetch_parent(gh_tracker(run), issue(491, body="Part of #483"))
    assert "502" in str(excinfo.value), excinfo.value


def test_a_failure_naming_404_in_its_url_is_not_a_missing_parent():
    # gh's own message for a dropped connection carries the request URL, so a
    # ticket 1404 matched a bare "404" and was read as having no parent.
    url_failure = T.TrackerError(
        'gh: Get "https://api.github.com/repos/o/r/issues/1404/parent": connection refused'
    )
    run = gh_answers({"repos/owner/repo/issues/1404/parent": url_failure})
    with pytest.raises(T.TrackerError) as excinfo:
        F.fetch_parent(gh_tracker(run), issue(1404, body="plain"))
    assert "connection refused" in str(excinfo.value), excinfo.value


def test_an_empty_parent_answer_is_not_a_missing_parent():
    # `gh_json` turns empty stdout into None; that is no answer, not "no parent".
    run = gh_answers({"repos/owner/repo/issues/491/parent": None})
    with pytest.raises(T.TrackerError) as excinfo:
        F.fetch_parent(gh_tracker(run), issue(491, body="plain"))
    assert "no issue" in str(excinfo.value), excinfo.value


def test_a_slice_with_an_unreadable_declaration_stays_unresolved():
    got = read(
        [issue(491, body="Blocked by: the database work, probably")],
        parents={491: spec_parent()},
    )
    assert numbers(got["unresolved"]) == [491], got
    assert numbers(got["slice"]) == [], got


def _parent_run():
    return gh_answers(
        {
            "repos/owner/repo/issues/491/parent": T.TrackerError(
                "gh: Not Found (HTTP 404)"
            ),
            "repos/owner/repo/issues/483": spec_parent(483),
        }
    )


def test_a_parent_named_by_two_slices_is_read_once():
    # Slices of one spec each fall back to `Part of #483`; the parent issue
    # is read once per frontier read, as a blocker's state is.
    asked = []
    table = {"repos/owner/repo/issues/483": spec_parent(483)}
    for n in (491, 492):
        table[f"repos/owner/repo/issues/{n}/parent"] = T.TrackerError(
            "gh: Not Found (HTTP 404)"
        )
    answer = gh_answers(table)

    def run(args):
        asked.append(args[-1])
        return answer(args)

    got = gh_frontier(
        [issue(n, body=NO_BLOCKERS + "\n\nPart of #483\n") for n in (491, 492)],
        run=run,
        state=None,
    )
    assert numbers(got["slice"]) == [491, 492], got
    assert asked.count("repos/owner/repo/issues/483") == 1, asked


def test_fetch_parent_reads_the_link_form_to_tickets_writes():
    body = (
        "## Parent\n\nPart of [Spec: the thing](https://github.com/owner/repo/issues/483).\n\n"
        "## TL;DR\n\nSomething.\n"
    )
    got = F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body))
    assert got["number"] == 483, got


def test_fetch_parent_reads_a_bare_reference_under_the_parent_heading():
    body = "## Parent\n\n#483\n\n## TL;DR\n\nSee #7.\n"
    got = F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body))
    assert got["number"] == 483, got


def test_fetch_parent_reads_a_part_of_link_line_outside_a_parent_heading():
    body = (
        "Part of [Spec: the thing](https://github.com/owner/repo/issues/483)\n\nBody.\n"
    )
    got = F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body))
    assert got["number"] == 483, got


def test_fetch_parent_reads_a_bare_issue_url_under_the_parent_heading():
    body = "## Parent\n\nhttps://github.com/owner/repo/issues/483\n"
    got = F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body))
    assert got["number"] == 483, got


def unreadable_parent(body):
    """The `TrackerError` `fetch_parent` raises for `body`'s `## Parent`, or
    an `AssertionError` when it answered instead."""
    with pytest.raises(T.TrackerError) as excinfo:
        F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body))
    return excinfo.value


# A `## Parent` section that states something this reader cannot resolve is
# a parent it could not read, never "no parent": read as none, a slice of a
# spec dispatches as an ordinary ticket.
def test_the_parent_section_ends_at_the_next_heading():
    # Read past the heading, `#483` would answer; the section's own prose
    # names nothing, so it is unreadable.
    body = "## Parent\n\nto be decided\n\n## TL;DR\n\nSee #483.\n"
    assert "## Parent" in str(unreadable_parent(body))


def test_a_link_to_another_repo_is_decided_by_its_url_not_its_text():
    body = "## Parent\n\nPart of [Spec: fix #483 crash](https://github.com/other/place/issues/12).\n"
    assert "## Parent" in str(unreadable_parent(body))


def test_an_empty_parent_section_is_unreadable():
    assert "## Parent" in str(unreadable_parent("## Parent\n\n## TL;DR\n\nx\n"))


def test_a_parent_section_saying_none_is_no_parent():
    body = "## Parent\n\nNone\n\n## TL;DR\n\nSee #483.\n"
    assert F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body)) is None


def test_a_slice_whose_parent_section_is_unreadable_is_unresolved():
    body = (
        NO_BLOCKERS
        + "\n## Parent\n\nPart of [Spec](https://github.com/other/place/issues/12).\n"
    )
    got = gh_frontier([issue(491, body=body)], run=_parent_run())
    assert numbers(got["unresolved"]) == [491], got
    assert numbers(got["unblocked"]) == [], got


def test_a_bare_reference_beside_a_foreign_link_is_still_the_parent():
    body = "## Parent\n\n#483 (mirrors https://github.com/other/place/issues/12)\n"
    got = F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body))
    assert got["number"] == 483, got


def test_fetch_parent_ignores_a_bare_reference_outside_the_parent_heading():
    body = "## TL;DR\n\n#483 is related.\n"
    assert F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body)) is None


def test_a_parent_section_linking_another_repo_is_unreadable():
    body = "## Parent\n\nPart of [Spec](https://github.com/other/place/issues/483).\n"
    assert "## Parent" in str(unreadable_parent(body))


# The same declaration as a bare `Part of` line, with no heading, is just
# as unreadable; read as none, the slice dispatches.
def test_a_part_of_line_linking_another_repo_is_unreadable():
    body = "Part of [Spec](https://github.com/other/place/issues/12).\n\nBody.\n"
    assert "`Part of`" in str(unreadable_parent(body))


def test_a_part_of_line_naming_another_repos_shorthand_is_unreadable():
    assert "`Part of`" in str(unreadable_parent("Part of other/place#12\n"))


def test_a_prose_line_starting_part_of_is_no_parent():
    body = "Part of the work is a rename.\n"
    assert F.fetch_parent(gh_tracker(_parent_run()), issue(491, body=body)) is None


def test_a_slice_whose_part_of_line_links_another_repo_is_unresolved():
    body = (
        NO_BLOCKERS + "\n\nPart of [Spec](https://github.com/other/place/issues/12).\n"
    )
    got = gh_frontier([issue(491, body=body)], run=_parent_run())
    assert numbers(got["unresolved"]) == [491], got
    assert numbers(got["unblocked"]) == [], got


def test_a_fenced_part_of_line_is_not_a_parent_reference():
    run = gh_answers(
        {
            "repos/owner/repo/issues/491/parent": T.TrackerError(
                "gh: Not Found (HTTP 404)"
            ),
        }
    )
    body = "```\nPart of #483\n```\n"
    assert F.fetch_parent(gh_tracker(run), issue(491, body=body)) is None
