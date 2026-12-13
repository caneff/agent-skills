"""`loop.py dispatch` over hold requests (#2357)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from loop_testlib import REPO, in_flight_clumps, loop_py


def ruled_dispatch(tmp, candidates, live_closure, holds, free="4", setup=None):
    """`loop.py dispatch` over a run file holding a hold request per ticket in
    `holds`, with one live clump #351 over `live_closure`."""
    cache = str(Path(tmp, "cache"))
    Path(cache).mkdir(parents=True)
    runfile.start("run-t", 5, None, root=cache, repo=REPO)
    runfile.clump("run-t", [351], "/w/351", "sm-351", root=cache)
    for ticket in holds:
        runfile.hold("run-t", ticket, "ruled: wait for #351", root=cache)
    if setup:
        setup(cache)
    cand, live = Path(tmp, "candidates.json"), Path(tmp, "live.json")
    cand.write_text(json.dumps(candidates))
    clump = in_flight_clumps()[0]
    clump["closure"] = live_closure
    del clump["job"]
    live.write_text(json.dumps([clump]))
    return dispatch_ruled_run(tmp, free)


def dispatch_ruled_run(tmp, free="4"):
    """The same tick again over the files `ruled_dispatch` wrote."""
    return loop_py(
        "dispatch",
        "--candidates",
        str(Path(tmp, "candidates.json")),
        "--in-flight",
        str(Path(tmp, "live.json")),
        "--run",
        "run-t",
        "--free",
        free,
        "--processes",
        "4",
        "--committed-gb",
        "4",
        "--no-workspace-diff",
        env={"SPEC_RUN_CACHE_DIR": str(Path(tmp, "cache"))},
    )


def test_a_shared_file_dispatches_past_a_live_workspace_by_default_2357(tmp):
    got = ruled_dispatch(
        tmp, [{"tickets": [500], "closure": ["desk.js"]}], ["desk.js"], []
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout, got.stdout
    assert (
        "overlap   #500  dispatched past #351 in /w/351  over desk.js: "
        "the later lander merges the integration branch"
    ) in got.stdout, got.stdout
    assert "held" not in got.stdout, got.stdout


def test_two_overlapping_candidates_both_go_out_in_one_tick_2357(tmp):
    got = ruled_dispatch(
        tmp,
        [
            {"tickets": [500], "closure": ["desk.js", "a.js"]},
            {"tickets": [501], "closure": ["desk.js"]},
        ],
        ["other.js"],
        [],
        free="2",
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout and "dispatch  #501" in got.stdout
    assert "overlap   #501  dispatched past #500 this tick  over desk.js" in got.stdout
    assert "held" not in got.stdout, got.stdout


def test_a_hold_request_holds_a_live_overlap_and_names_the_reason_2357(tmp):
    got = ruled_dispatch(
        tmp,
        [
            {"tickets": [500], "closure": ["desk.js"]},
            {"tickets": [501], "closure": ["desk.js"]},
        ],
        ["desk.js"],
        [500],
    )
    assert got.returncode == 0, got
    assert (
        "held      #500  by #351 in /w/351  over desk.js: ruled: wait for #351"
    ) in got.stdout, got.stdout
    # The request is per ticket: the neighbour dispatches past the same overlap.
    assert "dispatch  #501" in got.stdout, got.stdout
    assert "dispatch  #500" not in got.stdout, got.stdout


def test_a_hold_request_without_an_overlap_dispatches_2357(tmp):
    got = ruled_dispatch(
        tmp, [{"tickets": [500], "closure": ["desk.js"]}], ["other.js"], [500]
    )
    assert "dispatch  #500" in got.stdout, got.stdout
    assert "held" not in got.stdout and "overlap" not in got.stdout, got.stdout


def test_a_hold_request_on_a_second_ticket_holds_the_clump_2357(tmp):
    got = ruled_dispatch(
        tmp, [{"tickets": [501, 502], "closure": ["desk.js"]}], ["desk.js"], [502]
    )
    assert "held      #501" in got.stdout, got.stdout


def test_a_run_file_with_a_shared_file_waiver_loads_and_dispatches_2357(tmp):
    # Written before #2357: the waiver is on record and waives nothing.
    def old_waiver(cache):
        path = Path(cache, "run-t.json")
        run = json.loads(path.read_text())
        run.pop("holds")
        run["waivers"] = [
            {"ticket": 500, "hold": "shared-file", "reason": "rebase is cheap"}
        ]
        path.write_text(json.dumps(run))

    got = ruled_dispatch(
        tmp,
        [{"tickets": [500], "closure": ["desk.js"]}],
        ["desk.js"],
        [],
        setup=old_waiver,
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout, got.stdout
    assert "overlap   #500" in got.stdout, got.stdout


def test_an_open_blocker_waiver_does_not_lift_a_requested_hold_2357(tmp):
    got = ruled_dispatch(
        tmp, [{"tickets": [500], "closure": ["desk.js"]}], ["desk.js"], [500]
    )
    runfile.waive("run-t", 500, "open-blocker", "ruled", root=str(Path(tmp, "cache")))
    again = dispatch_ruled_run(tmp)
    assert "held      #500  by #351" in got.stdout, got.stdout
    assert "held      #500  by #351" in again.stdout, again.stdout
