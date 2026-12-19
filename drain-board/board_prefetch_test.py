"""The drain board's prefetched hovercards and saved counts, over HTTP with a fake gh."""

import json
import threading
import time
import urllib.request

import board_server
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
    world, get, tmp_path
):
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
    get()
    wait_for(
        lambda: views.exists() and {"21", "22"} <= set(views.read_text().split()),
        "no prefetch",
    )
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


def test_after_a_restart_the_saved_counts_and_their_age_are_served_before_gh_answers(
    world, tmp_path
):
    alpha = world.repos["alpha"]
    world.issues("alpha", label_rows("ready-for-agent", "ready-for-agent"))
    first = board_server.make_server(port=0)
    threading.Thread(target=first.serve_forever, daemon=True).start()
    state = counted_state(first.server_address[1])
    assert row(state, "alpha")["ready"] == 2
    assert state["counts_saved_at"] is None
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
        assert 0 <= time.time() - state["counts_saved_at"] < 60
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
            assert state["counts_saved_at"] is None, junk
        finally:
            server.shutdown()
