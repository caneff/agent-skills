"""Tests for the landed-blocker rule and the `upstream` bucket."""

import frontier as F
import tracker_core
from frontier_testlib import (
    blocker,
    gh_frontier,
    issue,
    numbers,
    read,
    spec_parent,
)

SECTION_ON_1 = "## Blocked by\n\n- #1\n"


SPEC_483 = {"spec-483": {1}}


def test_a_section_blocker_landed_on_its_integration_branch_is_met():
    got = read(
        [issue(2, body=SECTION_ON_1)],
        states={1: "open"},
        landed=SPEC_483,
        parents={2: spec_parent(483)},
    )
    assert numbers(got["slice"]) == [2], got
    assert got["blocked"] == [], got


def test_an_open_blocker_not_landed_still_blocks():
    got = read(
        [issue(2, body=SECTION_ON_1)], states={1: "open"}, parents={2: spec_parent(483)}
    )
    assert numbers(got["blocked"]) == [2], got


def test_a_landing_on_another_specs_branch_does_not_free_the_ticket():
    got = read(
        [issue(2, body=SECTION_ON_1)],
        states={1: "open"},
        landed={"spec-999": {1}},
        parents={2: spec_parent(483)},
    )
    assert numbers(got["blocked"]) == [2], got


def test_a_ticket_with_no_spec_parent_is_not_freed_by_a_landing():
    got = read([issue(2, body=SECTION_ON_1)], states={1: "open"}, landed=SPEC_483)
    assert numbers(got["blocked"]) == [2], got


def test_one_landed_blocker_does_not_free_a_ticket_with_another_open_one():
    got = read(
        [issue(3, body="## Blocked by\n\n- #1\n- #2\n")],
        states={1: "open", 2: "open"},
        landed=SPEC_483,
        parents={3: spec_parent(483)},
    )
    assert numbers(got["blocked"]) == [3], got
    assert got["blocked"][0]["blockers"] == [2], got


def test_native_open_blocker_landed_on_its_integration_branch_is_met():
    got = read(
        [issue(2, blocked_by=1, total_blocked_by=1)],
        landed=SPEC_483,
        native={2: [1]},
        parents={2: spec_parent(483)},
    )
    assert numbers(got["slice"]) == [2], got


def test_native_blockers_not_all_landed_still_block():
    got = read(
        [issue(3, blocked_by=2, total_blocked_by=2)],
        landed=SPEC_483,
        native={3: [1, 2]},
        parents={3: spec_parent(483)},
    )
    assert numbers(got["blocked"]) == [3], got


def test_native_blockers_that_cannot_be_listed_stay_blocked():
    got = read(
        [issue(2, blocked_by=1, total_blocked_by=1)],
        landed=SPEC_483,
        native={2: tracker_core.TrackerError("boom")},
        parents={2: spec_parent(483)},
    )
    assert numbers(got["blocked"]) == [2], got
    assert "could not be read: boom" in got["blocked"][0]["why"], got


def test_an_empty_native_list_against_an_open_count_blocks_and_says_so():
    # #1976: three runs read landed slices as blocked and the entry said only
    # "native dependencies", so the cause could not be read off it afterwards.
    got = read(
        [issue(2, blocked_by=1, total_blocked_by=1)],
        landed=SPEC_483,
        native={2: []},
        parents={2: spec_parent(483)},
    )
    assert numbers(got["blocked"]) == [2], got
    assert "listed none" in got["blocked"][0]["why"], got


