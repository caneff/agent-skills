"""The drain board's HTTP API against a fixture world: a temp job folder, a REPOS list,
and a fake `gh` and `job-run` on PATH that answer from files."""

import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import board_server
import board_sources
import pytest
from board_testlib import EventStream, blocked_by, counted_state

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drain"))
import drain_work

FAKE_GH = """#!/usr/bin/env python3
import os, sys
if sys.argv[1:3] == ["issue", "view"]:
    path = os.path.join(os.getcwd(), f"view-{sys.argv[3]}.json")
    if not os.path.exists(path):
        sys.exit("no such issue")
    with open(os.environ["FAKE_STATUS_DIR"] + "/views", "a") as f:
        f.write(sys.argv[3] + "\\n")
    print(open(path).read())
else:
    print(open(os.path.join(os.getcwd(), "issues.json")).read())
"""
FAKE_JOB_RUN = """#!/usr/bin/env python3
import os, sys
print(open(os.path.join(os.environ["FAKE_STATUS_DIR"], sys.argv[2])).read().strip())
"""


def stamp(days_ago):
    return (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def world(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("gh", FAKE_GH), ("job-run", FAKE_JOB_RUN)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    status = tmp_path / "status"
    status.mkdir()
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    repos = {n: tmp_path / "src" / n for n in ("alpha", "beta")}
    for path in repos.values():
        path.mkdir(parents=True)
    (tmp_path / "REPOS.md").write_text(
        "Active repos.\n\n"
        + "".join(f"- {n}: `{p}`. Desc.\n" for n, p in repos.items())
        + "\n## Archived repos\n\n- old: `/x/old`. Gone.\n"
    )
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_STATUS_DIR", str(status))
    monkeypatch.setenv("DRAIN_BOARD_JOBS_DIR", str(jobs))
    monkeypatch.setenv("DRAIN_BOARD_REPOS", str(tmp_path / "REPOS.md"))
    monkeypatch.setenv("DRAIN_BOARD_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("DRAIN_LOG_DIR", str(tmp_path / "drainlogs"))

    class World:
        pass

    w = World()
    w.repos, w.jobs = repos, jobs

    def issues(name, rows):
        path = repos.get(name, name)
        (Path(path) / "issues.json").write_text(json.dumps(rows))

    def drain(job, repo, lines, exit_info=None, alive=None):
        folder = jobs / job
        folder.mkdir()
        (folder / "cmd").write_text(f"drain --repo {repo}\n")
        (folder / "progress").write_text("".join(f"{t} {x}\n" for t, x in lines))
        if exit_info:
            (folder / "exit").write_text(
                "".join(f"{k}={v}\n" for k, v in exit_info.items())
            )
        if alive is not None:
            (status / job).write_text(alive)

    w.issues, w.drain = issues, drain
    issues("alpha", [])
    issues("beta", [])
    return w


@pytest.fixture
def get(world):
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def fetch(path="/api/state"):
        if path.startswith("/api/state"):
            return counted_state(port, path)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as r:
            return r.read()

    fetch.port = port
    yield fetch
    server.shutdown()


def row(state, name):
    return next(r for r in state["rows"] if r["name"] == name)


def label(*names):
    return [{"name": n} for n in names]


def test_a_row_per_active_repo_counts_only_unblocked_ready_and_the_triage_split(
    world, get
):
    world.issues(
        "alpha",
        [
            {"labels": label("ready-for-agent"), "blockedBy": blocked_by()},
            {"labels": label("ready-for-agent"), "blockedBy": blocked_by((1, "OPEN"))},
            {  # blocked only by a closed issue: ready
                "labels": label("ready-for-agent"),
                "blockedBy": blocked_by((2, "CLOSED")),
            },
            {  # claimed by a running drain: frontier.py leaves it out, so does the board
                "labels": label("ready-for-agent", "in-progress"),
                "assignees": [{"login": "caneff"}],
                "blockedBy": blocked_by(),
            },
            {"labels": label("ready-for-human"), "blockedBy": blocked_by()},
            {"labels": [], "blockedBy": blocked_by()},
            {"labels": label("needs-triage"), "blockedBy": blocked_by()},
            {"labels": label("needs-info", "bug"), "blockedBy": blocked_by()},
            {"labels": label("backlog"), "blockedBy": blocked_by()},
        ],
    )
    state = get()
    assert [r["name"] for r in state["rows"]] == ["alpha", "beta"]
    a = row(state, "alpha")
    assert (a["ready"], a["human"]) == (2, 1)
    assert a["triage"] == {
        "unlabeled": 1,
        "needs-triage": 1,
        "needs-info": 1,
        "total": 3,
    }
    assert row(state, "beta")["ready"] == 0


def test_a_drain_finished_two_days_ago_shows_finished_and_its_done_tickets(world, get):
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [
            (stamp(2.1), "bundle started: #5 Fix it  pane alpha-5"),
            (stamp(2.0), "bundle ended: #5  merged  https://x/pull/9  abc"),
            (stamp(2.0), "ended: queue empty"),
        ],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(2.0)},
    )
    d = row(get(), "alpha")["drain"]
    assert (d["state"], d["done"]) == ("finished", [5])


def test_a_drain_finished_four_days_ago_shows_its_age_and_no_done_tickets(world, get):
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [
            (stamp(4.1), "bundle started: #5 Fix it  pane alpha-5"),
            (stamp(4.0), "bundle ended: #5  merged  https://x/pull/9  abc"),
        ],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(4.0)},
    )
    d = row(get(), "alpha")["drain"]
    assert (d["label"], d["done"]) == ("last ran 4 days ago", [])


