"""Tests for the frontier reader. Seam: `frontier(repo, label)` with its
three fetchers injected (issues, blocker state, parent) — a list of GitHub
issue objects in, five buckets (`unblocked`, `blocked`, `unresolved`,
`spec`, `slice`) out. No network: every case is a ticket fixture, which is
the point of the seam.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import tracker as T

FRONTIER = str(Path(__file__).resolve().parent / "frontier.py")


def issue(
    number,
    *,
    title=None,
    body="",
    assignees=(),
    labels=("ready-for-agent",),
    blocked_by=None,
    total_blocked_by=None,
    pull_request=False,
):
    """One GitHub REST issue object, trimmed to the fields the reader reads.

    `blocked_by` / `total_blocked_by` are the native dependency counts;
    leaving both out is a ticket the tracker holds no dependency data for,
    which is what every pre-dependencies repo looks like.
    """
    out = {
        "number": number,
        "title": title or f"ticket {number}",
        "state": "open",
        "body": body,
        "assignees": [{"login": a} for a in assignees],
        "labels": [{"name": name} for name in labels],
    }
    if blocked_by is not None or total_blocked_by is not None:
        out["issue_dependencies_summary"] = {
            "blocked_by": blocked_by or 0,
            "total_blocked_by": total_blocked_by
            if total_blocked_by is not None
            else (blocked_by or 0),
        }
    if pull_request:
        out["pull_request"] = {"url": "https://example/pr"}
    return out


def read(issues, states=None, parents=None, landed=None, native=None, asked=None):
    """`frontier(repo, label)` over a fixture list, with blocker states from a
    dict instead of the tracker. A number missing from `states` is a blocker
    whose state could not be read.

    `parents` maps a ticket number to its parent issue object, `None` for a
    ticket with no parent, or an exception to raise for a parent that could
    not be read. A ticket missing from it has no parent, which is what every
    ticket in the cases that predate slices looks like.

    `landed` maps a `spec-<p>` branch to the ticket numbers whose PR merged
    into it (an exception for a lookup that fails); `native` maps a ticket
    number to its native blocker numbers (an exception for a list that could
    not be read). `asked` collects the integration branches looked up."""
    broken, stored = {}, {}
    for number, state in (states or {}).items():
        stored[number] = {"number": number, "state": state, "labels": []}
    for number, answer in (parents or {}).items():
        if isinstance(answer, Exception):
            broken[f"parent_link:{number}"] = str(answer)
        elif answer is not None:
            stored[answer["number"]] = answer
            stored[number] = {
                "number": number,
                "state": "open",
                "labels": [],
                "parent": answer["number"],
            }
    for number, answer in (native or {}).items():
        if isinstance(answer, Exception):
            broken[f"native_blockers:{number}"] = str(answer)
        else:
            stored[number] = {
                **stored.get(number, {"number": number, "state": "open", "labels": []}),
                "blockers": answer,
            }
    merged = {}
    for branch, answer in (landed or {}).items():
        if isinstance(answer, Exception):
            broken[f"merged_bodies:{branch}"] = str(answer)
        else:
            merged[branch] = ["".join(f"Closes #{n}\n" for n in answer)]

    class Listed(T.MemoryTracker):
        def issues(
            self, label
        ):  # these tests are of classification, not of the label query
            return issues

        def merged_bodies(self, base):
            if asked is not None:
                asked.append(base)
            return super().merged_bodies(base)

    return F.frontier(
        "owner/repo",
        "ready-for-agent",
        tracker=Listed(list(stored.values()), merged=merged, broken=broken),
    )


def as_stdout(run):
    """`run`, a `gh_json` stand-in, as the adapter's `gh` stdout seam."""
    return lambda args: json.dumps(run(args))


def gh_tracker(run):
    """The gh adapter over `run`, a `gh_json` stand-in."""
    return T.GhTracker("owner/repo", run=as_stdout(run))


def gh_frontier(issues, run=None, state="closed", landed=None):
    """`frontier` over the gh adapter with `run` for its api calls, the listing and blocker state
    fixed: the parent and landed lookups are what these tests exercise."""

    class Fake(T.GhTracker):
        def issues(self, label):
            return issues

        def state(self, number):
            return state

        def merged_bodies(self, base):
            return landed(base) if landed else []

    return F.frontier(
        "owner/repo",
        "ready-for-agent",
        tracker=Fake("owner/repo", run=run and as_stdout(run)),
    )


