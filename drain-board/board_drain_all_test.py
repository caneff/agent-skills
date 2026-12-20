"""Drain all against the fixture world and a fake `job-run` whose admission the test sets:
who starts, who queues in ready order, the queue surviving a restart, and a drain ending."""

import json
import threading
import time
import urllib.error
import urllib.request

import board_actions
import board_limits
import board_queue
import board_server
import pytest
from board_api_test import label, stamp
from board_testlib import EventStream, blocked_by, page_token
from board_testlib import counted_state as state_of

READY = {"labels": label("ready-for-agent"), "blockedBy": blocked_by()}
BLOCKED = {"labels": label("ready-for-agent"), "blockedBy": blocked_by((1, "OPEN"))}

ADMITTING_JOB_RUN = """#!/usr/bin/env python3
import os, sys, time

def say_first_line(name, text="bundle started: #1 X"):
    d = os.environ["DRAIN_BOARD_JOBS_DIR"]
    os.makedirs(os.path.join(d, name), exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    open(os.path.join(d, name, "progress"), "w").write(stamp + " " + text + "\\n")

d = os.environ["FAKE_STATUS_DIR"]
if sys.argv[1] == "--status":
    path = os.path.join(d, sys.argv[2])
    print(open(path).read().strip() if os.path.exists(path) else "unknown")
    sys.exit(0)
open(os.path.join(d, "calls"), "a").write(sys.argv[2] + "\\n")
live = os.path.join(d, "live-" + sys.argv[2])
if os.path.exists(live):
    sys.stderr.write(f"job-run: run '{sys.argv[2]}' is already live\\n")
    sys.exit(1)
slots = os.path.join(d, "slots")  # how many more starts job-run admits
left = int(open(slots).read()) if os.path.exists(slots) else 0
if left <= 0:
    sys.stderr.write("job-run: not enough free memory: cap 3072M exceeds 1000M free\\n")
    sys.exit(1)
open(slots, "w").write(str(left - 1))
limited = os.path.join(d, "ratelimited")  # the drain dies at its first gh call
if os.path.exists(limited):
    say_first_line(sys.argv[2], "drain.py: gh api user --jq .login: gh: API rate limit exceeded for user ID 1 (HTTP 403)")
    open(os.path.join(os.environ["DRAIN_BOARD_JOBS_DIR"], sys.argv[2], "exit"), "w").write("rc=1\\ncause=exit\\n")
    sys.exit(0)
crashed = os.path.join(d, "crashed")  # exits non-zero for a reason that is not quota
if os.path.exists(crashed):
    say_first_line(sys.argv[2], "drain.py: not owned by the caller")
    open(os.path.join(os.environ["DRAIN_BOARD_JOBS_DIR"], sys.argv[2], "exit"), "w").write("rc=1\\ncause=exit\\n")
    sys.exit(0)
if os.path.exists(os.path.join(d, "titled")):  # a ticket title that names a limit, drain alive
    say_first_line(sys.argv[2], "bundle started: #9 handle a secondary rate limit")
    sys.exit(0)
if os.path.exists(os.path.join(d, "silent")):  # alive, but no output yet
    sys.exit(0)
say_first_line(sys.argv[2])
"""


GH_API_USER = """elif sys.argv[1:4] == ["api", "-i", "user"]:
    reset = os.path.join(os.environ["FAKE_STATUS_DIR"], "reset")
    if not os.path.exists(reset):
        sys.exit(0)
    print("HTTP/2.0 403 Forbidden")
    print("X-Ratelimit-Remaining: 0")
    print("X-Ratelimit-Reset: " + open(reset).read().strip())
    sys.exit(1)
"""