def test_spec_809_slices_whose_blockers_all_landed_are_not_blocked():
    # Replayed from caneff/sudokumaker-custom-constraints spec-809, 2026-11-21:
    # the real native edges (#815-#818 on #814, #819 on #814-#818) with every
    # slice still open, and the real merged slice PRs' `Closes` lines. The
    # replay did not reproduce the three misreads (#1976); this pins the correct
    # reading of these edges, not a reproduction of the bug.
    spec = {"spec-809": {814, 815, 816, 817, 818}}
    edges = {
        815: [814],
        816: [814],
        817: [814],
        818: [814],
        819: [814, 815, 816, 817, 818],
    }
    issues = [
        issue(n, blocked_by=len(e), total_blocked_by=len(e)) for n, e in edges.items()
    ]
    got = read(
        issues, landed=spec, native=edges, parents={n: spec_parent(809) for n in edges}
    )
    assert numbers(got["slice"]) == [815, 816, 817, 818, 819], got
    assert got["blocked"] == [], got


def test_a_failed_landing_lookup_keeps_the_ticket_blocked_and_says_so():
    got = read(
        [issue(2, body=SECTION_ON_1)],
        states={1: "open"},
        landed={"spec-483": tracker_core.TrackerError("gh down")},
        parents={2: spec_parent(483)},
    )
    assert numbers(got["blocked"]) == [2], got
    assert "landing lookup failed: gh down" in got["blocked"][0]["why"], got


def test_landed_is_not_asked_about_a_closed_blocker():
    asked = []
    issues = [issue(2, body=SECTION_ON_1)]
    got = read(issues, states={1: "closed"}, parents={2: spec_parent(483)}, asked=asked)
    assert asked == [], asked
    assert numbers(got["slice"]) == [2], got


def test_an_integration_branch_is_asked_once_however_many_tickets_need_it():
    asked = []
    issues = [issue(2, body=SECTION_ON_1), issue(3, body=SECTION_ON_1)]
    read(
        issues,
        states={1: "open"},
        parents={2: spec_parent(483), 3: spec_parent(483)},
        asked=asked,
    )
    assert asked == ["spec-483"], asked


def test_a_closed_blocker_in_another_repo_does_not_hide_the_landed_one_2485():
    """sudokupad-scripts #1531: its blocker #1530 had landed on spec-1529, and its other blocker
    was closed, in agent-skills. The list was refused whole, so the ticket stayed blocked."""
    parent = {
        "number": 1529,
        "state": "open",
        "labels": [{"name": "spec"}],
        "repository_url": "https://api.github.com/repos/owner/repo",
    }

    def run(args):
        path = next(a for a in args if a.startswith("repos/"))
        if path.endswith("/parent"):
            return parent
        return [[blocker(1530), blocker(2251, "closed", repo="other/skills")]]

    got = gh_frontier(
        [issue(1531, blocked_by=1, total_blocked_by=2)],
        run=run,
        landed=lambda base: ["Closes #1530\n"] if base == "spec-1529" else [],
    )
    assert numbers(got["slice"]) == [1531], got


# -- a blocker landed on another spec's branch (#2485) -------------------------

TWO_SPECS = {2: spec_parent(483), 1: spec_parent(999)}


def test_a_blocker_landed_on_another_specs_branch_is_its_own_state_2485():
    got = read(
        [issue(2, body=SECTION_ON_1)],
        states={1: "open"},
        landed={"spec-999": {1}},
        parents=TWO_SPECS,
    )
    assert numbers(got["upstream"]) == [2], got
    assert got["blocked"] == got["slice"] == [], got
    assert got["upstream"][0]["blockers"] == [1], got
    assert "#1 landed on spec-999" in F.render(got), got


def test_an_upstream_ticket_keeps_its_reason_when_its_body_blocks_nothing():
    got = read(
        [issue(2, body="## Blocked by\n\n- None\n", blocked_by=1, total_blocked_by=1)],
        states={},
        landed={"spec-999": {1}},
        parents=TWO_SPECS,
        native={2: [1]},
    )
    assert numbers(got["upstream"]) == [2], got
    assert "landed on spec-999" in got["upstream"][0]["why"], got


