"""Drain all against the fixture world and a fake `job-run` whose admission the test sets:
who starts, who queues in ready order, the queue surviving a restart, and a drain ending."""

import json
import socket
import threading
import time
import urllib.error
import urllib.request

import board_server
import pytest
from board_api_test import label

READY = {"labels": label("ready-for-agent"), "blockedBy": []}
BLOCKED = {"labels": label("ready-for-agent"), "blockedBy": [{"number": 1}]}

ADMITTING_JOB_RUN = """#!/usr/bin/env python3
import os, sys
d = os.environ["FAKE_STATUS_DIR"]
if sys.argv[1] == "--status":
    path = os.path.join(d, sys.argv[2])
    print(open(path).read().strip() if os.path.exists(path) else "unknown")
    sys.exit(0)
open(os.path.join(d, "calls"), "a").write(sys.argv[2] + "\\n")
slots = os.path.join(d, "slots")  # how many more starts job-run admits
left = int(open(slots).read()) if os.path.exists(slots) else 0
if left <= 0:
    print("not enough free memory: this job's cap 8192M exceeds 3000M free")
    sys.exit(1)
open(slots, "w").write(str(left - 1))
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
    status = tmp_path / "status"

    class Busy:
        def admit(self, n):
            (status / "slots").write_text(str(n))

        def tried(self):
            calls = status / "calls"
            return calls.read_text().split() if calls.exists() else []

    return Busy()


def state_of(port):
    for _ in range(100):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state") as r:
            state = json.loads(r.read())
        if all(x["ready"] is not None for x in state["rows"]):
            return state
        time.sleep(0.05)
    raise AssertionError("counts never arrived")


def queued_of(state):
    return {r["name"]: r["queued"] for r in state["rows"]}


def drain_all(port, token="from-page"):
    state_of(port)  # counts arrive
    if token == "from-page":
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        token = page.split('name="board-token" content="')[1].split('"')[0]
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
    busy.admit(1)
    drain_all(port)
    assert busy.tried() == ["drain-eps", "drain-delta"]
    busy.admit(1)  # a drain ended: job-run now has room for one more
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
    sock = socket.create_connection(("127.0.0.1", port))
    sock.settimeout(5)
    sock.sendall(f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
    buffer = b""

    def next_event():
        nonlocal buffer
        while b"\n\n" not in buffer.split(b"\r\n\r\n", 1)[-1]:
            buffer += sock.recv(65536)
        event, _, buffer = buffer.split(b"\r\n\r\n", 1)[-1].partition(b"\n\n")
        return json.loads(event.decode().removeprefix("data: "))

    try:
        assert queued_of(next_event())["delta"] is None
        busy.admit(1)
        drain_all(port)
        seen = next_event()
        while queued_of(seen)["delta"] is None:  # the drain's own events may come first
            seen = next_event()
        assert queued_of(seen)["delta"] == 1
    finally:
        sock.close()
        server.shutdown()