def numbers(bucket):
    return [entry["number"] for entry in bucket]


# Every bucket empty: what a ticket that is off the frontier altogether
# leaves behind. Spelled out rather than derived, so a bucket added without
# a thought about the off-the-frontier cases fails here.
EMPTY = {
    "unblocked": [],
    "blocked": [],
    "upstream": [],
    "unresolved": [],
    "spec": [],
    "slice": [],
    "stranded": [],
}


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


def test_native_dependencies_beat_a_stale_blocked_by_section():
    # The section is prose someone typed; the tracker's edges are live.
    body = "## Blocked by\n\n- #7\n"
    got = read(
        [issue(1, body=body, blocked_by=0, total_blocked_by=1)], states={7: "open"}
    )
    assert numbers(got["unblocked"]) == [1], got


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
    assert "implement-dispatch --spec 885 --slots" in why, why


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
    assert "implement-dispatch --spec 885 --slots <k>" in line, line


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

    class Counting(T.MemoryTracker):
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
        with pytest.raises(T.TrackerError, match="pages"):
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


def test_an_inline_blocked_by_line_names_blockers():
    # `docs/agents/issue-tracker.md`: a `Blocked by: #<n>, #<n>` line at the
    # top of the body, which is what /wayfinder children carry.
    body = "Part of #500\n\nBlocked by: #7, #8\n\nSome prose.\n"
    got = read([issue(1, body=body)], states={7: "closed", 8: "open"})
    assert numbers(got["blocked"]) == [1], got
    assert got["blocked"][0]["blockers"] == [8], got


def test_a_bold_inline_blocked_by_line_is_the_same_form():
    # `to-tickets`'s local ticket template writes `**Blocked by:** ...`.
    body = "**Blocked by:** None — can start immediately.\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_a_closing_bold_marker_is_not_part_of_the_answer():
    # `**Blocked by**: None` puts the colon outside the markers; the answer
    # is what follows them, not `*: None`.
    got = read([issue(1, body="**Blocked by**: None — can start immediately.\n")])
    assert numbers(got["unblocked"]) == [1], got


def test_an_inline_line_reaches_only_to_its_end():
    body = "Blocked by: None — can start immediately.\n\nRelated: #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_an_inline_line_beside_a_section_is_two_declarations():
    body = "Blocked by: #7\n\n## Blocked by\n\nNone.\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unresolved"]) == [1], got
    assert "more than once" in got["unresolved"][0]["why"], got


def test_prose_mentioning_a_blocker_mid_sentence_is_not_a_declaration():
    got = read(
        [issue(1, body="This one is blocked by #7, we think.\n")], states={7: "open"}
    )
    assert numbers(got["unblocked"]) == [1], got


def test_an_empty_inline_line_is_unresolved():
    got = read([issue(1, body="**Blocked by:**\n\nmore prose\n")])
    assert numbers(got["unresolved"]) == [1], got


FENCED_TEMPLATE = """The ticket template we emit:

```
## Blocked by

- #7
```

## TL;DR

Ship the thing.
"""


