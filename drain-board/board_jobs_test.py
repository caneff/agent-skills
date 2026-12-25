"""The drain board's instant state reads: parallel cached job status, hovercards off the
Active list, the first state in the served page, and an unreadable job folder."""

import json
import os
import re
import subprocess
import threading
import time
import urllib.request

import board_memory
import board_server
import board_sources
import pytest
from board_testlib import EventStream, blocked_by, row, stamp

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


def test_a_warm_state_read_with_eight_live_drains_does_not_wait_on_job_run(
    world, get, slow_drains
):
    get()  # cold: eight status calls, in parallel
    start = time.monotonic()
    state = get()
    assert time.monotonic() - start < 0.25  # one status call alone sleeps 0.3 s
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
        json.dumps(
            {"number": 7, "title": "T", "state": "OPEN", "blockedBy": blocked_by()}
        )
    )
    start = time.monotonic()
    assert json.loads(get(f"/api/ticket?repo={alpha}&number=7"))["title"] == "T"
    assert time.monotonic() - start < 0.25
    assert not slow_drains.exists()


def test_the_served_page_carries_the_first_state(world, get):
    title = "Close </script><b>bold"  # it must not end the page's data block
    lines = [(stamp(0.001), f"bundle started: #7 {title}  host session a-host")]
    world.drain("drain-a", world.repos["alpha"], lines, alive="alive")
    page = get("/").decode()
    match = re.search(
        r'<script id="first-state" type="application/json">(.*?)</script>', page, re.S
    )
    state = json.loads(match.group(1))
    assert {r["name"] for r in state["rows"]} >= {"alpha", "beta"}
    assert row(state, "alpha")["view"]["bundle"]["title"] == title
    assert "__BOARD_STATE__" not in page


@pytest.mark.parametrize(("name", "shown"), [("cmd", "drain-a"), ("progress", "alpha")])
def test_a_job_folder_that_cannot_be_read_shows_as_unreadable_not_no_drain(
    world, get, name, shown
):
    world.drain("drain-a", world.repos["alpha"], [(stamp(0.001), "go")], alive="alive")
    cmd = world.jobs / "drain-a" / name
    cmd.chmod(0)
    try:
        if os.access(cmd, os.R_OK):
            pytest.skip("running as a user who can read mode 000")
        with urllib.request.urlopen(f"http://127.0.0.1:{get.port}/api/state") as r:
            state = json.loads(r.read())
    finally:
        cmd.chmod(0o644)
    assert row(state, shown)["drain"]["state"] == "unknown"


def test_a_job_status_is_asked_once_until_its_files_or_its_process_change(
    world, get, slow_drains
):
    folder = world.jobs / "drain-0"
    child = subprocess.Popen(["sleep", "60"])
    (folder / "pid").write_text(str(child.pid))
    asked = lambda: slow_drains.read_text().split().count("drain-0")
    try:
        get()
        for key, (_, sig, status) in list(board_sources.STATUS_CACHE.items()):
            board_sources.STATUS_CACHE[key] = (0, sig, status)  # asked long ago
        get()
        assert asked() == 1
        with (folder / "progress").open("a") as f:
            f.write(f"{stamp(0)} more\n")
        get()
        assert asked() == 2
    finally:
        child.kill()
        child.wait()
    get()  # the process went without writing a file
    assert asked() == 3


def test_an_unanswered_job_status_is_asked_again(world, monkeypatch):
    world.drain("drain-a", world.repos["alpha"], [(stamp(0.001), "go")])
    folder = world.jobs / "drain-a"
    answers = ["unknown", "alive"]
    monkeypatch.setattr(board_sources, "job_status", lambda _name: answers.pop(0))
    assert board_sources.cached_job_status(folder) == "unknown"
    assert board_sources.cached_job_status(folder) == "unknown"  # not at once
    at, sig, status = board_sources.STATUS_CACHE[str(folder)]
    board_sources.STATUS_CACHE[str(folder)] = (at - 10, sig, status)
    assert board_sources.cached_job_status(folder) == "alive"


def test_the_first_page_after_a_start_asks_job_run_nothing(world, slow_drains):
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        board_server.warm(server).join(10)
        asked = slow_drains.read_text()
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        with urllib.request.urlopen(url) as r:
            assert b"drain-board" not in r.read() and len(asked.split()) == 8
        assert slow_drains.read_text() == asked
    finally:
        server.shutdown()


def test_the_memory_figure_reaches_an_open_page_as_soon_as_it_is_read(
    world, monkeypatch
):
    gate = threading.Event()
    figure = {"used": 1, "total": 2}
    monkeypatch.setattr(board_memory, "read_memory", lambda: gate.wait(9) and figure)
    empty = {"at": 0.0, "value": None, "inflight": False}
    monkeypatch.setattr(board_memory, "MEMORY", empty)
    server = board_server.make_server(port=0, counts_every=1000)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    events = EventStream(server.server_address[1])
    try:
        assert events()["summary"]["memory"] is None
        gate.set()
        assert events(timeout=3)["summary"]["memory"] == figure
    finally:
        gate.set()
        events.close()
        server.shutdown()


def test_the_first_event_carries_the_cores_figure(world, monkeypatch):
    monkeypatch.setattr(board_memory.os, "getloadavg", lambda: (1.04, 0, 0))
    monkeypatch.setattr(board_memory.os, "cpu_count", lambda: 8)
    server = board_server.make_server(port=0, counts_every=1000)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    events = EventStream(server.server_address[1])
    try:
        assert events()["summary"]["cores"] == {"used": 1.0, "total": 8}
    finally:
        events.close()
        server.shutdown()


def test_a_new_progress_line_reaches_an_open_page_inside_a_second_at_the_default_tick(
    world,
):
    world.drain("drain-a", world.repos["alpha"], [(stamp(0.001), "go")], alive="alive")
    server = board_server.make_server(port=0, counts_every=1000)  # the default tick
    threading.Thread(target=server.serve_forever, daemon=True).start()
    events = EventStream(server.server_address[1])
    try:
        events()  # the first event; the stream's wait starts now
        with (world.jobs / "drain-a" / "progress").open("a") as f:
            f.write(f"{stamp(0)} bundle started: #9 Late line\n")
        start = time.monotonic()
        while True:
            state = events(timeout=3)
            if 9 in (row(state, "alpha")["view"]["bundle"] or {}).get("tickets", []):
                break
        assert time.monotonic() - start < 0.8
    finally:
        events.close()
        server.shutdown()