@pytest.fixture
def busy(world, tmp_path):
    """Five repos with 1 to 5 ready tickets (so the ready order is eps, delta, gamma,
    beta, alpha), and a job-run admitting `busy.admit(n)` more starts."""
    names = ["alpha", "beta", "gamma", "delta", "eps"]
    for n in names[2:]:
        world.repos[n] = tmp_path / "src" / n
        world.repos[n].mkdir(parents=True)
    (tmp_path / "REPOS.md").write_text(
        "Active repos.\n\n"
        + "".join(f"- {n}: `{world.repos[n]}`. Desc.\n" for n in names)
    )
    for i, n in enumerate(names):
        world.issues(n, [READY] * (i + 1) + [BLOCKED])
    (tmp_path / "bin" / "job-run").write_text(ADMITTING_JOB_RUN)
    gh = (
        tmp_path / "bin" / "gh"
    )  # the fixture gh, plus a `gh api -i user` that can be limited
    gh.write_text(
        gh.read_text().replace(
            "else:\n    print(open", GH_API_USER + "else:\n    print(open", 1
        )
    )
    status = tmp_path / "status"

    class Busy:
        def admit(self, n):
            (status / "slots").write_text(str(n))

        def already_live(self, name):
            (status / f"live-{name}").write_text("")

        def silent(self):
            (status / "silent").write_text("")

        def rate_limited(self, reset):
            (status / "ratelimited").write_text("")
            (status / "reset").write_text(str(int(reset)))

        def flag(self, name):
            (status / name).write_text("")

        def lift(self):
            (status / "ratelimited").unlink()

        def tried(self):
            calls = status / "calls"
            return calls.read_text().split() if calls.exists() else []

    return Busy()


def queued_of(state):
    return {r["name"]: r["queued"] for r in state["rows"]}


def drain_all(port, token="from-page"):
    state_of(port)  # counts arrive
    if token == "from-page":
        token = page_token(port)
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/drain-all",
        data=b"{}",
        headers={"X-Board-Token": token, "Origin": f"http://127.0.0.1:{port}"},
        method="POST",
    )
    with urllib.request.urlopen(request) as r:
        return json.loads(r.read())


def short(world, result):
    names = {str(p): n for n, p in world.repos.items()}
    return {k: [names[x] for x in result[k]] for k in ("started", "queued")}


@pytest.fixture
def fast_server(world):
    """`start()` makes a server whose queue worker advances every 50 ms."""
    servers = []

    def start():
        server = board_server.make_server(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1]

    yield start
    for server in servers:
        server.shutdown()


def test_two_start_and_the_rest_queue_in_ready_order(world, get, busy):
    busy.admit(2)
    result = drain_all(get.port)
    assert short(world, result) == {
        "started": ["eps", "delta"],
        "queued": ["gamma", "beta", "alpha"],
    }
    assert busy.tried() == ["drain-eps", "drain-delta", "drain-gamma"]
    assert queued_of(get()) == {
        "eps": None,
        "delta": None,
        "gamma": 1,
        "beta": 2,
        "alpha": 3,
    }


def test_a_repo_with_nothing_ready_or_a_live_drain_is_skipped(world, get, busy):
    world.issues("alpha", [BLOCKED])
    world.drain(
        "drain-eps",
        world.repos["eps"],
        [("2999-01-01T00:00:00Z", "bundle started: #5 X  pane p")],
        alive="alive",
    )
    busy.admit(9)
    result = drain_all(get.port)
    assert short(world, result) == {
        "started": ["delta", "gamma", "beta"],
        "queued": [],
    }


def test_a_drain_ending_starts_the_next_queued_repo(
    world, busy, fast_server, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_QUEUE_SECONDS", "0.05")
    port = fast_server()
    time.sleep(0.3)  # the start-up pass finds no queue yet
    busy.admit(1)
    drain_all(port)
    assert busy.tried() == ["drain-eps", "drain-delta"]
    busy.admit(1)  # job-run has room, but no drain has ended: nothing is tried
    time.sleep(0.5)
    assert busy.tried() == ["drain-eps", "drain-delta"]
    world.drain(  # a drain ends
        "drain-other",
        world.repos["alpha"],
        [(stamp(0), "ended: --once reached")],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(0)},
    )
    for _ in range(100):
        if len(busy.tried()) > 2:
            break
        time.sleep(0.05)
    assert busy.tried()[2] == "drain-delta"
    for _ in range(100):  # and the queue file moved on
        queued = queued_of(state_of(port))
        if queued["delta"] is None:
            break
        time.sleep(0.05)
    assert queued == {"eps": None, "delta": None, "gamma": 1, "beta": 2, "alpha": 3}