def test_a_live_drain_shows_running_and_its_bundle_in_flight(world, get):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [
            (stamp(0.1), "bundle ended: #3  merged  https://x/pull/2  abc"),
            (stamp(0.05), "bundle started: #7 Two fixes; #8 More  pane beta-7"),
        ],
        alive="alive drain-beta pid=1",
    )
    d = row(get(), "beta")["drain"]
    assert d["state"] == "running"
    assert d["bundle"] == {"tickets": [7, 8], "title": "Two fixes; #8 More"}
    assert d["done"] == [3]


def test_a_bundle_started_line_from_drain_strips_its_host_session_tail(
    world, get, monkeypatch, capsys
):
    monkeypatch.setattr(drain_work, "title_of", lambda _ctx, _n: "some title")
    drain_work.announce(SimpleNamespace(root="/tmp/repo"), 1, [1])
    line = capsys.readouterr().out.strip()
    assert line == "bundle started: #1 some title  host session repo-host"
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.05), line)],
        alive="alive drain-beta pid=1",
    )
    assert row(get(), "beta")["drain"]["bundle"] == {
        "tickets": [1],
        "title": "some title",
    }


def test_a_bundle_names_each_ticket_once(world, get):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.05), "bundle started: #7 A; #7 A again  pane beta-7")],
        alive="alive drain-beta pid=1",
    )
    assert row(get(), "beta")["drain"]["bundle"]["tickets"] == [7]


def test_a_blocked_by_gh_did_not_shape_as_nodes_leaves_the_counts_unknown(world):
    world.issues("alpha", [{"labels": label("ready-for-agent"), "blockedBy": []}])
    assert board_sources.fetch_counts(world.repos["alpha"]) is None


def test_a_bundle_started_line_lists_its_own_tickets_not_title_mentions(world, get):
    # the line drain writes (drain_work.announce), as sudokupad-scripts' real progress holds it
    line = (
        "bundle started: #1733 Tests: every top-level suite name says which script it tests (#1714); "
        "#1734 Header contract checks cover the Logic Masters scripts (#1714); "
        "#1736 Move redraw-probe to docs/research (#1714)  pane sudokupad-scripts-1733"
    )
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.05), line)],
        alive="alive drain-beta pid=1",
    )
    assert row(get(), "beta")["drain"]["bundle"]["tickets"] == [1733, 1734, 1736]


def test_a_url_in_a_reason_is_not_a_file_link(world, get):
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [
            (
                stamp(0.1),
                "stopped: see https://github.com/caneff/alpha/pull/9/files.md now",
            )
        ],
        exit_info={"rc": "1", "cause": "exit", "ended": stamp(0.1)},
    )
    failed = next(c for c in get()["needs_you"] if c["kind"] == "failed")
    assert failed["links"] == []


def test_a_drain_whose_repo_is_not_listed_gets_its_own_row(world, get, tmp_path):
    other = tmp_path / "src" / "gamma"
    other.mkdir()
    world.issues(str(other), [])
    world.drain(
        "drain-gamma",
        other,
        [(stamp(0.1), "ended: queue empty")],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(0.1)},
    )
    g = row(get(), "gamma")
    assert g["listed"] is False and g["drain"]["state"] == "finished"


