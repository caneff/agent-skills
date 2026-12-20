"""Tests for the frontier reader's tracker reads: the listing, its second read,
native blockers and landed PRs.
"""

import os
import subprocess
import sys
from pathlib import Path

import frontier as F
import frontier_fetch
import pytest
import tracker as T
import tracker_core
import tracker_memory
from frontier_testlib import (
    blocker,
    gh_tracker,
    issue,
    numbers,
    ticket,
)


def test_every_page_of_a_paginated_queue_comes_back():
    pages = [[issue(1), issue(2)], [issue(3)]]
    got = gh_tracker(lambda args: pages).issues("l")
    assert [i["number"] for i in got] == [1, 2, 3], got


def test_the_paginated_fetch_asks_gh_to_slurp_the_pages():
    calls = []
    gh_tracker(lambda args: calls.append(args) or []).issues("l")
    assert "--slurp" in calls[0], calls


@pytest.mark.parametrize(
    "answer",
    [{"message": "Not Found"}, [{"number": 1}]],
    ids=["error-object", "flat-list"],
)
def test_an_answer_that_is_not_pages_of_issues_is_an_error(answer):
    with pytest.raises(tracker_core.TrackerError) as excinfo:
        gh_tracker(lambda args: answer).issues("l")
    assert "pages" in str(excinfo.value), excinfo.value


def merged_prs(*bodies):
    return lambda args: [{"body": b} for b in bodies]


def test_fetch_landed_reads_the_closes_lines_of_merged_prs_into_the_branch():
    seen = []

    def run(args):
        seen.append(args)
        return [{"body": "**Closes #1**\n\nCloses #4\nCloses #5\n"}]

    assert F.fetch_landed(gh_tracker(run), "spec-483") == {4, 5}
    assert "spec-483" in seen[0] and "merged" in seen[0], seen


def test_fetch_landed_reads_a_clumps_non_lowest_ticket():
    got = F.fetch_landed(
        gh_tracker(merged_prs("Closes #7\nCloses #8\n", "Closes #9")), "spec-483"
    )
    assert got == {7, 8, 9}, got


def test_fetch_landed_ignores_a_mention_that_is_not_a_closes_line():
    got = F.fetch_landed(
        gh_tracker(merged_prs("Part of #3, closes #4 in prose", "`Closes #6`")),
        "spec-483",
    )
    assert got == set(), got


def test_fetch_landed_lets_a_failed_lookup_raise():
    def run(args):
        raise tracker_core.TrackerError("gh down")

    with pytest.raises(tracker_core.TrackerError):
        F.fetch_landed(gh_tracker(run), "spec-483")


def test_fetch_landed_refuses_an_answer_that_is_not_a_list():
    with pytest.raises(tracker_core.TrackerError):
        F.fetch_landed(gh_tracker(lambda a: {"message": "x"}), "spec-483")


def native_run(*pages):
    def run(args):
        assert "--paginate" in args and "--slurp" in args, args
        return list(pages)

    return run


def test_fetch_native_blockers_lists_only_open_blocker_numbers():
    got = gh_tracker(native_run([blocker(1), blocker(5, "closed")])).native_blockers(
        issue(2)
    )
    assert got == [1], got


def test_fetch_native_blockers_reads_every_page():
    got = gh_tracker(native_run([blocker(1)], [blocker(40)])).native_blockers(issue(2))
    assert got == [1, 40], got


def test_fetch_native_blockers_names_an_open_blocker_in_another_repo_by_its_repo():
    got = gh_tracker(
        native_run([blocker(1), blocker(179, repo="caneff/sudoku-kit")])
    ).native_blockers(issue(2))
    assert got == [1, "caneff/sudoku-kit#179"], got


def test_fetch_native_blockers_meets_a_closed_blocker_in_another_repo():
    got = gh_tracker(
        native_run([blocker(9, "closed", repo="other/repo")])
    ).native_blockers(issue(2))
    assert got == [], got


def test_fetch_native_blockers_meets_a_closed_blocker_whose_repo_cannot_be_read():
    done = blocker(9, "closed")
    done["repository_url"] = "https://example.com/elsewhere"
    assert gh_tracker(native_run([done])).native_blockers(issue(2)) == []


def test_fetch_native_blockers_refuses_a_foreign_blocker_with_no_readable_repo():
    bad = blocker(9)
    bad["repository_url"] = "https://example.com/elsewhere"
    with pytest.raises(tracker_core.TrackerError):
        gh_tracker(native_run([bad])).native_blockers(issue(2))


@pytest.mark.parametrize(
    "bad",
    [[{"state": "open"}], ["nope"], [{"number": "1", "state": "open"}]],
    ids=["no-number", "not-a-dict", "string-number"],
)
def test_fetch_native_blockers_refuses_a_malformed_entry(bad):
    with pytest.raises(tracker_core.TrackerError):
        gh_tracker(native_run(bad)).native_blockers(issue(2))


def test_fetch_native_blockers_refuses_an_answer_that_is_not_pages():
    with pytest.raises(tracker_core.TrackerError):
        gh_tracker(lambda a: {"message": "x"}).native_blockers(issue(2))


class Flaky(tracker_memory.MemoryTracker):
    """A listing that answers `reads` in turn, one per call, the last one
    repeating: a label edit just before the read made the listing miss a
    ticket the issue read still shows (#1897)."""

    def __init__(self, stored, reads, **kw):
        super().__init__(stored, **kw)
        self._reads, self.listed = reads, 0

    def issues(self, label):
        answer = self._reads[min(self.listed, len(self._reads) - 1)]
        self.listed += 1
        return [self._issues[n] for n in answer]


