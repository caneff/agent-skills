"""The drain board's prefetched hovercards and saved counts, over HTTP with a fake gh."""

import json
import socket
import threading
import time
import urllib.request

import board_server
import board_sources
import pytest
from board_api_test import blocked_by, row, stamp
from board_testlib import counted_state


def view_json(number):
    return json.dumps(
        {
            "number": number,
            "title": f"T{number}",
            "state": "OPEN",
            "labels": [],
            "blockedBy": blocked_by(),
            "body": "b",
            "comments": [],
        }
    )


def wait_for(check, what):
    for _ in range(200):
        if check():
            return
        time.sleep(0.05)
    raise AssertionError(what)


def label_rows(*names):
    return [
        {"labels": [{"name": n}], "blockedBy": blocked_by(), "assignees": []}
        for n in names
    ]


def test_a_shown_ticket_is_prefetched_and_its_hovercard_needs_no_gh_call(
    world, tmp_path
):
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def get(path):
        with urllib.request.urlopen(base + path) as r:
            return r.read()

    alpha = world.repos["alpha"]
    for n in (21, 22, 23):
        (alpha / f"view-{n}.json").write_text(view_json(n))
    world.drain(
        "drain-a",
        alpha,
        [
            (stamp(0.001), "bundle started: #21 In flight"),
            (stamp(0.001), "bundle ended: #22  merged PR 9"),
            (stamp(0.001), "bundle started: #21 In flight"),
        ],
        alive="alive",
    )
    views = tmp_path / "status" / "views"
    get("/api/state")
    kept = {(str(alpha), 21), (str(alpha), 22)}  # stored, not only asked of gh
    wait_for(lambda: kept <= server.tickets.data.keys(), "no prefetch")
    for n in (21, 22):
        (alpha / f"view-{n}.json").unlink()  # gh can no longer answer for them
    for n in (21, 22):
        start = time.monotonic()
        t = json.loads(get(f"/api/ticket?repo={alpha}&number={n}"))
        assert t["title"] == f"T{n}"  # so the hovercard came from the cache
        assert time.monotonic() - start < 0.1
    # a ticket nothing shows still answers through the gh path
    assert json.loads(get(f"/api/ticket?repo={alpha}&number=23"))["title"] == "T23"
    assert "23" in views.read_text().split()
    server.shutdown()


GOOD_COUNTS = {
    "ready": 5,
    "human": 0,
    "triage": {"unlabeled": 0, "needs-triage": 0, "needs-info": 0, "total": 0},
}


def test_fresh_counts_replace_a_saved_one_and_clear_its_age(world, tmp_path):
    alpha = world.repos["alpha"]
    world.issues("alpha", label_rows("ready-for-agent"))
    (tmp_path / "cache").mkdir()
    saved = {str(alpha): {"at": time.time() - 600, "counts": GOOD_COUNTS}}
    (tmp_path / "cache" / "counts.json").write_text(json.dumps(saved))
    cache = board_sources.CountsCache()
    assert cache.get(str(alpha))["ready"] == 5
    wait_for(lambda: cache.get(str(alpha))["ready"] == 1, "no fresh counts")
    assert cache.saved_at(str(alpha)) is None
    cache.close()


