"""Dismissing Needs-you cards, and the cards that hide themselves once their tickets close."""

import json

import board_server
import board_sources
import board_state
import pytest
from board_actions_test import post
from board_api_test import stamp
from board_testlib import EventStream

NOW = 1_800_000_000
HANDED = "2026-12-19T10:00:00Z"


def job(name, repo, lines, **extra):
    return {
        "name": name,
        "repo": repo,
        "progress": lines,
        "exit": {"rc": "0", "ended": HANDED},
        "status": "finished",
        **extra,
    }


def handed(tickets="#5"):
    return job(
        "drain-a",
        "/r/a",
        [(HANDED, f"bundle ended: {tickets}  handed to Chris: done with no PR")],
    )


def cards(counts, dismissed=frozenset(), jobs=None):
    now = board_state.epoch(HANDED) + 60
    state = board_state.build(
        [("a", "/r/a")], jobs or [handed()], {"/r/a": counts}, now, dismissed=dismissed
    )
    return state["needs_you"]


def counts(opened):
    triage = {"unlabeled": 0, "needs-triage": 0, "needs-info": 0, "total": 0}
    return {"ready": 0, "human": 0, "triage": triage, "open": opened}


def test_a_card_whose_tickets_are_all_closed_hides_itself():
    assert cards(counts([7, 9])) == []


def test_a_card_with_one_open_ticket_stays():
    both = [handed("#5; #6")]
    assert len(cards(counts([6]), jobs=both)) == 1
    assert cards(counts([8]), jobs=both) == []


@pytest.mark.parametrize("answer", [None, counts(None)], ids=["no counts", "cut list"])
def test_a_missing_or_cut_open_list_keeps_the_card(answer):
    assert len(cards(answer)) == 1


def test_a_card_naming_no_tickets_is_never_auto_hidden():
    stopped = job("drain-a", "/r/a", [(HANDED, "stopped: 3 failures")])
    stopped["exit"] = {"rc": "1", "ended": HANDED}
    assert [c["kind"] for c in cards(counts([]), jobs=[stopped])] == ["failed"]


def test_a_dismissed_key_hides_only_that_card():
    (shown,) = cards(counts([5]))
    assert cards(counts([5]), dismissed={shown["key"]}) == []
    assert cards(counts([5]), dismissed={"other"}) == [shown]


def test_a_newer_run_has_a_new_key():
    (old,) = cards(counts([5]))
    newer = job(
        "drain-a",
        "/r/a",
        [
            (
                "2026-12-19T11:00:00Z",
                "bundle ended: #5  handed to Chris: done with no PR",
            )
        ],
        exit={"rc": "0", "ended": "2026-12-19T11:00:00Z"},
    )
    (fresh,) = cards(counts([5]), dismissed={old["key"]}, jobs=[newer])
    assert fresh["key"] != old["key"]


def test_fetch_counts_keeps_the_open_numbers_beside_the_counts(world):
    world.issues("alpha", [{"number": 9, "labels": []}, {"number": 4, "labels": []}])
    assert board_sources.fetch_counts(world.repos["alpha"])["open"] == [4, 9]


def test_fetch_counts_gives_no_open_list_when_it_may_be_cut_or_lacks_a_number(
    world, monkeypatch
):
    world.issues("alpha", [{"labels": []}])
    assert board_sources.fetch_counts(world.repos["alpha"])["open"] is None
    monkeypatch.setattr(board_sources, "ISSUE_LIMIT", 2)
    world.issues("alpha", [{"number": 1, "labels": []}, {"number": 2, "labels": []}])
    assert board_sources.fetch_counts(world.repos["alpha"])["open"] is None


def test_a_saved_counts_file_without_open_still_loads(tmp_path):
    saved = counts(None)
    del saved["open"]
    path = tmp_path / "counts.json"
    path.write_text(json.dumps({"/r/a": {"at": 1_700_000_000, "counts": saved}}))
    assert "/r/a" in board_sources.load_counts(path)


def handed_world(world):
    world.issues("alpha", [{"number": 5, "labels": []}])
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [(stamp(0.2), "bundle ended: #5  handed to Chris: done with no PR")],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(0.2)},
    )