def test_the_two_listing_reads_are_a_pause_apart(monkeypatch):
    slept = []
    monkeypatch.setattr(frontier_fetch.time, "sleep", slept.append)
    monkeypatch.setattr(frontier_fetch, "SETTLE_SECONDS", 3.0)
    F.frontier("owner/repo", "ready-for-agent", tracker=Flaky([ticket(1)], [[1]]))
    assert slept == [3.0], slept


def test_a_ticket_relabelled_off_the_run_label_between_the_reads_is_not_kept():
    # `backlog` is not in NON_DISPATCHABLE_LABELS, so only the label re-check
    # in `settled_listing` can drop it.
    moved = ticket(3, labels=("backlog",))
    t = Flaky([ticket(2), moved], [[2, 3], [2]])
    got = F.frontier("owner/repo", "ready-for-agent", tracker=t)
    assert numbers(got["unblocked"]) == [2], got


def test_a_re_read_that_names_no_state_fails_the_frontier():
    stateless = ticket(1)
    del stateless["state"]
    t = Flaky([ticket(2), stateless], [[1, 2], [2]])
    with pytest.raises(tracker_core.TrackerError):
        F.frontier("owner/repo", "ready-for-agent", tracker=t)


def test_a_ticket_the_first_listing_drops_is_still_bucketed():
    # #1897: slice #1149 vanished from every bucket on the read right after
    # a label edit, then listed seconds later.
    got = F.frontier(
        "owner/repo",
        "ready-for-agent",
        tracker=Flaky([ticket(1), ticket(2)], [[2], [1, 2]]),
    )
    assert numbers(got["unblocked"]) == [1, 2], got


def test_a_ticket_only_the_second_listing_drops_is_kept_while_still_open_and_labelled():
    got = F.frontier(
        "owner/repo",
        "ready-for-agent",
        tracker=Flaky([ticket(1), ticket(2)], [[1, 2], [2]]),
    )
    assert numbers(got["unblocked"]) == [1, 2], got


def test_a_ticket_that_left_the_queue_between_the_reads_is_not_kept():
    closed = ticket(1)
    closed["state"] = "closed"
    relabelled = ticket(3, labels=("needs-info",))
    t = Flaky([ticket(2), closed, relabelled], [[1, 2, 3], [2]])
    got = F.frontier("owner/repo", "ready-for-agent", tracker=t)
    assert numbers(got["unblocked"]) == [2], got


def test_a_ticket_that_cannot_be_re_read_fails_the_frontier_rather_than_vanish():
    t = Flaky([ticket(1), ticket(2)], [[1, 2], [2]], broken={"issue": "HTTP 502"})
    with pytest.raises(tracker_core.TrackerError):
        F.frontier("owner/repo", "ready-for-agent", tracker=t)


def _settle_seconds(env_value):
    """`SETTLE_SECONDS` as a fresh import of frontier.py reads it."""
    env = {k: v for k, v in os.environ.items() if k != "FRONTIER_SETTLE_SECONDS"}
    if env_value is not None:
        env["FRONTIER_SETTLE_SECONDS"] = env_value
    code = f"import sys; sys.path.insert(0, {str(Path(F.__file__).parent)!r}); import frontier_fetch; print(frontier_fetch.SETTLE_SECONDS)"
    return subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_the_pause_between_the_two_listings_is_three_seconds_unless_the_environment_names_another():
    # drain's own tests set it low (#1954): without the override each of their
    # drain runs paid 3 s per frontier read.
    assert _settle_seconds(None) == "3.0"
    assert _settle_seconds("0.05") == "0.05"


def test_merged_prs_reads_each_merged_pr_number_and_body():
    seen = []

    def run(args):
        seen.append(args)
        return [{"number": 12, "body": "Door: two-way"}, {"number": 13, "body": None}]

    got = gh_tracker(run).merged_prs("spec-7")
    assert got == [{"number": 12, "body": "Door: two-way"}, {"number": 13, "body": ""}]
    assert "spec-7" in seen[0] and "number,body" in seen[0], seen


def test_merged_prs_refuses_an_answer_that_is_not_a_list():
    with pytest.raises(tracker_core.TrackerError, match="not a list"):
        gh_tracker(lambda args: {"message": "x"}).merged_prs("spec-7")


def test_merged_prs_refuses_an_entry_with_no_number():
    with pytest.raises(tracker_core.TrackerError, match="no number"):
        gh_tracker(lambda args: [{"body": "x"}]).merged_prs("spec-7")


def test_merged_prs_refuses_a_list_that_may_be_cut_off():
    full = [{"number": n, "body": ""} for n in range(T.MERGED_LIMIT)]
    with pytest.raises(tracker_core.TrackerError, match="cut off"):
        gh_tracker(lambda args: full).merged_prs("spec-7")


@pytest.mark.parametrize(
    "body, landed",
    [
        ("Closes #1763. Slice of #1761.", {1763}),
        ("closes #1 — part of #9\n", {1}),
        ("Fixes #2\nResolved: #3\n", {2, 3}),
        ("Closes #4, #5 and closes #6, then see #7", {4, 5, 6}),
        ("Closes #8, fixes #9.\r\n", {8, 9}),
        ("Closes #12abc\nCloses owner/repo#13\nThis closes #14\n", set()),
        ("Disclose #15\nCloses: see #16", set()),
    ],
)
def test_fetch_landed_reads_githubs_closing_keywords_3035(body, landed):
    assert F.fetch_landed(gh_tracker(merged_prs(body)), "spec-483") == landed
