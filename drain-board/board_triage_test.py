"""Triage all against the fixture world and the fake `herdr`: which repos queue and in what
order, one session open at a time, and the next opening on Next or when the session ends."""

import json
import threading
import time
import urllib.request

import board_server
import pytest
from board_actions_test import herdr, post, space  # noqa: F401


def unlabeled(n):
    return [{"labels": [], "blockedBy": []} for _ in range(n)]


def starts(herdr):
    return [c for c in herdr.calls() if c.startswith("agent start")]


def queue_of(get):
    return get()["triage_queue"]


def test_only_repos_with_a_triage_count_queue_largest_first_and_one_session_opens(
    world, get, herdr
):
    world.issues("alpha", unlabeled(1))
    world.issues("beta", unlabeled(3))
    get()
    code, text = post(get, "", path="/api/triage-all")
    assert code == 200 and "beta" in text
    assert starts(herdr) == ["agent start triage-beta --kind claude --pane wNEW:p1"]
    q = queue_of(get)
    assert q["current"]["name"] == "beta"
    assert [r["name"] for r in q["pending"]] == ["alpha"]


def test_a_repo_with_no_triage_count_is_not_queued(world, get, herdr):
    world.issues("beta", unlabeled(2))
    get()
    post(get, "", path="/api/triage-all")
    q = queue_of(get)
    assert q["current"]["name"] == "beta" and q["pending"] == []


def test_an_empty_queue_opens_nothing(world, get, herdr):
    get()
    code, _ = post(get, "", path="/api/triage-all")
    assert code == 200
    assert herdr.calls() == []
    assert queue_of(get)["current"] is None
    assert post(get, "", path="/api/triage-next")[0] == 409
    assert herdr.calls() == []


def test_next_opens_exactly_the_next_repo_then_nothing_more(world, get, herdr):
    world.issues("alpha", unlabeled(1))
    world.issues("beta", unlabeled(3))
    get()
    post(get, "", path="/api/triage-all")
    code, _ = post(get, "", path="/api/triage-next")
    assert code == 200
    assert [s.split()[2] for s in starts(herdr)] == ["triage-beta", "triage-alpha"]
    assert queue_of(get)["current"]["name"] == "alpha"
    code, text = post(get, "", path="/api/triage-next")
    assert code == 200 and "finished" in text
    assert len(starts(herdr)) == 2
    assert queue_of(get)["current"] is None


def test_triage_all_while_running_starts_no_second_session(world, get, herdr):
    world.issues("beta", unlabeled(2))
    get()
    post(get, "", path="/api/triage-all")
    code, _ = post(get, "", path="/api/triage-all")
    assert code == 409
    assert len(starts(herdr)) == 1


def test_a_session_that_fails_to_open_is_reported_and_leaves_no_queue(
    world, get, herdr
):
    world.issues("beta", unlabeled(2))
    herdr.state(start_refuses="no shell prompt")
    get()
    code, text = post(get, "", path="/api/triage-all")
    assert code == 502 and "no shell prompt" in text
    assert queue_of(get)["current"] is None


def test_triage_all_and_next_need_the_token(world, get, herdr):
    world.issues("beta", unlabeled(2))
    for path in ("/api/triage-all", "/api/triage-next"):
        assert post(get, "", path=path, token="wrong")[0] == 403
        assert post(get, "", path=path, origin="http://evil.example")[0] == 403
    assert herdr.calls() == []


@pytest.fixture
def fast(world):
    server = board_server.make_server(port=0, triage_poll=0.05)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Fast:
        port = server.server_address[1]

        def __call__(self):
            for _ in range(100):
                url = f"http://127.0.0.1:{self.port}/api/state"
                state = json.load(urllib.request.urlopen(url))
                if all(r["ready"] is not None for r in state["rows"]):
                    return state
                time.sleep(0.05)
            raise AssertionError("counts never arrived")

    yield Fast()
    server.shutdown()


def wait_for(check):
    for _ in range(100):
        if check():
            return True
        time.sleep(0.05)
    return False


def test_the_current_session_ending_opens_the_next_repo_and_not_before(
    world, fast, herdr
):
    world.issues("alpha", unlabeled(1))
    world.issues("beta", unlabeled(3))
    herdr.state(agents=[{"name": "triage-beta"}])
    fast()
    post(fast, "", path="/api/triage-all")
    time.sleep(0.4)  # many polls with the session still listed
    assert len(starts(herdr)) == 1
    herdr.state(agents=[])
    assert wait_for(lambda: len(starts(herdr)) == 2)
    assert starts(herdr)[1].split()[2] == "triage-alpha"
    herdr.state(agents=[])
    time.sleep(0.4)
    assert len(starts(herdr)) == 2  # the last session ending opens nothing
