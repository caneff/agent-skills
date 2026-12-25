"""A body's cross-repo `owner/repo#N` is answered by the native edge to that issue (#3269).
The cases are `foreign_blocker_cases.json`, which `implement-dispatch`'s own tests
(`flow/lane/tests/implement_dispatch/blockers.rs`) run too: one rule, two readers.
"""

import json
from pathlib import Path

import pytest
import tracker_core
from frontier_testlib import (
    blocker,
    gh_frontier,
    gh_tracker,
    issue,
    native_run,
    numbers,
    read,
)

CASES = json.loads(
    Path(__file__).with_name("foreign_blocker_cases.json").read_text(encoding="utf-8")
)
FOREIGN = "## Blocked by\n\n- other/repo#7\n"


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_a_cross_repo_ref_is_answered_by_its_native_edge(case):
    edges = {int(n) if n.isdigit() else n: s for n, s in case["edges"].items()}
    opened = sum(state == "open" for state in edges.values())
    ticket = issue(
        1,
        body="## Blocked by\n\n" + case["body"].replace("{repo}", "Owner/repo") + "\n",
        blocked_by=opened,
        total_blocked_by=len(edges),
    )
    states = {77: case["local"]} if "local" in case else {}
    got = read([ticket], states=states, native={1: edges})
    assert {k: numbers(v) for k, v in got.items() if v} == {case["want"]: [1]}, got


def test_edges_that_cannot_be_read_leave_a_cross_repo_ref_unresolved():
    got = read(
        [issue(1, body=FOREIGN, blocked_by=0, total_blocked_by=1)],
        native={1: tracker_core.TrackerError("gh down")},
    )
    assert numbers(got["unresolved"]) == [1], got
    assert "gh down" in got["unresolved"][0]["why"], got


def test_an_unanswered_cross_repo_ref_is_named():
    got = read([issue(1, body=FOREIGN)])
    assert "other/repo#7" in got["unresolved"][0]["why"], got


def test_an_edge_open_against_a_summary_that_counts_none_still_blocks():
    # The summary and the list are two reads: a blocker reopened between them.
    got = read(
        [issue(1, body=FOREIGN, blocked_by=0, total_blocked_by=1)],
        native={1: {"other/repo#7": "open"}},
    )
    assert numbers(got["blocked"]) == [1], got
    assert "other/repo#7 (open)" in got["blocked"][0]["why"], got


def test_the_gh_reader_frees_a_ticket_whose_cross_repo_blocker_closed():
    # twitch-rules-scroller#2019's shape: total 1, open 0, the edge closed.
    def run(args):
        if any("/dependencies/blocked_by" in a for a in args):
            return [[blocker(7, "closed", repo="other/repo")]]
        raise tracker_core.TrackerError("gh: Not Found (HTTP 404)")

    got = gh_frontier([issue(1, body=FOREIGN, blocked_by=0, total_blocked_by=1)], run)
    assert numbers(got["unblocked"]) == [1], got


def test_native_edges_lists_every_blocker_with_its_state():
    rows = [blocker(1), blocker(5, "closed"), blocker(9, "closed", repo="other/repo")]
    assert gh_tracker(native_run(rows)).native_edges(issue(2)) == {
        1: "open",
        5: "closed",
        "other/repo#9": "closed",
    }


def test_native_edges_refuses_a_blocker_with_no_readable_state():
    with pytest.raises(tracker_core.TrackerError):
        gh_tracker(native_run([blocker(1, None)])).native_edges(issue(2))
