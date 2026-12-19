"""The drain board's instant state reads: parallel cached job status, hovercards off the
Active list, the first state in the served page, and an unreadable job folder."""

import json
import os
import re
import threading
import time
import urllib.request

import board_server
import pytest
from board_api_test import blocked_by, row, stamp
from board_testlib import EventStream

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
    world.drain("drain-a", world.repos["alpha"], [(stamp(0.001), "go")], alive="alive")
    page = get("/").decode()
    match = re.search(
        r'<script id="first-state" type="application/json">(.*?)</script>', page, re.S
    )
    state = json.loads(match.group(1))
    assert {r["name"] for r in state["rows"]} >= {"alpha", "beta"}
    assert "__BOARD_STATE__" not in page


def test_a_job_folder_that_cannot_be_read_shows_as_unreadable_not_no_drain(world, get):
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
            if 9 in (row(state, "alpha")["drain"]["bundle"] or {}).get("tickets", []):
                break
        assert time.monotonic() - start < 0.8
    finally:
        events.close()
        server.shutdown()