def test_a_handed_bundle_and_a_failed_drain_each_make_a_needs_you_card(
    world, get, tmp_path
):
    log = tmp_path / "drainlogs" / "implement-5-seam-red-1.log"  # where drain keeps it
    log.parent.mkdir()
    log.write_text("red")
    reason = (
        f"seam failed: log kept at {log}. Nothing failed, the merge is yours: "
        "`! gh pr merge 9 --repo caneff/alpha --squash --match-head-commit abc` then "
        "`! cd /r && git pull --ff-only && python3 ~/.agents/skills/implement/selector_check.py "
        "deploy --root . --before abc` then "
        "`! cd /r && merge-cleanup --repo /r implement-5`"
    )
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [
            (stamp(0.2), f"bundle ended: #5  handed to Chris: {reason}"),
            (stamp(0.1), "stopped: 3 failures in a row"),
        ],
        exit_info={"rc": "1", "cause": "exit", "ended": stamp(0.1)},
    )
    cards = get()["needs_you"]
    handed = next(c for c in cards if c["kind"] == "handed")
    assert handed["tickets"] == [5] and handed["repo_name"] == "alpha"
    assert handed["merge"].startswith("! gh pr merge 9")
    assert "selector_check.py deploy" in handed["deploy"]
    assert "merge-cleanup" in handed["cleanup"]
    assert handed["links"] == [str(log)]
    assert get(f"/api/file?path={handed['links'][0]}") == b"red"
    failed = next(c for c in cards if c["kind"] == "failed")
    assert failed["reason"] == "stopped: 3 failures in a row"
    assert failed["merge"] == handed["merge"]


def test_an_old_drain_makes_no_needs_you_card(world, get):
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [(stamp(5), "bundle ended: #5  handed to Chris: x")],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(5)},
    )
    assert get()["needs_you"] == []


def test_a_job_whose_command_is_not_a_drain_is_ignored(world, get):
    folder = world.jobs / "drain-2381"
    folder.mkdir()
    (folder / "cmd").write_text("uv run pytest x\n")
    assert all(r["drain"] is None for r in get()["rows"])


def test_the_page_is_served(world, get):
    assert b"Drain board" in get("/")


def test_a_drain_whose_status_job_run_cannot_give_is_unknown_never_finished(world, get):
    world.issues(
        "alpha", [{"labels": label("ready-for-agent"), "blockedBy": blocked_by()}]
    )
    world.drain(  # no exit file, and the fake job-run has no answer for it
        "drain-alpha",
        world.repos["alpha"],
        [
            (stamp(0.001), "bundle started: #4 Fix it  pane a"),
            (stamp(0.001), "step: build implement-4"),
        ],
    )
    drain = row(get(), "alpha")["drain"]
    assert drain["state"] == "unknown"
    assert drain["bundle"]["tickets"] == [4]
    assert drain["wait"]["step"] == "build"
    assert board_server.board_state.drain_all_plan(get()["rows"]) == []


def test_a_file_under_agent_jobs_is_served(world, get):
    (world.jobs / "drain-alpha").mkdir()
    log = world.jobs / "drain-alpha" / "seam.log"
    log.write_text("hello")
    assert get(f"/api/file?path={log}") == b"hello"


def test_a_file_outside_agent_jobs_is_refused_by_path_dotdot_and_symlink(
    world, get, tmp_path
):
    secret = tmp_path / "ssh-key"
    secret.write_text("secret")
    (world.jobs / "link").symlink_to(secret)
    for path in (secret, world.jobs / ".." / "ssh-key", world.jobs / "link"):
        with pytest.raises(urllib.error.HTTPError) as err:
            get(f"/api/file?path={path}")
        assert err.value.code == 404


def test_a_request_with_a_foreign_host_is_refused(world, get):
    server_port = get.port
    for path in ("/", "/api/state"):
        request = urllib.request.Request(
            f"http://127.0.0.1:{server_port}{path}", headers={"Host": "evil.example"}
        )
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(request)
        assert err.value.code == 403


@pytest.fixture
def events(world):
    server = board_server.make_server(port=0, tick=0.05, counts_every=1000)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stream = EventStream(server.server_address[1])
    yield stream
    stream.close()
    server.shutdown()


def test_the_event_stream_sends_the_state_on_connect_then_one_event_per_progress_change(
    world, events
):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.1), "bundle started: #7 Fix  pane b")],
        alive="alive drain-beta pid=1",
    )
    first = events()
    assert row(first, "beta")["drain"]["bundle"]["tickets"] == [7]
    with pytest.raises(socket.timeout):  # unchanged files: nothing arrives
        events(timeout=0.5)
    with (world.jobs / "drain-beta" / "progress").open("a") as f:
        f.write(f"{stamp(0)} bundle ended: #7  merged  https://x/pull/9  abc\n")
    second = events()
    assert row(second, "beta")["drain"]["done"] == [7]
    with pytest.raises(socket.timeout):
        events(timeout=0.5)