def test_a_fenced_section_is_a_quoted_example_not_a_declaration():
    # to-tickets/SKILL.md carries exactly this fenced template, and any
    # ticket quoting the grammar carries one too. Reading it as a real
    # declaration is the false-ready dispatch this whole reader exists to
    # stop.
    got = read([issue(1, body=FENCED_TEMPLATE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_fenced_inline_example_is_not_a_declaration():
    # In the preamble, where a real inline declaration would count, and
    # tilde-fenced rather than backtick-fenced.
    body = "~~~\nBlocked by: #7\n~~~\n\n## TL;DR\n\nSomething.\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_real_section_after_a_fenced_example_is_still_read():
    # The fence has to close: swallow the rest of the body and this ticket's
    # own declaration disappears into the quoted example.
    body = "```\n## Blocked by\n\nNone.\n```\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


def test_an_inline_line_counts_only_in_the_preamble():
    # The grammar puts the inline form at the top of the body. Below a
    # heading it is prose about blockers, not the ticket's declaration.
    body = "## TL;DR\n\nSomething.\n\nBlocked by: #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_preamble_inline_line_still_declares():
    body = "Part of #500\n\nBlocked by: None\n\n## TL;DR\n\nSomething.\n"
    got = read([issue(1, body=body)], parents={1: issue(500, labels=())})
    assert numbers(got["unblocked"]) == [1], got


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
    with pytest.raises(T.TrackerError) as excinfo:
        gh_tracker(lambda args: answer).issues("l")
    assert "pages" in str(excinfo.value), excinfo.value


# Four backticks are exactly what you reach for to quote content that itself
# contains a triple-backtick fence — which is what a ticket quoting this
# repo's own grammar doc does. One inner fence line, deliberately an odd
# count: with an even count the heading lands back inside the fence and a
# broken reader looks correct.
LONG_FENCE = "\n".join(
    [
        "````",
        "quoted template, showing a fence:",
        "```",
        "## Blocked by",
        "",
        "- #7",
        "````",
        "",
    ]
)

LONG_TILDE_FENCE = "\n".join(
    [
        "~~~~",
        "quoted template, showing a fence:",
        "~~~",
        "## Blocked by",
        "",
        "- #7",
        "~~~~",
        "",
    ]
)


def test_a_shorter_fence_inside_a_longer_one_does_not_close_it():
    got = read([issue(1, body=LONG_FENCE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_the_fence_length_rule_is_not_backtick_specific():
    got = read([issue(1, body=LONG_TILDE_FENCE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_fence_closes_only_on_its_own_character():
    # A `~~~` line inside a backtick fence is content. If it were read as a
    # closer, everything after it — the whole quoted template — would come
    # back as this ticket's own declaration.
    body = "```\nquoted template:\n~~~\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_closing_fence_may_not_carry_an_info_string():
    # CommonMark: an opener may be ```python, a closer may not. Reading one
    # as a closer hands the rest of the quotation back as live document.
    body = "```\nquoted example:\n```python\n\n## Blocked by\n\n- #7\n```\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_longer_run_closes_a_shorter_fence():
    # CommonMark: the closer must be at least as long as the opener, so a
    # longer one still closes. The declaration after it is this ticket's.
    body = "```\nquoted\n`````\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


QUOTED_THEN_REAL = """Evidence, quoting the other ticket:

## Blocked by

- #906

And here is the real declaration appended by the skill:

## Blocked by

None — can start immediately.
"""


def test_two_visible_sections_are_unresolved_not_first_wins():
    got = read([issue(1, body=QUOTED_THEN_REAL)], states={906: "open"})
    assert numbers(got["unresolved"]) == [1], got
    assert got["blocked"] == [] and got["unblocked"] == [], got


def test_the_ambiguity_reason_is_not_the_silence_reason():
    got = read([issue(1, body=QUOTED_THEN_REAL)])
    why = got["unresolved"][0]["why"]
    assert "more than once" in why, why
    assert "states nothing" not in why, why


def test_a_fenced_quotation_beside_one_declaration_is_not_ambiguous():
    body = "```\n## Blocked by\n\n- #906\n```\n\n## Blocked by\n\nNone.\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_quotation_beside_one_declaration_is_not_ambiguous():
    # Indented four spaces or more is an indented code block, not a heading.
    body = "    ## Blocked by\n\n    - #906\n\n## Blocked by\n\nNone.\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_two_inline_lines_in_the_preamble_are_ambiguous():
    body = "Blocked by: #7\nBlocked by: None\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unresolved"]) == [1], got
    assert "more than once" in got["unresolved"][0]["why"], got


def test_an_ambiguous_spec_parent_stays_unresolved():
    got = read([issue(1, body=QUOTED_THEN_REAL, labels=("ready-for-agent", "spec"))])
    assert numbers(got["unresolved"]) == [1], got
    assert "more than once" in got["unresolved"][0]["why"], got


@pytest.mark.parametrize(
    "quoted", ["    Blocked by: #7", "\tBlocked by: #7"], ids=["four-spaces", "tab"]
)
def test_an_indented_inline_line_is_a_quotation_not_a_declaration(quoted):
    # Four spaces or a tab is an indented code block. Beside a real inline
    # line it must not make the body ambiguous.
    body = quoted + "\nBlocked by: None\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], (quoted, got)


def test_an_indented_section_after_a_real_one_adds_nothing_to_its_answer():
    # The indent bound kept the quoted heading from counting as a second
    # declaration, but its lines still joined the real section's payload
    # and its `#906` blocked the ticket.
    body = "## Blocked by\n\nNone\n\n    ## Blocked by\n\n    - #906\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_quoted_line_after_a_real_section_adds_nothing_to_its_answer():
    body = "## Blocked by\n\nNone\n\n> Blocked by: #906\n> - #906\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_tab_indented_line_after_a_real_section_adds_nothing_to_its_answer():
    body = "## Blocked by\n\nNone\n\n\t- #906\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_fence_marker_in_a_quotation_does_not_swallow_the_real_declaration():
    # CommonMark reads a four-space-indented ``` as indented code, not a
    # fence opener. A reader that opens a fence on it anyway, with no
    # closer in the quoted block, discards every later line — including the
    # real, unindented declaration.
    body = "Quoting another ticket:\n\n    ```\n    some quoted code\n\n## Blocked by\n\nNone\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_a_tab_indented_fence_marker_in_a_quotation_does_not_swallow_the_real_declaration():
    # Same bug as above, tab rather than four spaces — CommonMark treats a
    # tab the same way (the four-space fixture alone leaves this half of
    # the bound unwitnessed).
    body = "Quoting another ticket:\n\n\t```\n\tsome quoted code\n\n## Blocked by\n\nNone\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_closer_does_not_end_an_unindented_fence_early():
    # The closer half of the same bound: CommonMark bounds a closing
    # fence marker the same way as an opener — a 4-space-indented ```
    # inside a real, unindented fence is quoted content, not the closer,
    # so the fence stays open through it and the quoted `## Blocked by`
    # inside stays quoted.
    body = (
        "```\nquoted example:\n    ```\n\n## Blocked by\n\nNone.\n```\n\n"
        "## Blocked by\n\n- #7\n"
    )
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


NO_BLOCKERS = "Blocked by: None"


def spec_parent(number=483, labels=("spec",)):
    """The parent issue as `/issues/<n>/parent` answers: a full issue object.
    Its labels omit the queried one by default, the shape a real spec
    parent had: it carried `spec` and no `ready-for-agent`."""
    out = issue(number, labels=labels)
    out["repository_url"] = "https://api.github.com/repos/owner/repo"
    return out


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
        native={2: T.TrackerError("boom")},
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
        landed={"spec-483": T.TrackerError("gh down")},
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
        raise T.TrackerError("gh down")

    with pytest.raises(T.TrackerError):
        F.fetch_landed(gh_tracker(run), "spec-483")


def test_fetch_landed_refuses_an_answer_that_is_not_a_list():
    with pytest.raises(T.TrackerError):
        F.fetch_landed(gh_tracker(lambda a: {"message": "x"}), "spec-483")


def blocker(number, state="open", repo="owner/repo"):
    return {
        "number": number,
        "state": state,
        "repository_url": f"https://api.github.com/repos/{repo}",
    }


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


def test_fetch_native_blockers_refuses_a_blocker_in_another_repo():
    with pytest.raises(T.TrackerError):
        gh_tracker(native_run([blocker(1, repo="other/repo")])).native_blockers(
            issue(2)
        )


@pytest.mark.parametrize(
    "bad",
    [[{"state": "open"}], ["nope"], [{"number": "1", "state": "open"}]],
    ids=["no-number", "not-a-dict", "string-number"],
)
def test_fetch_native_blockers_refuses_a_malformed_entry(bad):
    with pytest.raises(T.TrackerError):
        gh_tracker(native_run(bad)).native_blockers(issue(2))


def test_fetch_native_blockers_refuses_an_answer_that_is_not_pages():
    with pytest.raises(T.TrackerError):
        gh_tracker(lambda a: {"message": "x"}).native_blockers(issue(2))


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


# A `#` line indented to column four is a code block in CommonMark, not a
# heading. `visible()` drops a line opening with four spaces or a tab, but not
# one opening with a space and then a tab — the tab still reaches column four.
# That line reaches every reader, so only the shared `HEADING` rule keeps it
# from opening or ending a section: the same body must read the same in all
# three.
def test_heading_rule_allows_three_spaces_and_refuses_four():
    assert F.HEADING.match("   ## Blocked by")
    assert not F.HEADING.match("    ## Blocked by")
    assert not F.HEADING.match("\t## Blocked by")


def test_section_reads_to_next_heading():
    body = "## A\n\none\ntwo\n\n  ## B\n\nthree\n"
    assert (
        F.section(body, re.compile(r"^ {0,3}#{1,6}[ \t]+a[ \t]*$", re.I)) == "one\ntwo"
    )
    assert F.section(body, re.compile(r"^ {0,3}#{1,6}[ \t]+nope$", re.I)) is None


def test_three_readers_agree_on_an_indented_heading():
    import closing_ticket as T
    import closure as C

    code = " \t"  # a space then a tab: column four, and `visible()` keeps it
    body = (
        f"{code}## Include closure\n- decoy\n\n"
        f"{code}## End-to-end seam\n- **Seam**: `decoy`\n\n"
        f"## Blocked by\n\n- #7\n{code}# ends nothing\nmore\n\n"
        f"## Include closure\n\n- None\n{code}# ends nothing\nmore\n\n"
        f"## End-to-end seam\n\n- **Seam**: `make`\n{code}# wrapped\n"
        "- **Blind to**: x\n"
    )
    assert F.visible([f"{code}# x"]) == [(0, f"{code}# x")]
    assert F.blocked_by_section(body) == f"- #7\n{code}# ends nothing\nmore"
    assert C.declaration_section(body) == f"- None\n{code}# ends nothing\nmore"
    assert T.declaration(body) == {"seam": "`make` # wrapped", "blind to": "x"}


@pytest.fixture(autouse=True)
def no_settle_pause(monkeypatch):
    monkeypatch.setattr(F, "SETTLE_SECONDS", 0)


def ticket(number, **kw):
    """A clear, unblocked ticket: the native summary says every blocker closed."""
    return issue(number, blocked_by=0, total_blocked_by=2, **kw)


class Flaky(T.MemoryTracker):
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
    monkeypatch.setattr(F.time, "sleep", slept.append)
    monkeypatch.setattr(F, "SETTLE_SECONDS", 3.0)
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
    with pytest.raises(T.TrackerError):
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
    with pytest.raises(T.TrackerError):
        F.frontier("owner/repo", "ready-for-agent", tracker=t)


def _settle_seconds(env_value):
    """`SETTLE_SECONDS` as a fresh import of frontier.py reads it."""
    env = {k: v for k, v in os.environ.items() if k != "FRONTIER_SETTLE_SECONDS"}
    if env_value is not None:
        env["FRONTIER_SETTLE_SECONDS"] = env_value
    code = f"import sys; sys.path.insert(0, {str(Path(F.__file__).parent)!r}); import frontier; print(frontier.SETTLE_SECONDS)"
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


def test_an_unreadable_other_spec_landing_stays_blocked_and_says_so_2485():
    got = read(
        [issue(2, body=SECTION_ON_1)],
        states={1: "open"},
        landed={"spec-999": T.TrackerError("boom")},
        parents=TWO_SPECS,
    )
    assert numbers(got["blocked"]) == [2], got
    assert "landing lookup failed: boom" in got["blocked"][0]["why"], got


@pytest.mark.parametrize(
    "listing",
    [[], [issue(1, assignees=("me",))]],
    ids=["empty", "all-claimed"],
)
def test_an_empty_frontier_names_the_label_2485(monkeypatch, capsys, listing):
    monkeypatch.setattr(T, "GhTracker", lambda repo: T.MemoryTracker(listing))
    monkeypatch.setattr(F, "SETTLE_SECONDS", 0)
    assert F.main(["frontier.py", "owner/repo", "ready-for-agent"]) == 0
    assert "`ready-for-agent`" in capsys.readouterr().out