def test_a_refusal_that_is_not_for_memory_is_reported_and_the_rest_still_start(
    world, get, busy
):
    busy.admit(9)
    busy.already_live("drain-delta")
    result = drain_all(get.port)
    assert short(world, result) == {
        "started": ["eps", "gamma", "beta", "alpha"],
        "queued": [],
    }
    assert [r["repo"] for r in result["refused"]] == [str(world.repos["delta"])]
    assert "already live" in result["refused"][0]["text"]


def test_an_unreadable_queue_is_refused_and_left_as_it_was(world, get, busy, tmp_path):
    queue = tmp_path / "cache" / "queue.json"
    queue.parent.mkdir(parents=True)
    queue.write_text("{not json")
    busy.admit(9)
    state_of(get.port)
    with pytest.raises(urllib.error.HTTPError) as err:
        drain_all(get.port)
    assert err.value.code == 500 and str(queue) in err.value.read().decode()
    assert queue.read_text() == "{not json"
    assert busy.tried() == []


def test_a_queue_pass_that_raises_does_not_stop_the_queue(
    world, busy, fast_server, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_QUEUE_SECONDS", "0.05")
    calls = []

    def advance():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("fork failed")
        return []

    monkeypatch.setattr(board_server.board_queue, "advance", advance)
    fast_server()
    for _ in range(100):
        if len(calls) >= 2:
            break
        time.sleep(0.05)
    assert len(calls) >= 2


def test_a_restarted_server_still_holds_the_queue(world, get, busy, fast_server):
    busy.admit(1)
    drain_all(get.port)
    state = state_of(fast_server())  # a second server, as after a restart
    assert queued_of(state)["delta"] == 1


def test_drain_all_without_the_token_starts_nothing(world, get, busy):
    busy.admit(5)
    with pytest.raises(urllib.error.HTTPError) as err:
        drain_all(get.port, token="wrong")
    assert err.value.code == 403
    assert busy.tried() == []


def test_the_event_stream_pushes_the_queue_the_moment_drain_all_leaves_one(
    world, busy, monkeypatch
):
    server = board_server.make_server(port=0, tick=0.05, counts_every=1000)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    state_of(port)  # counts are in the cache before the stream reads them
    next_event = EventStream(port)
    try:
        assert queued_of(next_event())["delta"] is None
        busy.admit(1)
        drain_all(port)
        seen = next_event()
        while queued_of(seen)["delta"] is None:  # the drain's own events may come first
            seen = next_event()
        assert queued_of(seen)["delta"] == 1
    finally:
        next_event.close()
        server.shutdown()


def test_a_drain_alive_but_silent_is_not_started_and_the_pass_goes_on(
    world, get, busy, monkeypatch
):
    monkeypatch.setattr(board_actions, "FIRST_READ_SECONDS", 0.3)
    busy.admit(9)
    busy.silent()
    result = drain_all(get.port)
    assert result["started"] == []
    assert len(result["refused"]) == 5
    assert "not past its first GitHub read" in result["refused"][0]["text"]


def test_a_rate_limited_drain_stops_the_pass_and_holds_the_rest_untried(
    world, get, busy
):
    busy.admit(9)
    busy.rate_limited(time.time() + 3600)
    result = drain_all(get.port)
    assert short(world, result) == {
        "started": [],
        "queued": ["eps", "delta", "gamma", "beta", "alpha"],
    }
    assert busy.tried() == ["drain-eps"]  # the rest were never tried
    assert result["refused"] == []
    assert (
        "rate limit" in result["held"] and "API rate limit exceeded" in result["held"]
    )
    assert get()["drain_hold"] == result["held"]
    assert queued_of(get())["eps"] == 1


def test_the_hold_ends_at_the_reset_time_gh_api_i_user_gives(world, get, busy):
    busy.admit(9)
    reset = int(time.time()) + 3600
    busy.rate_limited(reset)
    drain_all(get.port)
    hold = json.loads(board_queue.hold_file().read_text())
    assert hold["until"] == reset


def test_advance_waits_for_the_reset_and_then_tries_the_queue(world, get, busy):
    busy.admit(9)
    busy.rate_limited(time.time() + 3600)
    drain_all(get.port)
    busy.lift()
    assert board_queue.advance() == []  # a drain ended, the limit has not reset
    assert busy.tried() == ["drain-eps"]
    board_queue.hold_file().write_text(
        json.dumps({"reason": "x", "until": time.time() - 1})
    )
    assert len(board_queue.advance()) == 5  # reset passed: the queue is tried
    assert get()["drain_hold"] is None


def test_an_unreadable_hold_stops_drain_all_instead_of_being_ignored(world, get, busy):
    busy.admit(9)
    state_of(get.port)
    board_queue.hold_file().parent.mkdir(parents=True, exist_ok=True)
    board_queue.hold_file().write_text("{nope")
    with pytest.raises(urllib.error.HTTPError) as err:
        drain_all(get.port)
    assert err.value.code == 500
    assert busy.tried() == []


def test_a_drain_that_exits_non_zero_for_another_reason_is_not_started(
    world, get, busy
):
    busy.admit(9)
    busy.flag("crashed")
    result = drain_all(get.port)
    assert result["started"] == []
    assert result["held"] is None
    assert "not owned" in result["refused"][0]["text"]
    assert len(busy.tried()) == 5  # not a quota stop: every repo is still tried


def test_a_running_drain_whose_ticket_title_names_a_limit_is_started(world, get, busy):
    busy.admit(1)
    busy.flag("titled")
    result = drain_all(get.port)
    assert short(world, result)["started"] == ["eps"]
    assert result["held"] is None


def test_drain_all_during_a_hold_tries_nothing(world, get, busy):
    busy.admit(9)
    state_of(get.port)
    board_queue.hold_file().parent.mkdir(parents=True, exist_ok=True)
    board_queue.hold_file().write_text(
        json.dumps({"reason": "held", "until": time.time() + 600})
    )
    result = drain_all(get.port)
    assert result["started"] == [] and result["held"] == "held"
    assert len(result["queued"]) == 5
    assert busy.tried() == []


def test_advance_refused_for_quota_sets_the_hold_and_keeps_the_queue(world, get, busy):
    busy.admit(1)
    drain_all(get.port)  # eps starts, the rest wait for memory
    busy.admit(9)
    busy.rate_limited(time.time() + 3600)
    assert board_queue.advance() == []
    assert board_queue.held() is not None
    assert len(board_queue.read()) == 4


def test_a_hold_that_lifts_moves_the_queue_with_no_drain_ending(
    world, busy, fast_server, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_QUEUE_SECONDS", "0.05")
    port = fast_server()
    busy.admit(9)
    busy.rate_limited(time.time() + 3600)
    drain_all(port)
    busy.lift()
    board_queue.hold_file().write_text(
        json.dumps({"reason": "x", "until": time.time() + 0.5})
    )
    for _ in range(100):
        if len(busy.tried()) > 1:
            break
        time.sleep(0.1)
    assert len(busy.tried()) > 1


def test_an_older_runs_files_are_not_this_runs_first_read(world):
    world.drain("drain-old", world.repos["alpha"], [("2026-01-01T00:00:00Z", "old")])
    assert board_actions.first_read("drain-old", time.time_ns() + 10**9) is None


def test_a_secondary_limits_retry_after_wins_over_the_primary_reset(world, tmp_path):
    (tmp_path / "bin" / "gh").write_text(
        "#!/usr/bin/env python3\nprint('Retry-After: 60')\nprint('X-Ratelimit-Reset: 9999999999')\nimport sys; sys.exit(1)\n"
    )
    reset = board_limits.rate_limit_reset()
    assert reset is not None and reset < time.time() + 120


def test_a_successful_probe_gives_no_reset_so_the_hold_is_the_fallback(
    world, get, busy
):
    busy.admit(9)
    busy.flag("ratelimited")  # the drain is refused, yet fake `gh api -i user` succeeds
    result = drain_all(get.port)
    hold = json.loads(board_queue.hold_file().read_text())
    assert hold["until"] > time.time() + board_queue.HOLD_FALLBACK_SECONDS - 30
    assert "no reset time read" in result["held"]


def test_an_unreadable_hold_file_shows_on_the_board(world, get):
    board_queue.hold_file().parent.mkdir(parents=True, exist_ok=True)
    board_queue.hold_file().write_text("{nope")
    assert "cannot read the Drain all hold" in get()["drain_hold"]