def ahead(minutes):
    return (datetime.now(UTC) + timedelta(minutes=minutes)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def wait_of(world, get, lines):
    world.drain(
        "drain-beta", world.repos["beta"], lines, alive="alive drain-beta pid=1"
    )
    return row(get(), "beta")["drain"]["wait"]


@pytest.mark.parametrize(
    ("line", "step", "words"),
    [
        ("step: choose x", "choose", "chooser"),
        ("step: build implement-7", "build", "worker to build"),
        ("step: PR checks implement-7", "PR checks", "checks"),
        ("step: seam implement-7", "seam", "seam run"),
        ("step: live gate implement-7", "live gate", "live gate"),
        ("step: merge implement-7", "merge", "merge"),
        ("step: deploy implement-7", "deploy", "deploy"),
        ("step: cleanup implement-7", "cleanup", "cleanup"),
    ],
)
def test_each_step_line_yields_its_step_and_a_sentence_naming_its_deadline(
    world, get, line, step, words
):
    until = ahead(20)
    w = wait_of(world, get, [(stamp(0.001), f"{line}  until {until} (wall clock)")])
    local = time.strftime(
        "%H:%M", time.localtime(board_server.board_state.epoch(until))
    )
    assert w["step"] == step and words in w["sentence"]
    assert f"until {local} (wall clock)" in w["sentence"] and w["stalled"] is False


def test_a_worker_line_after_the_step_line_is_what_the_sentence_waits_on(world, get):
    w = wait_of(
        world,
        get,
        [
            (
                stamp(0.002),
                "step: build implement-7  until " + ahead(60) + " (wall clock)",
            ),
            (
                stamp(0.001),
                "worker: idle implement-7  until "
                + ahead(5)
                + " (idle grace, then nudge)",
            ),
        ],
    )
    assert (
        w["step"] == "build"
        and "idle" in w["sentence"]
        and "idle grace" in w["sentence"]
    )


def test_a_step_with_no_deadline_says_so_and_never_goes_overdue(world, get):
    w = wait_of(
        world,
        get,
        [
            (stamp(0.002), "step: build implement-7"),
            (stamp(0.001), "worker: PR up implement-7"),
        ],
    )
    assert "no deadline" in w["sentence"] and w["stalled"] is False


def test_a_passed_deadline_sets_stalled(world, get):
    old = "step: seam implement-7  until " + ahead(-5) + " (wall clock)"
    assert wait_of(world, get, [(stamp(0.001), old)])["stalled"] is True


def test_a_fresh_line_after_an_overdue_one_clears_stalled(world, get):
    w = wait_of(
        world,
        get,
        [
            (
                stamp(0.002),
                "step: seam implement-7  until " + ahead(-5) + " (wall clock)",
            ),
            (stamp(0.001), "step: merge implement-7"),
        ],
    )
    assert w["step"] == "merge" and w["stalled"] is False


def test_thirty_quiet_minutes_set_stalled_even_with_a_deadline_ahead(world, get):
    w = wait_of(
        world,
        get,
        [
            (
                stamp(31 / 1440),
                "step: build implement-7  until " + ahead(90) + " (wall clock)",
            )
        ],
    )
    assert w["stalled"] is True and "30 minutes" in w["sentence"]


def test_a_finished_drain_has_no_wait(world, get):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.1), "step: merge implement-7")],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(0.1)},
    )
    assert row(get(), "beta")["drain"]["wait"] is None


def test_ticket_returns_the_hovercard_fields_and_caches_the_lookup(
    world, get, tmp_path
):
    alpha = world.repos["alpha"]
    (alpha / "view-7.json").write_text(
        json.dumps(
            {
                "number": 7,
                "title": "Sortable",
                "state": "OPEN",
                "labels": label("ready-for-agent"),
                "blockedBy": blocked_by((3, "OPEN"), (4, "CLOSED")),
                "body": "word " * 200,
                "comments": [
                    {"author": {"login": "a"}, "body": "first"},
                    {"author": {"login": "chris"}, "body": "latest"},
                ],
            }
        )
    )
    query = f"/api/ticket?repo={alpha}&number=7"
    t = json.loads(get(query))
    assert (t["title"], t["state"], t["labels"], t["blocked_by"]) == (
        "Sortable",
        "OPEN",
        ["ready-for-agent"],
        [3],
    )
    assert t["last_comment"] == {"author": "chris", "excerpt": "latest"}
    assert len(t["excerpt"]) <= 400
    get(query)
    assert (tmp_path / "status" / "views").read_text().split() == ["7"]