def test_dismiss_hides_one_card_and_survives_a_board_restart(world, get):
    handed_world(world)
    (card,) = get()["needs_you"]
    code, _ = post(get, "x", path="/api/dismiss", body={"key": card["key"]})
    assert code == 200
    assert get()["needs_you"] == []
    assert get()["rows"][0]["view"]["needs_you"] is False
    restarted = board_server.make_server(port=0)
    try:
        assert (
            board_server.snapshot_state(
                restarted.counts, restarted.triage, restarted.tickets
            )["needs_you"]
            == []
        )
    finally:
        restarted.counts.close()


def test_clear_all_dismisses_every_card_shown_now(world, get):
    handed_world(world)
    assert len(get()["needs_you"]) == 1
    code, text = post(get, "x", path="/api/dismiss-all")
    assert (code, text) == (200, "dismissed 1")
    assert get()["needs_you"] == []


def test_dismiss_refuses_an_unknown_key_and_a_missing_one(world, get):
    handed_world(world)
    assert post(get, "x", path="/api/dismiss", body={"key": "nope"})[0] == 404
    assert post(get, "x", path="/api/dismiss", body={})[0] == 400
    assert len(get()["needs_you"]) == 1


@pytest.mark.parametrize("path", ["/api/dismiss", "/api/dismiss-all"])
def test_dismiss_needs_the_token(world, get, path):
    handed_world(world)
    assert post(get, "x", token=None, path=path)[0] == 403
    assert len(get()["needs_you"]) == 1


def test_an_unreadable_dismissed_file_is_not_overwritten(world, get, tmp_path):
    handed_world(world)
    bad = tmp_path / "dismissed.json"
    bad.write_text("{not json")
    assert post(get, "x", path="/api/dismiss-all")[0] == 500
    assert bad.read_text() == "{not json"
    assert len(get()["needs_you"]) == 1


def test_the_events_stream_updates_when_a_card_is_dismissed(world, get):
    handed_world(world)
    assert len(get()["needs_you"]) == 1
    events = EventStream(get.port)
    assert len(events()["needs_you"]) == 1
    post(get, "x", path="/api/dismiss-all")
    assert events()["needs_you"] == []
    events.close()


def test_a_kept_answer_after_a_failed_read_no_longer_lists_open_tickets(
    world, monkeypatch
):
    answers = iter([counts([5]), None])
    monkeypatch.setattr(board_sources, "fetch_counts", lambda path: next(answers))
    cache = board_sources.CountsCache()
    try:
        cache._refresh("/r/a")
        assert cache.data["/r/a"][1]["open"] == [5]
        cache._refresh(
            "/r/a"
        )  # gh failed: the last answer stays, its open list does not
        kept = cache.data["/r/a"][1]
        assert kept["open"] is None and kept["ready"] == 0
        assert len(cards(kept)) == 1
    finally:
        cache.close()


def test_a_saved_counts_file_never_serves_its_open_list(tmp_path):
    path = tmp_path / "counts.json"
    path.write_text(json.dumps({"/r/a": {"at": 1_700_000_000, "counts": counts([5])}}))
    assert board_sources.load_counts(path)["/r/a"][1]["open"] is None


@pytest.mark.parametrize("content", ["{}", '"x"', '["a", 1]'])
def test_a_dismissed_file_of_the_wrong_shape_is_not_overwritten(
    world, get, tmp_path, content
):
    handed_world(world)
    bad = tmp_path / "dismissed.json"
    bad.write_text(content)
    assert post(get, "x", path="/api/dismiss-all")[0] == 500
    assert bad.read_text() == content


@pytest.mark.parametrize("path", ["/api/dismiss", "/api/dismiss-all"])
@pytest.mark.parametrize("body", [[], None, 5, "x"])
def test_a_body_that_is_not_an_object_is_a_400(world, get, path, body):
    handed_world(world)
    assert post(get, "x", path=path, body=body)[0] == 400


def test_clear_all_dismisses_only_the_keys_the_page_drew(world, get):
    handed_world(world)
    (card,) = get()["needs_you"]
    assert post(get, "x", path="/api/dismiss-all", body={"keys": ["other"]}) == (
        200,
        "dismissed 0",
    )
    assert len(get()["needs_you"]) == 1
    post(get, "x", path="/api/dismiss-all", body={"keys": [card["key"]]})
    assert get()["needs_you"] == []


def test_a_handed_bundle_and_a_failed_drain_each_make_a_needs_you_card(
    world, get, tmp_path
):
    log = tmp_path / "drainlogs" / "implement-5-seam-red-1.log"  # where drain keeps it
    log.parent.mkdir()
    log.write_text("red")
    world.issues("alpha", [{"number": 5, "labels": []}])  # #5 is still open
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
