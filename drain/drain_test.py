"""Tests for `drain`: the top loop: limits, progress lines and the closing summary. The
seam and the sandbox: `drain/drain_sandbox.py`.
"""

import os
import select
import subprocess
import sys
import time
from pathlib import Path

import drain_claims
import drain_config
import drain_errors
import drain_finish
import drain_queue
import drain_shell
import drain_work
from drain_sandbox import DRAIN, HERE, write

import drain


def test_the_consecutive_failure_stop_fires_at_the_counters_limit_and_names_the_log_dir():
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    assert (
        drain.consecutive_failure_stop(ctx, drain_config.MAX_CONSECUTIVE_FAILURES - 1)
        is None
    )
    stop = drain.consecutive_failure_stop(ctx, drain_config.MAX_CONSECUTIVE_FAILURES)
    assert (
        stop.startswith(
            f"{drain_config.MAX_CONSECUTIVE_FAILURES} bundles in a row went to Chris"
        )
        and "/logs" in stop
    )


def test_record_bundle_files_results_resets_failures_and_hands_a_failed_bundle_to_chris(
    monkeypatch,
):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    monkeypatch.setattr(
        drain_work,
        "hand_to_chris",
        lambda ctx, anchor, *_: [anchor, anchor + 1],
    )
    prog = drain.Progress(None)
    prog.started.append(1)
    prog.failures = 1
    ok = {
        "outcome": drain_finish.MERGED,
        "tickets": [1],
        "via": "PR #9",
        "sha": "abc",
        "note": "",
    }
    assert drain.record_bundle(ctx, prog, 1, drain_config.TICKET, [ok], None) is None
    assert (prog.merged, prog.done, prog.failures, prog.started) == ([ok], 1, 0, [])
    assert (
        drain.record_bundle(ctx, prog, 5, drain_config.TICKET, None, "red seam") is None
    )
    assert (prog.handed, prog.done, prog.failures) == ([([5, 6], "red seam")], 3, 1)
    assert "in a row went to Chris" in drain.record_bundle(
        ctx, prog, 7, drain_config.TICKET, None, "red seam"
    )


def test_a_failed_hand_off_still_prints_the_bundle_ended_line_for_the_stopped_bundle(
    monkeypatch,
):
    said = []
    monkeypatch.setattr(drain_shell, "say", said.append)
    monkeypatch.setattr(drain, "consecutive_failure_stop", lambda *_: None)

    def refuse(ctx, anchor, *_):
        raise drain_errors.DrainError("gh issue edit failed: HTTP 502")

    monkeypatch.setattr(drain_work, "hand_to_chris", refuse)
    ctx = type(
        "Ctx",
        (),
        {
            "log_dir": "/logs",
            "repo": "o/r",
            "root": "/nowhere",
            "default": "main",
            "bundle_max": 8,
            "want": None,
        },
    )()
    monkeypatch.setattr(
        drain_work, "survey", lambda ctx, retry=True: ([], [], [], [], [], {})
    )
    monkeypatch.setattr(
        drain_queue, "read_frontier", lambda ctx, retry=True: ([], [], [], [], {})
    )
    monkeypatch.setattr(
        drain_claims,
        "resumable",
        lambda ctx, ended: ((1, drain_config.TICKET) if not ended else None, {}),
    )
    monkeypatch.setattr(
        drain_work,
        "work",
        lambda ctx, anchor, others, resumed, started, *_: (
            started.append(1),
            (None, "red seam"),
        )[1],
    )
    result = drain.drain(ctx, 5, "--max 5")
    assert result.stop == "gh issue edit failed: HTTP 502"
    assert "bundle ended: #1  stopped: gh issue edit failed: HTTP 502" in said