def test_ticket_with_a_blockedby_gh_shape_we_cannot_read_is_a_502_not_a_crash(
    world, get
):
    alpha = world.repos["alpha"]
    (alpha / "view-8.json").write_text(
        json.dumps(
            {"number": 8, "title": "T", "state": "OPEN", "labels": [], "blockedBy": [1]}
        )
    )
    with pytest.raises(urllib.error.HTTPError) as err:
        get(f"/api/ticket?repo={alpha}&number=8")
    assert err.value.code == 502
    assert "error" in json.loads(err.value.read())


def test_ticket_for_a_failed_lookup_is_an_error_body_not_a_traceback(world, get):
    alpha = world.repos["alpha"]
    for query, code in (
        (f"/api/ticket?repo={alpha}&number=99", 502),
        (f"/api/ticket?repo={alpha}&number=x", 400),
        (f"/api/ticket?repo={alpha}&number=%C2%B2", 400),  # a digit, not an ASCII one
        ("/api/ticket?repo=/etc&number=1", 400),  # gh never runs in an unknown repo
    ):
        with pytest.raises(urllib.error.HTTPError) as err:
            get(query)
        assert err.value.code == code, query
        assert "error" in json.loads(err.value.read())


SLOW_JOB_RUN = """#!/usr/bin/env python3
import os, sys, time
with open(os.environ["FAKE_STATUS_DIR"] + "/job-run-calls", "a") as f:
    f.write(sys.argv[2] + "\\n")
time.sleep(0.3)
print("alive")
"""


@pytest.fixture
def slow_drains(world, tmp_path):
    (tmp_path / "bin" / "job-run").write_text(SLOW_JOB_RUN)
    for i in range(8):
        world.drain(f"drain-{i}", world.repos["alpha"], [(stamp(0.001), "go")])
    return tmp_path / "status" / "job-run-calls"


def test_a_warm_state_read_with_eight_live_drains_is_well_under_100ms(
    world, get, slow_drains
):
    get()  # cold: eight status calls, in parallel
    start = time.monotonic()
    state = get()
    assert time.monotonic() - start < 0.1
    assert {r["drain"]["state"] for r in state["rows"] if r["drain"]} == {"running"}
    assert len(slow_drains.read_text().split()) == 8  # the warm read asked no one


def test_a_cold_state_read_runs_the_eight_status_calls_in_parallel(
    world, get, slow_drains
):
    start = time.monotonic()
    get()
    assert time.monotonic() - start < 1.2  # eight in series would be 2.4 s


def test_a_hovercard_does_not_list_drain_jobs(world, get, slow_drains):
    alpha = world.repos["alpha"]
    (alpha / "view-7.json").write_text(
        json.dumps({"number": 7, "title": "T", "state": "OPEN", "blockedBy": blocked_by()})
    )
    start = time.monotonic()
    assert json.loads(get(f"/api/ticket?repo={alpha}&number=7"))["title"] == "T"
    assert time.monotonic() - start < 0.25
    assert not slow_drains.exists()


def test_the_served_page_carries_the_first_state(world, get):
    world.drain("drain-a", world.repos["alpha"], [(stamp(0.001), "go")], alive="alive")
    page = get("/").decode()
    match = re.search(
        r'<script id="first-state" type="application/json">(.*?)</script>', page, re.S
    )
    state = json.loads(match.group(1))
    assert {r["name"] for r in state["rows"]} >= {"alpha", "beta"}
    assert "__BOARD_STATE__" not in page


def test_a_job_folder_that_cannot_be_read_shows_as_unreadable_not_no_drain(
    world, get
):
    world.drain("drain-a", world.repos["alpha"], [(stamp(0.001), "go")], alive="alive")
    cmd = world.jobs / "drain-a" / "cmd"
    cmd.chmod(0)
    try:
        if os.access(cmd, os.R_OK):
            pytest.skip("running as a user who can read mode 000")
        with urllib.request.urlopen(f"http://127.0.0.1:{get.port}/api/state") as r:
            state = json.loads(r.read())
    finally:
        cmd.chmod(0o644)
    assert row(state, "drain-a")["drain"]["state"] == "unknown"
