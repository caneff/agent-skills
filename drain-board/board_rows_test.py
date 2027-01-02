import time

import board_state

NOW = board_state.epoch("2026-12-19T12:00:00Z")


def at(seconds_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - seconds_ago))


def job(lines, status="alive", exit_info=None, repo="/r/a"):
    return {
        "name": "drain-a",
        "repo": repo,
        "status": status,
        "exit": exit_info,
        "progress": [(at(s), t) for s, t in lines],
    }


def view_of(jobs, queue=(), triage=2):
    counts = {"/r/a": {"ready": 1, "human": 0, "triage": {"total": triage}}}
    return board_state.build([("a", "/r/a")], jobs, counts, NOW, queue)["rows"][0][
        "view"
    ]


RUNNING = [
    (600, "bundle started: #5 Fix it; #6 More  host session a-host"),
    (300, f"step: seam x  until {at(-900)} (wall clock)"),
]


def test_a_live_drain_is_running_with_step_bundle_times_and_no_drain_button():
    v = view_of([job(RUNNING)])
    assert (v["status"], v["step"]) == ("running", "seam")
    assert v["bundle"]["tickets"] == [5, 6]
    assert (v["started"], v["last_line"]) == (NOW - 600, NOW - 300)
    assert v["actions"] == {"drain": False, "triage": True}


def test_a_drain_past_its_stated_deadline_is_stalled():
    late = [
        (600, "bundle started: #5 Fix it  host session a-host"),
        (300, f"step: seam x  until {at(100)} (wall clock)"),
    ]
    v = view_of([job(late)])
    assert v["status"] == "stalled" and "Overdue" in v["why"]
    assert v["actions"]["drain"] is False


def test_a_repo_waiting_in_the_queue_is_queued_without_a_drain_button():
    v = view_of([], queue=["/r/a"])
    assert v["status"] == "queued" and v["actions"]["drain"] is False


def test_a_finished_drain_lists_done_bundles_newest_first_with_pr_and_outcome():
    lines = [
        (900, "bundle started: #5 Fix it  host session a-host"),
        (800, "bundle ended: #5  merged  https://github.com/o/r/pull/2984  abc"),
        (700, "bundle started: #7 Other  host session a-host"),
        (600, "bundle ended: #7  handed to Chris: done with no PR"),
        (500, "bundle started: #8 Later  host session a-host"),
        (400, "bundle ended: #8  deferred: line"),
    ]
    v = view_of(
        [job(lines, "dead", {"rc": "0", "cause": "exit", "ended": at(400)})], triage=0
    )
    assert v["status"] == "finished"
    assert [(b["tickets"], b["outcome"], b["pr"]) for b in v["done"]] == [
        ([8], "deferred", None),
        ([7], "handed", None),
        ([5], "merged", 2984),
    ]
    assert v["done"][2]["url"] == "https://github.com/o/r/pull/2984"
    assert v["done"][2]["title"] == "Fix it"
    assert v["actions"] == {"drain": True, "triage": False}
    assert (v["started"], v["last_line"], v["live"]) == (None, NOW - 400, False)


def test_a_killed_drain_shows_no_bundle_in_flight_and_no_start_time():
    v = view_of([job(RUNNING, "killed")])
    assert (v["status"], v["bundle"], v["started"]) == ("failed", None, None)
    assert v["last_line"] == NOW - 300


def test_triage_hides_on_a_count_of_zero_and_stays_while_the_count_is_unread():
    def triage(counts):
        rows = board_state.build([("a", "/r/a")], [], {"/r/a": counts}, NOW)["rows"]
        return rows[0]["view"]["actions"]["triage"]

    assert triage(None) is True
    assert triage({"ready": 0, "human": 0, "triage": {"total": 0}}) is False


def test_a_failed_drain_is_failed():
    v = view_of(
        [
            job(
                [(100, "stopped: boom")],
                "dead",
                {"rc": "1", "cause": "exit", "ended": at(100)},
            )
        ]
    )
    assert v["status"] == "failed"