def test_next_anchor_says_why_an_empty_queue_has_no_anchor(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(drain_claims, "resumable", lambda ctx, ended: (None, {}))
    monkeypatch.setattr(
        drain_work, "survey", lambda ctx, retry=True: ([], [], [], [], [], {})
    )
    prog = drain.Progress(None)
    assert drain.next_anchor(None, prog) is None
    assert prog.cause == "queue empty"


def test_every_bundle_of_a_drain_gets_the_same_set_of_rerun_heads(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(drain, "consecutive_failure_stop", lambda *_: None)
    monkeypatch.setattr(drain_work, "hand_to_chris", lambda ctx, anchor, *_: [anchor])
    monkeypatch.setattr(drain_work, "preflight_for_resume", lambda *_: None)
    monkeypatch.setattr(
        drain_claims,
        "resumable",
        lambda ctx, ended: (
            next(((n, drain_config.TICKET) for n in (1, 2) if n not in ended), None),
            {},
        ),
    )
    monkeypatch.setattr(
        drain_work, "survey", lambda ctx, retry=True: ([], [], [], [], [], {})
    )
    monkeypatch.setattr(
        drain_queue, "read_frontier", lambda ctx, retry=True: ([], [], [], [], {})
    )
    seen = []

    def work(ctx, anchor, others, resumed, started, kind, reran, tries):
        seen.append(reran)
        return None, "red seam"

    monkeypatch.setattr(drain_work, "work", work)
    ctx = type("Ctx", (), {"log_dir": "/logs", "repo": "o/r", "want": None})()
    drain.drain(ctx, 5, "--max 5")
    assert len(seen) == 2 and seen[0] is seen[1]


def test_next_anchor_keeps_the_tickets_a_resume_passed_over(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(
        drain_claims, "resumable", lambda ctx, ended: (None, {7: "passed over"})
    )
    monkeypatch.setattr(
        drain_work, "survey", lambda ctx, retry=True: ([], [], [], [], [], {})
    )
    prog = drain.Progress(None)
    drain.next_anchor(None, prog)
    assert prog.mixed == {7: "passed over"}


def test_the_bundle_is_announced_while_its_worker_is_still_building(sb):
    sb.write_state({1: {"title": "first"}, 2: {"title": "second"}})
    hold = str(Path(sb.tmp, "hold"))
    write(hold, "")
    proc = sb.drain_live("--once", env={"TAKE": "2", "HERDR_HOLD_FILE": hold})
    try:
        ready, _, _ = select.select([proc.stdout], [], [], 20)
        assert ready, "no line from drain while its worker was still working"
        line = proc.stdout.readline()
        while not line.startswith("bundle started"):  # the progress lines come first
            line = proc.stdout.readline()
        assert "merged" not in sb.state(), (
            "the bundle merged while its worker was held working"
        )
    finally:
        Path(hold).unlink()
        _out, _ = proc.communicate(timeout=60)
    for part in ("#1 first", "#2 second", "repo-host"):
        assert part in line
    assert proc.returncode == 0


def test_a_merged_bundle_gets_an_end_line_with_its_pr_and_sha(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    sha = sb.state()["merged"][0][1]
    ended = sb.ended_lines(r)
    assert len(ended) == 1, r.stdout
    for part in ("#1", "merged", "https://example.test/pull/101", "m" + sha):
        assert part in ended[0]


def test_a_bundle_handed_to_chris_gets_an_end_line_with_the_reason(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"DRAFT_TICKETS": "1"})
    ended = sb.ended_lines(r)
    assert len(ended) == 1, r.stdout
    assert "handed to Chris" in ended[0]
    assert "draft" in ended[0]


def test_a_herdr_that_cannot_find_the_host_stops_the_drain_before_the_bundle_starts(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_FLAKY": "99"})
    assert r.returncode == 1
    assert "stopped: herdr agent get" in r.stdout, r.stdout
    assert "bundle started" not in r.stdout, "no worker was started"
    assert sb.labels(1) == ["ready-for-agent"], "the claim is withdrawn"


def test_a_bundle_whose_dispatch_failed_after_the_claim_is_still_announced_before_it_ends(
    sb,
):
    sb.write_state({1: {"title": "first"}, 2: {"title": "second"}})
    r = sb.drain("--once", env={"TAKE": "2", "DISPATCH_FAIL_AFTER_CLAIM": "1"})
    lines = [x for x in r.stdout.splitlines() if x.startswith("bundle ")]
    assert [x.split(":")[0] for x in lines] == ["bundle started", "bundle ended"], (
        r.stdout
    )
    assert "#1 first" in lines[0]
    assert "#2 second" in lines[0]


def test_a_refused_dispatch_announces_no_bundle(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"DISPATCH_REFUSE": "1"})
    assert "bundle started:" not in r.stdout
    assert "bundle ended:" not in r.stdout


def test_runs_on_a_repo_whose_owner_is_on_the_owned_list(sb):
    """`chinstrap45` is not the login `me`, but it is on `common/owned-owners.txt` (#2005)."""
    sb.set_origin("ChinStrap45/repo")
    r = sb.drain("--once")
    assert "not owned" not in r.stderr, r.stderr
    assert r.returncode == 0 and "queue empty" in r.stdout, (r.stdout, r.stderr)


def test_the_login_owns_its_repo_whatever_the_case_of_the_origin(sb):
    sb.set_origin("ME/repo")
    r = sb.drain("--once")
    assert "not owned" not in r.stderr, r.stderr
    assert r.returncode == 0, (r.stdout, r.stderr)


def test_refuses_any_repo_when_the_owned_list_cannot_be_read(sb):
    """A lost `common/owned-owners.txt` refuses even the login's own repo (#2005)."""
    sb.write_state({1: {}})
    missing = str(Path(sb.tmp, "missing-list"))
    code = (
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(Path(HERE, os.pardir, 'common'))!r})\n"
        f"import owners; owners.OWNERS_FILE = {missing!r}\n"
        f"sys.argv = [{DRAIN!r}, '--repo', {sb.repo!r}, '--once']\n"
        f"runpy.run_path({DRAIN!r}, run_name='__main__')\n"
    )
    r = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=sb.drain_env()
    )
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert sb.dispatch_runs() == []
    assert (
        "owned-owners list" in r.stderr
        and "missing-list" in r.stderr
        and "Traceback" not in r.stderr
    ), r.stderr


