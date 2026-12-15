"""Tests for the box's caps and the arithmetic over them. The counts they
are checked against are tested in `agents_test.py`, the `loop.py box` CLI in
`loop_test.py`.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import box_caps


def test_box_check_allows_a_dispatch_with_room_on_the_box():
    assert box_caps.box_check(processes=12, committed_gb=6) == {
        "ok": True,
        "refusals": [],
    }


def test_box_check_refuses_when_one_more_process_breaks_the_cap():
    got = box_caps.box_check(processes=28, committed_gb=0)
    assert got["ok"] is False
    assert any("28" in r for r in got["refusals"]), got


def test_box_check_refuses_when_the_committed_caps_break_the_budget():
    got = box_caps.box_check(processes=2, committed_gb=25)
    assert got["ok"] is False
    assert any("24" in r for r in got["refusals"]), got


def test_box_check_refuses_at_the_process_cap_boundary():
    # The cap is the box's, so the reading it is checked against counts
    # agent processes on the box — a new worker is charged at its peak of 4,
    # so 24 leaves room for one more and 25 does not.
    assert box_caps.box_check(processes=24, committed_gb=0)["ok"] is True
    assert box_caps.box_check(processes=25, committed_gb=0)["ok"] is False


def test_a_live_worker_keeps_its_fan_out_headroom_against_the_cap():
    # A live worker is one process now and four at its review peak (itself
    # and three axes), so 2 live workers on a box measured at 18 project
    # 18+6+4=28 and fit; a 3rd live worker projects 31 against the cap of 28
    # and is refused.
    assert box_caps.box_check(18, 0, live=2)["ok"] is True
    got = box_caps.box_check(18, 0, live=3)
    assert got["ok"] is False
    assert any(
        "9 of review fan-out headroom for 3 live" in r for r in got["refusals"]
    ), got


def test_render_peak_names_the_working_and_unlisted_split():
    line = box_caps.render_peak(6, 1, 2, working=4, unlisted=2)
    assert "6 agent processes measured" in line
    assert "4 working, 2 unlisted" in line, line


def test_render_peak_omits_the_split_when_not_given():
    line = box_caps.render_peak(6, 1, 2, working=None, unlisted=None)
    assert "working" not in line and "unlisted" not in line, line
    line = box_caps.render_peak(6, 1, 2)
    assert "working" not in line and "unlisted" not in line, line


def test_box_check_weighs_every_worker_a_dispatch_would_start():
    # Three workers at once is three processes and three ulimit caps, not
    # one: a gate that asks about one more worker passes a tick that starts
    # three.
    assert box_caps.box_check(processes=16, committed_gb=0, workers=3)["ok"] is True
    assert box_caps.box_check(processes=17, committed_gb=0, workers=3)["ok"] is False
