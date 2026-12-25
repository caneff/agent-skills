"""The drain board's HTTP API against a fixture world: a temp job folder, a REPOS list,
and a fake `gh` and `job-run` on PATH that answer from files."""

import json
import socket
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import board_server
import board_sources
import pytest
from board_testlib import EventStream, blocked_by, label, row, stamp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drain"))
import drain_work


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
            (stamp(2.1), "bundle started: #5 Fix it  host session alpha-host"),
            (stamp(2.0), "bundle ended: #5  merged  https://x/pull/9  abc"),
            (stamp(2.0), "ended: queue empty"),
        ],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(2.0)},
    )
    v = row(get(), "alpha")["view"]
    assert (v["status"], [b["tickets"] for b in v["done"]]) == ("finished", [[5]])


def test_a_drain_finished_four_days_ago_is_idle_with_no_done_tickets(world, get):
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [
            (stamp(4.1), "bundle started: #5 Fix it  host session alpha-host"),
            (stamp(4.0), "bundle ended: #5  merged  https://x/pull/9  abc"),
        ],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(4.0)},
    )
    v = row(get(), "alpha")["view"]
    assert (v["status"], v["done"]) == ("idle", [])


def test_a_live_drain_shows_running_and_its_bundle_in_flight(world, get):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [
            (stamp(0.1), "bundle ended: #3  merged  https://x/pull/2  abc"),
            (
                stamp(0.05),
                "bundle started: #7 Two fixes; #8 More  host session beta-host",
            ),
        ],
        alive="alive drain-beta pid=1",
    )
    v = row(get(), "beta")["view"]
    assert v["status"] == "running"
    assert v["bundle"] == {"tickets": [7, 8], "title": "Two fixes; #8 More"}
    assert [b["tickets"] for b in v["done"]] == [[3]]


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
    assert row(get(), "beta")["view"]["bundle"] == {
        "tickets": [1],
        "title": "some title",
    }


def test_a_bundle_names_each_ticket_once(world, get):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.05), "bundle started: #7 A; #7 A again  host session beta-host")],
        alive="alive drain-beta pid=1",
    )
    assert row(get(), "beta")["view"]["bundle"]["tickets"] == [7]


def test_a_blocked_by_gh_did_not_shape_as_nodes_leaves_the_counts_unknown(world):
    world.issues("alpha", [{"labels": label("ready-for-agent"), "blockedBy": []}])
    assert board_sources.fetch_counts(world.repos["alpha"]) is None


def test_a_bundle_started_line_lists_its_own_tickets_not_title_mentions(world, get):
    # the line drain writes (drain_work.announce), shaped as a real progress file holds it
    line = (
        "bundle started: #1733 Tests: every top-level suite name says which script it tests (#1714); "
        "#1734 Header contract checks cover the Logic Masters scripts (#1714); "
        "#1736 Move redraw-probe to docs/research (#1714)  host session twitch-rules-scroller-host"
    )
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.05), line)],
        alive="alive drain-beta pid=1",
    )
    assert row(get(), "beta")["view"]["bundle"]["tickets"] == [1733, 1734, 1736]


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
            (stamp(0.001), "bundle started: #4 Fix it  host session a-host"),
            (stamp(0.001), "step: build implement-4"),
        ],
    )
    v = row(get(), "alpha")["view"]
    assert (v["status"], v["step"]) == ("unknown", "build")
    assert v["bundle"]["tickets"] == [4]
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
        [(stamp(0.1), "bundle started: #7 Fix  host session b-host")],
        alive="alive drain-beta pid=1",
    )
    first = events()
    assert row(first, "beta")["view"]["bundle"]["tickets"] == [7]
    with pytest.raises(socket.timeout):  # unchanged files: nothing arrives
        events(timeout=0.5)
    with (world.jobs / "drain-beta" / "progress").open("a") as f:
        f.write(f"{stamp(0)} bundle ended: #7  merged  https://x/pull/9  abc\n")
    second = events()
    assert row(second, "beta")["view"]["done"][0]["tickets"] == [7]
    with pytest.raises(socket.timeout):
        events(timeout=0.5)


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