def test_after_a_restart_the_saved_counts_and_their_age_are_served_before_gh_answers(
    world, tmp_path
):
    alpha = world.repos["alpha"]
    world.issues("alpha", label_rows("ready-for-agent", "ready-for-agent"))
    first = board_server.make_server(port=0)
    threading.Thread(target=first.serve_forever, daemon=True).start()
    state = counted_state(first.server_address[1])
    assert row(state, "alpha")["ready"] == 2
    assert row(state, "alpha")["counts_saved_at"] is None
    wait_for(lambda: (tmp_path / "cache" / "counts.json").exists(), "counts not saved")
    first.shutdown()
    (alpha / "issues.json").unlink()  # gh now fails: only the saved file can answer
    second = board_server.make_server(port=0)
    threading.Thread(target=second.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{second.server_address[1]}/api/state"
        with urllib.request.urlopen(url) as r:
            state = json.loads(r.read())
        assert row(state, "alpha")["ready"] == 2
        assert 0 <= time.time() - row(state, "alpha")["counts_saved_at"] < 60
    finally:
        second.shutdown()


def test_an_unreadable_saved_counts_file_gives_no_counts_not_stale_ones(
    world, tmp_path
):
    alpha = world.repos["alpha"]
    (alpha / "issues.json").unlink()
    cache = tmp_path / "cache"
    cache.mkdir()
    for junk in (
        "{not json",
        "[]",
        f'{{"{alpha}": {{"counts": {{"ready": 5}}}}}}',
        json.dumps({str(alpha): {"counts": GOOD_COUNTS}}),  # good counts, no age
        f'{{"{alpha}": {{"at": 5, "counts": "x"}}}}',
    ):
        (cache / "counts.json").write_text(junk)
        server = board_server.make_server(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/api/state"
            with urllib.request.urlopen(url) as r:
                state = json.loads(r.read())
            assert row(state, "alpha")["ready"] is None, junk
            assert row(state, "alpha")["counts_saved_at"] is None, junk
        finally:
            server.shutdown()


def test_a_repo_gh_cannot_read_is_the_only_row_on_saved_counts(world, tmp_path):
    beta = world.repos["beta"]
    world.issues("alpha", label_rows("ready-for-agent"))
    (beta / "issues.json").unlink()  # gh keeps failing for beta
    saved = {
        "ready": 4,
        "human": 0,
        "triage": {"unlabeled": 0, "needs-triage": 0, "needs-info": 0, "total": 0},
    }
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "counts.json").write_text(
        json.dumps({str(beta): {"at": time.time() - 600, "counts": saved}})
    )
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/api/state"

        def state():
            with urllib.request.urlopen(url) as r:
                return json.loads(r.read())

        wait_for(lambda: row(state(), "alpha")["ready"] == 1, "alpha counts")
        s = state()
        assert row(s, "alpha")["counts_saved_at"] is None
        assert row(s, "beta")["ready"] == 4
        assert 590 < time.time() - row(s, "beta")["counts_saved_at"] < 700
    finally:
        server.shutdown()


VIEW = {"number": 1, "title": "t", "state": "OPEN", "labels": [], "blocked_by": []}


def test_a_stale_cached_ticket_is_served_at_once_even_when_gh_is_slow(monkeypatch):
    def slow(path, number):
        time.sleep(2)
        return None, "gh could not read"

    monkeypatch.setattr(board_sources, "fetch_ticket", slow)
    cache = board_sources.TicketCache()
    cache.data[("/r", 1)] = (time.time() - 10 * board_sources.TICKET_TTL_SECONDS, VIEW)
    start = time.monotonic()
    assert cache.get("/r", 1) == (VIEW, None)
    assert time.monotonic() - start < 0.1
    cache.close()


def test_a_closed_ticket_is_read_again_hourly_and_an_open_one_every_ninety_seconds(
    monkeypatch,
):
    calls = []

    def fetch(path, number):
        calls.append(number)
        return {
            **VIEW,
            "number": number,
            "state": "CLOSED" if number == 1 else "OPEN",
        }, None

    monkeypatch.setattr(board_sources, "fetch_ticket", fetch)
    cache = board_sources.TicketCache()
    keys = [("/r", 1), ("/r", 2)]
    cache.prefetch(keys)
    wait_for(lambda: sorted(calls) == [1, 2], "first read")
    wait_for(lambda: not cache.pending, "settled")
    for key in keys:  # both last tried ten minutes ago
        cache.tried[key] = time.time() - 600
    cache.prefetch(keys)
    wait_for(lambda: calls.count(2) == 2 and not cache.pending, "open re-read")
    assert calls.count(1) == 1  # the closed one waits an hour
    cache.tried[keys[0]] = time.time() - 2 * board_sources.CLOSED_REREAD_SECONDS
    cache.prefetch(keys)
    wait_for(lambda: calls.count(1) == 2, "closed re-read after an hour")
    cache.close()


def test_a_server_shutdown_ends_its_event_streams(world):
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    sock = socket.create_connection(("127.0.0.1", port))
    sock.sendall(f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
    sock.settimeout(5)
    assert b"data:" in sock.recv(65536) or b"data:" in sock.recv(65536)
    server.shutdown()
    for pool in (server.tickets.pool, server.counts.pool):  # no read starts after it
        with pytest.raises(RuntimeError):
            pool.submit(print)
    while True:  # the stream closes: no more events, then end of file
        if sock.recv(65536) == b"":
            break
