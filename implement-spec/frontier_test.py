"""Tests for the frontier reader's classification, render and CLI. Seam:
`frontier(repo, label)` with its tracker injected, a list of GitHub issue
objects in, buckets out. No network: every case is a ticket fixture.
"""

import os
import subprocess
import sys
from pathlib import Path

import frontier as F
import pytest
import tracker as T
import tracker_core
import tracker_memory
from frontier_testlib import (
    EMPTY,
    gh_tracker,
    issue,
    numbers,
    read,
)

FRONTIER = str(Path(__file__).resolve().parent / "frontier.py")


def unresolved_count(monkeypatch, issues, dropped, states=None):
    """The size of the `unresolved` bucket over a fixture queue, read with
    `dropped` as the non-dispatchable label set.

    The harness behind the acceptance criterion "the unresolved count drops
    by exactly the number of tickets a label takes off the frontier": read
    the queue twice, once with the label set and once without, and the
    difference is the claim. It is parameterised on the label set so the
    claim is about any such label, not about one measured number on one
    repo on one afternoon."""
    monkeypatch.setattr(F, "NON_DISPATCHABLE_LABELS", frozenset(dropped))
    return len(read(issues, states)["unresolved"])


def test_native_open_blocker_reads_as_blocked():
    got = read([issue(1, blocked_by=1, total_blocked_by=2)])
    assert numbers(got["blocked"]) == [1], got
    assert numbers(got["unblocked"]) == [], got
    assert numbers(got["unresolved"]) == [], got


def test_native_dependencies_all_closed_read_as_unblocked():
    # blocked_by counts open blockers only, so 0-of-2 is the live gate open.
    got = read([issue(1, blocked_by=0, total_blocked_by=2)])
    assert numbers(got["unblocked"]) == [1], got


def test_native_closed_with_open_body_blocker_reads_as_blocked():
    # Native edges and the body's `Blocked by` are a union: a closed native
    # edge does not hide an open body blocker.
    body = "## Blocked by\n\n- #7\n"
    got = read(
        [issue(1, body=body, blocked_by=0, total_blocked_by=1)], states={7: "open"}
    )
    assert numbers(got["blocked"]) == [1], got


def test_open_native_count_with_no_blocker_list_reader_is_blocked():
    # `classify` called with no `native_blockers_of`: the summary's open count
    # alone is the answer, and it blocks.
    got = F.classify(
        [issue(1, blocked_by=1, total_blocked_by=1)],
        state_of=lambda n: "open",
        parent_of=lambda t: None,
    )
    assert numbers(got["blocked"]) == [1], got


def test_native_closed_with_closed_body_blocker_reads_as_unblocked():
    body = "## Blocked by\n\n- #7\n"
    got = read(
        [issue(1, body=body, blocked_by=0, total_blocked_by=1)], states={7: "closed"}
    )
    assert numbers(got["unblocked"]) == [1], got


def test_native_closed_with_tbd_body_is_unresolved():
    got = read(
        [issue(1, body="## Blocked by\n\nTBD\n", blocked_by=0, total_blocked_by=1)]
    )
    assert numbers(got["unresolved"]) == [1], got


def test_native_closed_with_cross_repo_body_ref_is_unresolved():
    body = "## Blocked by\n\n- other/repo#7\n"
    got = read([issue(1, body=body, blocked_by=0, total_blocked_by=1)])
    assert numbers(got["unresolved"]) == [1], got


def test_a_cross_repo_ref_beside_a_local_one_is_unresolved():
    body = "## Blocked by\n\n- #7\n- other/repo#8\n"
    got = read(
        [issue(1, body=body, blocked_by=0, total_blocked_by=1)], states={7: "closed"}
    )
    assert numbers(got["unresolved"]) == [1], got


def test_native_open_with_no_body_is_blocked():
    got = read([issue(1, body="", blocked_by=1, total_blocked_by=1)])
    assert numbers(got["blocked"]) == [1], got


def test_no_native_edges_declared_falls_through_to_the_section():
    # total_blocked_by 0 is "this tracker holds no edges for this ticket",
    # not "this ticket is unblocked" — a real repo looks exactly like this.
    # The section is read, and a blocker it names still gates the ticket.
    got = read(
        [issue(1, blocked_by=0, total_blocked_by=0, body="## Blocked by\n\n- #7\n")],
        states={7: "open"},
    )
    assert numbers(got["blocked"]) == [1], got


def test_section_naming_an_open_ticket_reads_as_blocked():
    # A blocked entry names the blockers still open, the way the native
    # `blocked_by` count does — the closed one no longer gates anything.
    got = read(
        [issue(1, body="## Blocked by\n\n- #7\n- #8\n")],
        states={7: "closed", 8: "open"},
    )
    assert numbers(got["blocked"]) == [1], got
    assert got["blocked"][0]["blockers"] == [8], got


