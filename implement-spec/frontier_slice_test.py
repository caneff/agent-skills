"""Tests for the `spec`, `slice` and `stranded` buckets."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import tracker as T
from frontier_testlib import (
    EMPTY,
    NO_BLOCKERS,
    issue,
    no_settle_pause,  # noqa: F401 (autouse)
    numbers,
    read,
    spec_parent,
)


def test_a_slice_of_a_spec_lacking_the_queried_label_is_not_unblocked():
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: spec_parent()})
    assert numbers(got["slice"]) == [491], got
    assert numbers(got["unblocked"]) == [], got


def test_a_slice_entry_names_its_parent_and_the_handoff():
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: spec_parent(483)})
    why = got["slice"][0]["why"]
    assert "#483" in why, why
    assert "implement-dispatch --spec 483 --slots" in why, why
    assert got["slice"][0]["spec"] == 483, got["slice"][0]  # the field drain reads


def test_a_slice_under_a_parent_without_spec_is_ordinary():
    got = read(
        [issue(491, body=NO_BLOCKERS)],
        parents={491: spec_parent(483, labels=("ready-for-agent",))},
    )
    assert numbers(got["unblocked"]) == [491], got
    assert numbers(got["slice"]) == [], got


def test_a_ticket_with_no_parent_is_ordinary():
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: None})
    assert numbers(got["unblocked"]) == [491], got


def test_a_blocked_slice_stays_blocked():
    # Same ordering as a spec parent: only `slice` carries a verb to copy.
    got = read(
        [issue(491, body=NO_BLOCKERS, blocked_by=1)], parents={491: spec_parent()}
    )
    assert numbers(got["blocked"]) == [491], got
    assert numbers(got["slice"]) == [], got


def test_a_silent_slice_is_a_slice_not_unresolved():
    # The handoff removes the slice from a queue's candidate set whatever
    # its own blockers say; the spec run orders its slices itself.
    got = read([issue(491, body="")], parents={491: spec_parent()})
    assert numbers(got["slice"]) == [491], got
    assert numbers(got["unresolved"]) == [], got


def test_an_unreadable_parent_is_unresolved_not_unblocked():
    # An absent answer is not "no parent": the ticket would dispatch as
    # ordinary work under a spec nobody could see.
    got = read(
        [issue(491, body=NO_BLOCKERS)], parents={491: T.TrackerError("gh: HTTP 502")}
    )
    assert numbers(got["unresolved"]) == [491], got
    assert numbers(got["unblocked"]) == [], got
    assert "parent" in got["unresolved"][0]["why"], got


def test_a_silent_ticket_whose_parent_cannot_be_read_is_unresolved_for_the_parent():
    got = read([issue(491, body="")], parents={491: T.TrackerError("gh: HTTP 502")})
    why = got["unresolved"][0]["why"]
    assert "its parent could not be read (gh: HTTP 502)" in why, why
    assert "of any form" not in why, why


def test_a_claimed_slice_is_off_the_frontier():
    got = read(
        [issue(491, body=NO_BLOCKERS, assignees=("caneff",))],
        parents={491: spec_parent()},
    )
    assert got == EMPTY, got


def test_the_rendered_report_names_the_slice_handoff():
    line = F.render(
        read(
            [issue(491, body=NO_BLOCKERS, title="Slice one")],
            parents={491: spec_parent(483)},
        )
    ).splitlines()[0]
    assert line.startswith("slice       491 Slice one  ("), line
    assert "--spec 483" in line, line


def test_the_parent_is_read_for_the_ticket_not_a_spec_parent():
    # A spec parent is already its own bucket; its own parent is not asked.
    # Were it read, this answer would make ticket 1 a slice.
    got = read(
        [issue(1, labels=("ready-for-agent", "spec"), body=NO_BLOCKERS)],
        parents={1: spec_parent(483)},
    )
    assert numbers(got["spec"]) == [1], got
    assert got["slice"] == [], got


def foreign_spec(number=259, repo="caneff/sudokupad-art", state="open"):
    out = spec_parent(number)
    out["state"] = state
    out["repository_url"] = f"https://api.github.com/repos/{repo}"
    return out


def test_a_slice_of_a_spec_in_another_repo_is_stranded_and_names_the_repo():
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: foreign_spec()})
    assert numbers(got["stranded"]) == [491], got
    assert numbers(got["slice"]) == [], got
    why = got["stranded"][0]["why"]
    assert "caneff/sudokupad-art#259" in why, why
    assert "implement-dispatch --spec" not in why, why


def test_a_slice_of_a_closed_spec_is_stranded():
    closed = spec_parent(259)
    closed["state"] = "closed"
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: closed})
    assert numbers(got["stranded"]) == [491], got
    assert numbers(got["slice"]) == [], got
    assert "#259" in got["stranded"][0]["why"] and "closed" in got["stranded"][0]["why"]


def test_a_parent_whose_repo_was_not_read_is_not_handed_off():
    unread = spec_parent(259)
    del unread["repository_url"]
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: unread})
    assert numbers(got["stranded"]) == [491], got
    assert "implement-dispatch --spec" not in got["stranded"][0]["why"]


def test_a_parent_whose_state_was_not_read_is_not_handed_off():
    unread = spec_parent(259)
    del unread["state"]
    got = read([issue(491, body=NO_BLOCKERS)], parents={491: unread})
    assert numbers(got["stranded"]) == [491], got


def test_a_blocked_slice_of_a_closed_spec_stays_blocked():
    closed = spec_parent(259)
    closed["state"] = "closed"
    got = read([issue(491, body=NO_BLOCKERS, blocked_by=1)], parents={491: closed})
    assert numbers(got["blocked"]) == [491], got


def test_the_rendered_report_names_a_stranded_slice():
    line = F.render(
        read([issue(491, body=NO_BLOCKERS, title="S")], parents={491: foreign_spec()})
    ).splitlines()[0]
    assert line.startswith("stranded    491 S  ("), line