def test_a_ticket_with_no_spec_parent_waiting_on_a_landed_slice_is_upstream_2485():
    got = read(
        [issue(2, blocked_by=1, total_blocked_by=1)],
        native={2: [1]},
        landed={"spec-999": {1}},
        parents={1: spec_parent(999)},
    )
    assert numbers(got["upstream"]) == [2], got


def test_one_blocker_landed_elsewhere_beside_an_open_one_stays_blocked_2485():
    got = read(
        [issue(2, body="## Blocked by\n\n- #1\n- #3\n")],
        states={1: "open", 3: "open"},
        landed={"spec-999": {1}},
        parents=TWO_SPECS,
    )
    assert numbers(got["blocked"]) == [2], got
    assert got["upstream"] == [], got
    assert "(blocked by #1, #3; #1 landed on spec-999)" in F.render(got), got


def test_an_unreadable_other_spec_landing_stays_blocked_and_says_so_2485():
    got = read(
        [issue(2, body=SECTION_ON_1)],
        states={1: "open"},
        landed={"spec-999": tracker_core.TrackerError("boom")},
        parents=TWO_SPECS,
    )
    assert numbers(got["blocked"]) == [2], got
    assert "landing lookup failed: boom" in got["blocked"][0]["why"], got


def test_a_failed_other_spec_lookup_on_native_blockers_says_so_2485():
    got = read(
        [issue(2, blocked_by=1, total_blocked_by=1)],
        native={2: [1]},
        landed={"spec-999": tracker_core.TrackerError("boom")},
        parents=TWO_SPECS,
    )
    assert "landing lookup failed: boom" in got["blocked"][0]["why"], got


def test_a_blockers_parent_is_read_once_however_many_tickets_wait_on_it_2485(
    monkeypatch,
):
    asked = []
    real = F.fetch_parent

    def counted(tracker, ticket, issue_of=None):
        asked.append(ticket["number"])
        return real(tracker, ticket, issue_of)

    monkeypatch.setattr(F, "fetch_parent", counted)
    got = read(
        [issue(2, body=SECTION_ON_1), issue(3, body=SECTION_ON_1)], states={1: "open"}
    )
    assert numbers(got["blocked"]) == [2, 3], got
    assert asked.count(1) == 1, asked


def test_an_open_native_blocker_in_another_repo_is_a_named_blocker_not_a_read_failure():
    got = read(
        [issue(2, blocked_by=1, total_blocked_by=1)],
        native={2: ["caneff/sudoku-kit#179"]},
    )
    assert numbers(got["blocked"]) == [2], got
    why = got["blocked"][0]["why"]
    assert "caneff/sudoku-kit#179 (open)" in why, got
    assert "could not be read" not in why, got
    assert got["blocked"][0]["blockers"] == [], got


def test_a_foreign_native_blocker_is_never_landed_nor_looked_up_in_this_repo():
    asked = []
    got = read(
        [issue(3, blocked_by=2, total_blocked_by=2)],
        landed=SPEC_483,
        native={3: [1, "o/other#1"]},
        parents={3: spec_parent(483)},
        asked=asked,
    )
    # #1 landed on the ticket's own branch; `o/other#1` is not #1 and cannot land here.
    assert numbers(got["blocked"]) == [3], got
    assert "o/other#1 (open)" in got["blocked"][0]["why"], got


def test_a_foreign_blocker_beside_an_upstream_landed_one_keeps_the_ticket_blocked():
    got = read(
        [issue(3, blocked_by=2, total_blocked_by=2)],
        states={},
        landed={"spec-7": {5}},
        native={3: [5, "o/other#5"], 5: []},
        parents={3: spec_parent(483), 5: spec_parent(7)},
    )
    assert numbers(got["upstream"]) == [], got
    assert numbers(got["blocked"]) == [3], got
    entry = got["blocked"][0]
    assert "o/other#5 (open)" in entry["why"], got
    assert "frees it" not in entry["why"], got
    assert entry["blockers"] == [], got  # the drain then names every native blocker
