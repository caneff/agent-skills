import time
from datetime import UTC, datetime, timedelta

import board_server
import pytest
from board_testlib import row, stamp


def ahead(minutes):
    return (datetime.now(UTC) + timedelta(minutes=minutes)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def wait_of(world, get, lines):
    world.drain(
        "drain-beta", world.repos["beta"], lines, alive="alive drain-beta pid=1"
    )
    v = row(get(), "beta")["view"]
    return {**v, "stalled": v["status"] == "stalled"}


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
    assert w["step"] == step and words in w["why"]
    assert f"until {local} (wall clock)" in w["why"] and w["stalled"] is False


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
    assert w["step"] == "build" and "idle" in w["why"] and "idle grace" in w["why"]


def test_a_step_with_no_deadline_says_so_and_never_goes_overdue(world, get):
    w = wait_of(
        world,
        get,
        [
            (stamp(0.002), "step: build implement-7"),
            (stamp(0.001), "worker: PR up implement-7"),
        ],
    )
    assert "no deadline" in w["why"] and w["stalled"] is False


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


def test_a_build_within_its_deadline_is_not_stalled_however_long_it_is_quiet(
    world, get
):
    w = wait_of(
        world,
        get,
        [
            (stamp(2.5 / 24), "step: build implement-7"),
            (
                stamp(2 / 24),
                "worker: working implement-7  until " + ahead(60) + " (wall clock)",
            ),
        ],
    )
    assert w["stalled"] is False and "Overdue" not in w["why"]


def test_the_same_quiet_worker_past_its_deadline_is_stalled_and_overdue(world, get):
    w = wait_of(
        world,
        get,
        [
            (stamp(2.5 / 24), "step: build implement-7"),
            (
                stamp(2 / 24),
                "worker: working implement-7  until " + ahead(-5) + " (wall clock)",
            ),
        ],
    )
    assert w["stalled"] is True and w["why"].endswith("Overdue.")


def test_thirty_quiet_minutes_with_no_deadline_set_stalled(world, get):
    w = wait_of(world, get, [(stamp(31 / 1440), "step: build implement-7")])
    assert w["stalled"] is True and "30 minutes" in w["why"]


def test_a_running_drain_with_no_step_line_says_why_it_has_no_strip(world, get):
    began = stamp(100 / 1440)  # one reading, used in the line and the expected text
    w = wait_of(
        world,
        get,
        [
            (
                stamp(300 / 1440),
                "bundle started: #6 Old bundle  host session beta-host",
            ),
            (stamp(300 / 1440), "bundle ended: #6  merged"),
            (
                began,
                "bundle started: #7 Fix the thing  host session beta-host",
            ),
            (stamp(90 / 1440), "waiting: #7 no spec-run slot yet"),
        ],
    )
    started = time.strftime(
        "%H:%M", time.localtime(board_server.board_state.epoch(began))
    )
    assert w["step"] is None and w["stalled"] is False
    assert w["why"] == (
        "No step lines: this drain started before the board could follow it; "
        f"its bundle is Fix the thing, started {started}. "
        "Latest line: waiting: #7 no spec-run slot yet"
    )


def test_a_just_started_drain_with_no_step_line_says_it_is_starting(world, get):
    w = wait_of(
        world,
        get,
        [(stamp(1 / 1440), "bundle started: #7 Fix the thing  host session beta-host")],
    )
    assert w["step"] is None and w["why"] == "Starting: no step line yet."


def test_a_finished_drain_has_no_wait(world, get):
    world.drain(
        "drain-beta",
        world.repos["beta"],
        [(stamp(0.1), "step: merge implement-7")],
        exit_info={"rc": "0", "cause": "exit", "ended": stamp(0.1)},
    )
    assert row(get(), "beta")["view"]["why"] is None