def test_a_drain_run_from_a_linked_worktree_names_the_primary_checkout(sb):
    sb.write_state({1: {}})
    linked = str(Path(sb.tmp, "linked"))
    sb.git(sb.repo, "worktree", "add", "-q", "--detach", linked, "origin/main")
    r = sb.drain("--once", "--repo", linked)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sb.dispatch_runs()[0]["argv"][:2] == ["--repo", sb.repo]
    assert ["agent", "get", "repo-host"] in sb.herdr_calls()


def test_an_empty_queue_says_so(sb):
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "nothing to drain"
    assert "ended: queue empty" in r.stdout
    assert sb.dispatch_runs() == []


def test_an_empty_first_listing_is_read_again_before_drain_gives_up(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LAG_LISTING": "1"})
    assert r.returncode == 0, r.stderr
    assert "nothing to drain" not in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_listing_that_stays_empty_is_read_once_more_and_not_again(sb):
    sb.write_state({})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert sb.state()["ready_reads"] == 2


def test_a_run_that_empties_the_queue_says_so_and_still_exits_zero(sb):
    sb.write_state({1: {}})
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "merged:" in r.stdout
    assert r.stdout.splitlines()[-1] == "ended: queue empty"
    assert not any(x.startswith("stopped:") for x in r.stdout.splitlines())


def test_a_run_that_reaches_once_names_the_limit_and_the_tickets_left(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once")
    assert "ended: --once reached" in r.stdout
    assert "passed over: #2 ready, not started (--once reached)" in r.stdout


def test_a_run_that_reaches_max_names_the_limit_and_the_tickets_left(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--max", "1")
    assert "ended: --max 1 reached" in r.stdout
    assert "passed over: #2 ready, not started (--max 1 reached)" in r.stdout


def test_every_ready_ticket_drain_passed_over_is_named_with_its_reason(sb):
    sb.write_state(
        {
            1: {"body": "## Blocked by\n\n- #2\n"},
            2: {"labels": ["ready-for-agent", "in-progress"]},
            3: {"labels": ["ready-for-agent", "ready-for-human"]},
            4: {"labels": ["ready-for-agent", "needs-info"]},
        }
    )
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert "passed over: #1 blocked by #2" in lines
    assert "passed over: #2 claimed (in-progress)" in lines
    assert "passed over: #3 ready-for-human" in lines
    assert "passed over: #4 label needs-info" in lines
    assert lines[-1] == "ended: queue empty"
    assert sb.dispatch_runs() == []


def test_a_ready_ticket_with_a_kept_workspace_is_named_as_passed_over(sb):
    sb.write_state({1: {}})
    Path(sb.worktree(1)).mkdir(parents=True)
    r = sb.drain()
    assert "passed over: #1 workspace kept" in r.stdout


def test_a_run_that_stops_ends_with_a_line_saying_it_stopped(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain(env={"FAIL_TICKETS": "1 2"})
    assert r.returncode == 1
    assert "stopped: 2 bundles in a row" in r.stdout
    assert r.stdout.splitlines()[-1] == "ended: stopped"


def test_a_ticket_claimed_by_an_assignee_alone_is_not_said_to_carry_in_progress(sb):
    sb.write_state({1: {"assignees": ["me"]}})
    r = sb.drain()
    assert "passed over: #1 claimed (assigned)" in r.stdout.splitlines()
    assert "in-progress" not in r.stdout


def test_a_spec_drain_cannot_start_is_named_when_the_run_ends_on_a_limit(sb):
    sb.write_state({1: {}, 9: {"labels": ["spec"]}, 10: {"parent": 9}})
    r = sb.drain("--once")
    assert "ended: --once reached" in r.stdout
    assert "waiting: ready slices of spec #9, which drain cannot start" in r.stdout


def test_a_limit_exit_lists_what_is_ready_now_not_what_was_ready_at_the_last_read(sb):
    sb.write_state({1: {}, 2: {}})
    # ticket 2 is claimed by another worker while drain builds ticket 1
    r = sb.drain("--once", env={"TAKE_AFTER_BUILD": "2"})
    assert "passed over: #2 claimed (in-progress)" in r.stdout.splitlines()
    assert "ready, not started" not in r.stdout


def test_a_resumed_anchor_under_once_still_reads_the_queue_to_say_what_it_passed_over(
    sb,
):
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "--no-track",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert "not read" not in r.stdout
    assert "passed over: #2 ready, not started (--once reached)" in r.stdout


def test_an_anchor_refusal_does_not_claim_the_queue_was_never_read(sb):
    sb.write_state({1: {}})
    r = sb.drain("--anchor", "5")
    assert r.returncode == 1
    assert "not read (no queue read" not in r.stdout
    assert "ended: stopped" in r.stdout


def test_a_non_empty_queue_never_waits_out_the_retry(sb):

    sb.write_state({1: {}})
    started = time.monotonic()
    r = sb.drain("--once", env={"DRAIN_FRONTIER_RETRY_SECONDS": "60"})
    assert r.returncode == 0, r.stderr
    assert time.monotonic() - started < 30


def test_a_queue_emptied_only_by_dispatch_read_failures_does_not_end_as_a_bare_nothing_to_drain_2303(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain(env={"READ_FAIL_TICKETS": "1"})
    assert "no startable ticket" not in r.stdout, r.stdout
    assert "nothing to drain" not in r.stdout, r.stdout
    assert r.returncode == 1, r.stdout
    assert "stopped: every ready ticket's dispatch could not read GitHub" in r.stdout
    assert "#1 dispatch could not read GitHub for it" in r.stdout


def test_a_deferred_pr_merged_by_hand_is_dropped_from_the_summary_2303(d, ctx):
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(
        [], pr_views={7: {"state": "MERGED"}, 8: {"state": "OPEN"}}
    )
    prog = drain.Progress(None)
    prog.deferred = {
        1: {
            "tickets": [1],
            "via": "u7",
            "pr": 7,
            "line": "x",
            "outcome": drain_finish.DEFERRED,
        },
        2: {
            "tickets": [2],
            "via": "u8",
            "pr": 8,
            "line": "x",
            "outcome": drain_finish.DEFERRED,
        },
        3: {
            "tickets": [3],
            "via": "u9",
            "pr": 9,
            "line": "x",
            "outcome": drain_finish.DEFERRED,
        },
    }
    drain_finish.drop_settled_deferred(ctx, prog)
    assert sorted(prog.deferred) == [2, 3], (
        "merged is dropped; open and unreadable stay"
    )


def test_a_resumed_first_bundle_keeps_the_queue_it_read_as_the_passed_over_list_2303(
    d, ctx, monkeypatch
):
    queue, waiting, passed = (
        [(4, "t4", drain_config.TICKET)],
        [],
        [(4, "workspace kept")],
    )
    monkeypatch.setattr(
        drain_queue,
        "read_frontier",
        lambda ctx, retry: (queue, waiting, [], passed, None),
    )
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(drain_work, "title_of", lambda ctx, n: "t")
    prog = drain.Progress(None)
    drain_work.preflight_for_resume(ctx, prog)
    assert prog.seen == (queue, waiting, passed)


def test_a_chooser_line_whose_other_numbers_are_no_candidates_leaves_a_comment_2303(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"CHOOSER_SAY": "drain bundle: 1 9"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]


def test_a_deferred_result_names_its_pr_2303(d, ctx):
    exc = drain_errors.Deferred("line", view={"number": 7, "url": "u7"})
    assert drain_work.defer(ctx, [1], exc)["pr"] == 7


def test_the_drain_drops_a_deferred_pr_merged_by_hand_before_its_summary_2303(
    d, ctx, monkeypatch
):
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker([], pr_views={7: {"state": "MERGED"}})
    ctx.want = None

    def pick(ctx, prog):
        prog.deferred[1] = {
            "tickets": [1],
            "via": "u7",
            "pr": 7,
            "line": "x",
            "outcome": drain_finish.DEFERRED,
        }
        prog.cause, prog.seen = "queue empty", ([], [], [])

    monkeypatch.setattr(drain, "next_anchor", pick)
    assert drain.drain(ctx, 1, "--once").deferred == []