def test_section_naming_only_closed_tickets_reads_as_unblocked():
    got = read(
        [issue(1, body="## Blocked by\n\n- #7\n- #8\n")],
        states={7: "closed", 8: "closed"},
    )
    assert numbers(got["unblocked"]) == [1], got


def test_section_stating_none_reads_as_unblocked():
    got = read([issue(1, body="## Blocked by\n\nNone — can start immediately.\n")])
    assert numbers(got["unblocked"]) == [1], got


def test_section_ends_at_the_next_heading():
    body = (
        "## Blocked by\n\nNone — can start immediately.\n\n"
        "## Seams under test\n\n- the frontier, blocked by #7\n"
    )
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_heading_match_ignores_case_and_level():
    got = read([issue(1, body="# BLOCKED BY\n\n- #7\n")], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


def test_a_reference_to_another_repo_is_not_a_bare_reference():
    # `owner/repo#7` is outside the grammar: the reader must not read its
    # tail as a local `#7`, and prose it cannot read is unresolved.
    got = read(
        [issue(1, body="## Blocked by\n\n- caneff/other#7\n")], states={7: "closed"}
    )
    assert numbers(got["unresolved"]) == [1], got


def test_a_blocker_whose_state_cannot_be_read_is_unresolved():
    got = read([issue(1, body="## Blocked by\n\n- #7\n")], states={})
    assert numbers(got["unresolved"]) == [1], got


def test_a_ticket_with_no_section_at_all_is_unblocked():
    got = read([issue(1, body="## TL;DR\n\nSomething.\n")])
    assert numbers(got["unblocked"]) == [1], got
    assert numbers(got["unresolved"]) == [], got
    assert numbers(got["blocked"]) == [], got


def test_an_empty_section_is_unresolved():
    got = read([issue(1, body="## Blocked by\n\n## Seams under test\n\n- a seam\n")])
    assert numbers(got["unresolved"]) == [1], got


def test_a_section_of_unreadable_prose_is_unresolved():
    got = read([issue(1, body="## Blocked by\n\nthe database work, probably\n")])
    assert numbers(got["unresolved"]) == [1], got


def test_every_unresolved_entry_says_why():
    got = read(
        [issue(1, body="## Blocked by\n\n- #7\n"), issue(2, body="## Blocked by\n\n")]
    )
    assert numbers(got["unresolved"]) == [1, 2], got
    assert all(entry["why"] for entry in got["unresolved"]), got


def test_an_assigned_ticket_is_off_the_frontier():
    got = read([issue(1, assignees=("caneff",), body="## Blocked by\n\nNone.\n")])
    assert got == EMPTY, got


def test_an_in_progress_ticket_is_off_the_frontier():
    got = read(
        [
            issue(
                1,
                labels=("ready-for-agent", "in-progress"),
                body="## Blocked by\n\nNone.\n",
            )
        ]
    )
    assert got == EMPTY, got


def test_a_pull_request_is_not_a_ticket():
    # The REST issues endpoint returns PRs too; they are not frontier work.
    got = read([issue(1, pull_request=True, body="## Blocked by\n\nNone.\n")])
    assert got == EMPTY, got


def test_a_spec_parent_lands_in_its_own_bucket():
    # A spec parent is dispatchable work in a different mode, so it is not a
    # drop; and it needs no human to determine anything, so it is not
    # `unresolved`. Both available answers would be a lie about what it is.
    got = read(
        [issue(1, labels=("ready-for-agent", "spec"), body="No declaration at all.\n")]
    )
    assert numbers(got["spec"]) == [1], got
    assert numbers(got["unblocked"]) == [], got
    assert numbers(got["blocked"]) == [], got
    assert numbers(got["unresolved"]) == [], got


def test_a_spec_entry_names_the_route_that_dispatches_it():
    # The point of the bucket: a controller reading the frontier can act on
    # the entry without opening another document. An entry that says "this
    # is a spec" and nothing else has only moved the problem.
    got = read(
        [
            issue(
                885, labels=("ready-for-agent", "spec"), body="No declaration at all.\n"
            )
        ]
    )
    why = got["spec"][0]["why"]
    assert "/implement-spec 885 --slots" in why, why


def test_a_spec_parent_with_a_native_open_blocker_is_blocked():
    # `blocked` outranks `spec` on one entry: the frontier checks
    # prerequisites before it offers a route. The entry is true either way,
    # but `spec` carries a dispatch verb and a controller copies lines like
    # that — onto a whole spec run over blocked work.
    got = read([issue(1, labels=("ready-for-agent", "spec"), blocked_by=1)])
    assert numbers(got["blocked"]) == [1], got
    assert numbers(got["spec"]) == [], got


def test_a_spec_parent_whose_body_names_an_open_blocker_is_blocked():
    got = read(
        [issue(1, labels=("ready-for-agent", "spec"), body="## Blocked by\n\n- #7\n")],
        states={7: "open"},
    )
    assert numbers(got["blocked"]) == [1], got
    assert numbers(got["spec"]) == [], got


def test_a_spec_parent_whose_blockers_are_all_closed_is_dispatchable():
    got = read(
        [issue(1, labels=("ready-for-agent", "spec"), body="## Blocked by\n\n- #7\n")],
        states={7: "closed"},
    )
    assert numbers(got["spec"]) == [1], got
    assert numbers(got["unblocked"]) == [], got


def test_a_spec_parent_whose_blockers_cannot_be_read_is_unresolved():
    # The ticket declared prerequisites this reader could not resolve, so
    # whether one is open is unknown — and an unknown prerequisite is not a
    # met one. Silence is the case that goes to `spec`; a declaration that
    # cannot be read is not silence.
    got = read(
        [issue(1, labels=("ready-for-agent", "spec"), body="## Blocked by\n\n- #7\n")],
        states={},
    )
    assert numbers(got["unresolved"]) == [1], got
    assert numbers(got["spec"]) == [], got


def test_a_claimed_spec_parent_is_off_the_frontier_like_any_other():
    # A claim outranks the bucket: someone already has it, so there is no
    # route left to offer a controller.
    got = read(
        [
            issue(
                1,
                labels=("ready-for-agent", "spec", "in-progress"),
                body="No declaration at all.\n",
            )
        ]
    )
    assert got == EMPTY, got


def test_a_spec_parent_moves_out_of_unresolved_rather_than_vanishing():
    # AC3's measurement: the `unresolved` count drops by exactly the number
    # of spec parents, because each one lands in `spec` instead. A drop that
    # left the queue smaller by one would pass a count check and still hide
    # the work, so the destination is asserted beside the count.
    # The integration branch reads the label off the issue, so no swap is
    # involved here and this is the shipped behaviour end to end.
    queue = [
        issue(1, labels=("ready-for-agent", "spec"), body="No declaration at all.\n"),
        issue(2, body="## Blocked by\n\n"),
        issue(3, body="## Blocked by\n\nNone.\n"),
    ]
    got = read(queue)
    assert numbers(got["unresolved"]) == [2], got
    assert numbers(got["spec"]) == [1], got
    assert numbers(got["unblocked"]) == [3], got


def test_the_rendered_report_names_the_spec_route():
    # The reader's printed form is what a controller actually reads.
    line = F.render(
        read(
            [
                issue(
                    885,
                    title="Spec: the lane",
                    labels=("ready-for-agent", "spec"),
                    body="No declaration at all.\n",
                )
            ]
        )
    )
    assert line.startswith("spec        885 Spec: the lane  ("), line
    assert "/implement-spec 885 --slots <k>" in line, line


def test_a_needs_info_ticket_is_off_the_frontier():
    # `implement-dispatch` refuses a needs-info ticket outright: it waits on
    # grilling, not on another ticket. It is off the frontier by its own
    # nature, the way a claimed ticket is — not by a blocking relationship.
    got = read(
        [
            issue(
                1,
                labels=("ready-for-agent", "needs-info"),
                body="## Blocked by\n\nNone.\n",
            )
        ]
    )
    assert got == EMPTY, got


def test_a_needs_info_ticket_with_no_blocked_by_is_dropped_not_unresolved():
    # The drop happens before any bucket is decided, so a silent body never
    # reaches the grammar. `unresolved` asks a human to determine this
    # ticket's blocking state; that is not the question a needs-info ticket
    # is waiting on, and padding the bucket with it trains a controller to
    # skim the one bucket that exists to be read.
    got = read(
        [
            issue(
                1,
                labels=("ready-for-agent", "needs-info"),
                body="Some body with no declaration at all.\n",
            )
        ]
    )
    assert got == EMPTY, got


def test_dropping_a_label_lowers_unresolved_by_the_tickets_it_takes(monkeypatch):
    # The measurement AC3 makes, as a fixture rather than a reading of one
    # repo: the queue the ticket names under Seams under test — two silent
    # tickets carrying the label, a claimed one, a well-formed child, and a
    # silent one that carries nothing.
    queue = [
        issue(1, labels=("ready-for-agent", "needs-info"), body="## Blocked by\n\n"),
        issue(2, labels=("ready-for-agent", "needs-info"), body="## Blocked by\n\n"),
        issue(
            3,
            labels=("ready-for-agent", "in-progress"),
            body="No declaration at all.\n",
        ),
        issue(4, body="## Blocked by\n\n- #7\n"),
        issue(5, body="## Blocked by\n\n"),
    ]
    states = {7: "open"}
    # #3 is claimed and #4 is blocked, so neither is ever unresolved.
    assert unresolved_count(monkeypatch, queue, dropped=(), states=states) == 3, queue
    assert (
        unresolved_count(monkeypatch, queue, dropped=("needs-info",), states=states)
        == 1
    ), queue
    monkeypatch.undo()
    # Bound to what ships, not only to the mechanism: reading with no swap
    # at all has to agree with naming the label by hand. Without this line
    # the test passes with `NON_DISPATCHABLE_LABELS` empty, which is the
    # one thing the measurement is supposed to be about.
    assert len(read(queue, states)["unresolved"]) == 1, F.NON_DISPATCHABLE_LABELS


def test_a_ticket_without_a_non_dispatchable_label_is_still_classified():
    # The filter takes only what it names: an ordinary ticket beside a
    # dropped one is unaffected.
    got = read(
        [
            issue(
                1,
                labels=("ready-for-agent", "needs-info"),
                body="## Blocked by\n\nNone.\n",
            ),
            issue(2, body="## Blocked by\n\nNone.\n"),
        ]
    )
    assert numbers(got["unblocked"]) == [2], got


def test_buckets_are_ordered_by_number():
    issues = [
        issue(9, body="## Blocked by\n\nNone.\n"),
        issue(3, body="## Blocked by\n\nNone.\n"),
    ]
    got = read(issues)
    assert numbers(got["unblocked"]) == [3, 9], got


def test_each_blocker_state_is_read_once_per_number():
    calls = []

    def state_of(repo, number):
        calls.append(number)
        return "closed"

    issues = [
        issue(1, body="## Blocked by\n\n- #7\n"),
        issue(2, body="## Blocked by\n\n- #7\n"),
    ]

    class Counting(tracker_memory.MemoryTracker):
        def issues(self, label):
            return issues

        def state(self, number):
            return state_of("owner/repo", number)

    got = F.frontier("owner/repo", "ready-for-agent", tracker=Counting())
    assert calls == [7], calls
    assert numbers(got["unblocked"]) == [1, 2], got


def test_the_report_names_a_blocked_ticket_s_open_blockers():
    got = read([issue(1, body="## Blocked by\n\n- #7\n")], states={7: "open"})
    assert F.render(got) == "blocked     1 ticket 1  (blocked by #7)", F.render(got)


def test_the_report_says_why_a_ticket_is_unresolved():
    got = read([issue(1, body="## Blocked by\n\n- #7\n")])
    assert F.render(got) == (
        "unresolved  1 ticket 1  (`Blocked by` names #7, whose state could not be read)"
    ), F.render(got)


def test_the_cli_refuses_a_wrong_argument_count():
    r = subprocess.run(
        [sys.executable, FRONTIER, "owner/repo"], capture_output=True, text=True
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "usage: frontier.py <owner/repo> <label>" in r.stderr, r.stderr


def test_a_label_with_odd_characters_is_encoded_into_the_url():
    # `#` in a raw URL is a fragment marker: gh drops it and answers a
    # broader queue with exit 0, which is the wrong answer reported as a
    # good one. A space hangs the request outright.
    calls = []
    got = gh_tracker(lambda args: calls.append(args) or []).issues("needs info#1")
    assert got == [], got
    assert calls[0][-1].endswith("labels=needs%20info%231"), calls


def test_a_gh_call_that_answers_nothing_is_an_error_not_an_empty_queue():
    # `--slurp` prints `[[]]` for an empty queue (gh 2.95.0), so a zero-exit
    # `gh` with empty stdout is no answer. Read as `[]` it would also be "no
    # native blockers", unblocking a ticket on a call that said nothing.
    quiet = T.GhTracker("owner/repo", run=lambda args: "")
    for call in (lambda: quiet.issues("l"), lambda: quiet.native_blockers(issue(2))):
        with pytest.raises(tracker_core.TrackerError, match="pages"):
            call()


def test_a_missing_gh_leaves_a_blocker_state_unread(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert T.GhTracker("owner/repo").state(7) is None


def test_the_cli_reports_a_failed_gh_call_on_one_line():
    r = subprocess.run(
        [sys.executable, FRONTIER, "owner/repo", "l"],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": "/nonexistent"},
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stderr.count("\n") == 1, r.stderr
    assert "frontier.py: " in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr


@pytest.mark.parametrize(
    "listing, why",
    [
        ([], "no open issue carries it"),
        ([issue(1, assignees=("me",))], "is claimed, `needs-info` or a PR"),
    ],
    ids=["empty", "all-claimed"],
)
def test_an_empty_frontier_names_the_label_2485(monkeypatch, capsys, listing, why):
    monkeypatch.setattr(
        T, "GhTracker", lambda repo: tracker_memory.MemoryTracker(listing)
    )
    assert F.main(["frontier.py", "owner/repo", "ready-for-agent"]) == 0
    said = capsys.readouterr().out
    assert "`ready-for-agent`" in said and why in said, said