def test_an_old_drain_is_idle_and_lists_nothing():
    old = [(5 * 86400, "bundle ended: #5  merged  https://x/pull/9  abc")]
    v = view_of(
        [job(old, "dead", {"rc": "0", "cause": "exit", "ended": at(5 * 86400)})]
    )
    assert (v["status"], v["done"]) == ("idle", [])


def test_a_repo_with_no_drain_is_idle_with_both_buttons():
    v = view_of([])
    assert v["status"] == "idle" and v["actions"] == {"drain": True, "triage": True}


def test_a_drain_job_run_could_not_read_is_unknown_not_idle_or_finished():
    v = view_of([job(RUNNING, "unknown")])
    assert v["status"] == "unknown" and v["actions"]["drain"] is False


def test_hovercards_are_prefetched_for_handed_and_deferred_done_bundles_too():
    import board_server

    lines = [
        (900, "bundle started: #7 Other  host session a-host"),
        (800, "bundle ended: #7  handed to Chris: done with no PR"),
        (700, "bundle started: #8 Later  host session a-host"),
        (600, "bundle ended: #8  deferred: line"),
        (500, "bundle started: #9 Open one  host session a-host"),
    ]
    counts = {"/r/a": {"ready": 1, "human": 0, "triage": {"total": 0}}}
    jobs = [job(lines), job(lines, repo="/r/unlisted")]
    state = board_state.build([("a", "/r/a")], jobs, counts, NOW)
    assert len(state["rows"]) == 2
    assert board_server.shown_tickets(state) == {("/r/a", 7), ("/r/a", 8), ("/r/a", 9)}


def agy_job(lines, **kw):
    j = job(lines, repo="/r/a", **kw)
    j["name"] = "drain-a-agy"
    return j


def test_two_live_drains_of_one_repo_each_show_their_own_bundle():
    other = agy_job([(500, "bundle started: #9 Other  host session a-host-agy")])
    v = view_of([job(RUNNING), other])
    assert v["status"] == "running" and v["bundle"]["tickets"] == [5, 6]
    (also,) = v["also"]
    assert (also["job"], also["state"], also["stalled"]) == (
        "drain-a-agy",
        "running",
        False,
    )
    assert also["bundle"]["tickets"] == [9]


def test_a_second_live_drain_between_bundles_and_its_stall_are_shown_and_its_done_bundles_counted():
    late = [
        (900, "bundle started: #3 Old  host session a-host-agy"),
        (800, "bundle ended: #3  merged  https://x/pull/30  m1"),
        (700, f"step: seam x  until {at(100)} (wall clock)"),
    ]
    v = view_of([job(RUNNING), agy_job(late)])
    (also,) = v["also"]
    assert also["bundle"] is None and also["stalled"] is True
    assert [b["tickets"] for b in v["done"]] == [[3]]


def test_a_finished_drain_that_ended_later_than_a_live_one_never_outranks_it():
    done = agy_job(
        [(100, "bundle started: #3 Old  host session a-host"), (50, "ended: x")],
        status="finished",
        exit_info={"rc": "0", "ended": at(10)},
    )
    v = view_of([done, job(RUNNING)])
    assert v["status"] == "running" and v["bundle"]["tickets"] == [5, 6]
    assert v["also"] == []


def test_a_second_drains_hand_over_is_a_card_of_the_repo():
    failed = agy_job(
        [
            (900, "bundle started: #3 Old  host session a-host"),
            (800, "bundle ended: #3  handed to Chris: why"),
        ],
        status="finished",
        exit_info={"rc": "0", "ended": at(700)},
    )
    counts = {"/r/a": {"ready": 1, "human": 0, "triage": {"total": 1}}}
    state = board_state.build([("a", "/r/a")], [job(RUNNING), failed], counts, NOW)
    assert [c["job"] for c in state["needs_you"]] == ["drain-a-agy"]
