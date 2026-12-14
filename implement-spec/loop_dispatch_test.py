"""`loop.py dispatch` over declared jobs, hold requests and the closure cap."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loop
import runfile
from loop_testlib import NO_JOB, REPO, fixture_run, in_flight_clumps, loop_py
from run_fixtures import SHA_A


def dispatch_files(tmp, job, candidate_closure="fresh.py"):
    """The two files `loop.py dispatch` reads: one fresh candidate, and the
    live clumps as the run file holds them — each with its worker's job
    state, and its closure re-resolved at dispatch."""
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": [candidate_closure]}], fh)
    with Path(live).open("w") as fh:
        json.dump(in_flight_clumps(job=job, other=NO_JOB), fh)
    return cand, live


def test_the_cli_holds_the_slot_and_says_so_in_its_status_line(tmp):
    cand, live = dispatch_files(tmp, {"state": "running", "cores": 8})
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "cores" in got.stdout and "#351" in got.stdout, got.stdout
    assert "dispatch  #500" not in got.stdout, got.stdout


def test_the_cli_dispatch_treats_a_landed_clumps_null_job_as_a_freed_slot(tmp):
    # A run file sets `landed` without ever clearing `job`; charging that
    # entry's absent job record before filtering it out refuses the whole
    # tick with "live with no job record".
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": ["fresh.py"]}], fh)
    clumps = in_flight_clumps(job=None, other=NO_JOB)
    clumps[0]["landed"] = "a1b2c3d"
    with Path(live).open("w") as fh:
        json.dump(clumps, fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout, got.stdout


def test_the_cli_dispatch_frontier_ignores_a_landed_clumps_own_closure(tmp):
    # A landed clump's workspace is dead — its change is on main, and the
    # next worker branches from main — so it holds nothing. `frontier` must
    # be fed the same `unsettled` collection core_room and the peak count
    # use, or a candidate sharing a file with the landed clump's closure
    # reads as blocked by a workspace that no longer exists.
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": ["verify.py"]}], fh)
    clumps = in_flight_clumps(job=None, other=NO_JOB)
    clumps[0]["landed"] = "a1b2c3d"
    with Path(live).open("w") as fh:
        json.dump(clumps, fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout, got.stdout
    assert "held" not in got.stdout, got.stdout


def test_the_cli_dispatch_reads_a_clump_closed_in_the_run_file_as_not_live(tmp):
    # A clump closed with no landing (already fixed on main, or a nested
    # spec run) is still listed in --in-flight, with no job on record and
    # a closure the candidate shares. The run file's `closed` is what
    # frees its slot and its files — nothing in --in-flight says so.
    cache = str(Path(tmp, "cache"))
    runfile.start("run-close", 5, None, root=cache, repo=REPO)
    runfile.clump("run-close", [351], "/w/351", "sm-351", root=cache)
    runfile.clump("run-close", [412], "/w/412", "sm-412", root=cache)
    runfile.job("run-close", 412, "none", root=cache)
    runfile.close("run-close", 351, "nested spec run", root=cache)
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": ["verify.py"]}], fh)
    with Path(live).open("w") as fh:
        json.dump(in_flight_clumps(), fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        "--run",
        "run-close",
        env={"SPEC_RUN_CACHE_DIR": cache},
    )
    assert got.returncode == 0, got.stderr
    assert "dispatch  #500" in got.stdout, got.stdout
    assert "held" not in got.stdout, got.stdout


def test_the_cli_dispatch_skips_a_candidate_the_run_file_records_as_landed(
    tmp, empty_live
):
    # The candidates file is the frozen set and the run file is the
    # progress, so a landed or closed clump is not offered again.
    cache = str(Path(tmp, "cache"))
    runfile.start("run-skip", 5, None, root=cache, repo=REPO)
    runfile.clump("run-skip", [1258], "/w/1258", "a-1258", root=cache)
    runfile.clump("run-skip", [1293, 1294], "/w/1293", "a-1293", root=cache)
    runfile.clump("run-skip", [1278], "/w/1278", "a-1278", root=cache)
    runfile.land("run-skip", 1258, SHA_A, root=cache)
    runfile.close("run-skip", 1293, "already fixed on main", root=cache)
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [
                {"tickets": [1258], "closure": ["a.py"]},
                {"tickets": [1293, 1294], "closure": ["b.py"]},
                {"tickets": [1278], "closure": ["c.py"]},
                {"tickets": [1290, 1294], "closure": ["e.py"]},
                {"tickets": [1400], "closure": ["d.py"]},
            ],
            fh,
        )
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        empty_live,
        "--free",
        "4",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        "--run",
        "run-skip",
        env={"SPEC_RUN_CACHE_DIR": cache},
    )
    assert got.returncode == 0, got.stderr
    for n in (1258, 1290, 1293):
        assert f"landed #{n}: skipped" in got.stdout, got.stdout
        assert f"dispatch  #{n}" not in got.stdout, got.stdout
    # In flight (neither landed nor closed): skipped, and not as landed.
    assert "in flight #1278: skipped" in got.stdout, got.stdout
    assert "dispatch  #1278" not in got.stdout, got.stdout
    assert "landed #1278" not in got.stdout, got.stdout
    assert "dispatch  #1400" in got.stdout, got.stdout


def test_the_cli_dispatch_skips_a_candidate_already_in_flight_2623(tmp, empty_live):
    # A live clump in the run file is claimed, whether or not --in-flight lists
    # it, and so is any ticket it holds under another candidate key.
    cache = str(Path(tmp, "cache"))
    runfile.start("run-live", 5, None, root=cache, repo=REPO)
    runfile.clump("run-live", [2480], "/w/2480", "a-2480", root=cache)
    runfile.clump("run-live", [2482, 2483], "/w/2482", "a-2482", root=cache)
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [
                {"tickets": [2480], "closure": ["a.py"]},
                {"tickets": [2481, 2483], "closure": ["b.py"]},
                {"tickets": [2490], "closure": ["c.py"]},
            ],
            fh,
        )
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        empty_live,
        "--free",
        "4",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        "--run",
        "run-live",
        env={"SPEC_RUN_CACHE_DIR": cache},
    )
    assert got.returncode == 0, got.stderr
    for n in (2480, 2481):
        assert f"in flight #{n}: skipped" in got.stdout, got.stdout
        assert f"dispatch  #{n}" not in got.stdout, got.stdout
    assert "dispatch  #2490" in got.stdout, got.stdout


def test_the_cli_refuses_a_dispatch_while_a_worker_is_unrecorded(tmp):
    cand, live = dispatch_files(tmp, None)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 1, got
    assert "dispatch" not in got.stdout, got.stdout
    assert "#351" in got.stderr and "runfile.py job" in got.stderr, got.stderr
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr


def test_the_cli_says_the_declared_job_holds_the_slot_and_not_the_box(tmp):
    cand, live = dispatch_files(tmp, {"state": "running", "cores": 8})
    # The box is at its cap *and* a declared job holds the slot. The
    # answer names the job, because that is what a controller can act on.
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "28",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "#351" in got.stdout, got.stdout
    assert "every free slot is held by a declared job" in got.stdout, got.stdout
    assert got.stderr == "", got.stderr


def test_the_cli_dispatch_measures_before_it_says_a_declared_job_holds_the_slot(tmp):
    # A "nothing to dispatch" early return must not run before the
    # measurement, or a broken `ps` hides behind a healthy exit 0.
    cand, live = dispatch_files(tmp, {"state": "running", "cores": 8})
    nobin = str(Path(tmp, "empty-path"))
    Path(nobin).mkdir()
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--committed-gb",
        "4",
        env={"PATH": nobin},
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "held by a declared job" not in got.stdout, got.stdout
    assert "dispatch  #" not in got.stdout, got.stdout
    assert "--processes" in got.stderr, got.stderr


def test_a_held_clump_is_still_named_when_declared_jobs_hold_every_slot(tmp):
    cand, live = dispatch_files(
        tmp, {"state": "running", "cores": 8}, candidate_closure="verify.py"
    )
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        holds=(500,),
    )
    assert got.returncode == 0, got
    assert "held      #500  by #351 in /w/351  over verify.py" in got.stdout, got.stdout


# The closure cap (#1981): a closure past a quarter of the repo's tracked
# source files holds only the candidate's own files.
def wide_closure(n=5000):
    return [f"wide/f{i}.py" for i in range(n)]


def test_cap_closures_drops_a_closure_over_a_quarter_and_says_so():
    big = {"tickets": [7], "files": ["a.py"], "closure": ["a.py", "b.py", "c.py"]}
    kept, notes = loop.closure_mod.cap_closures([big], total=8)
    assert "closure" not in kept[0] and kept[0]["files"] == ["a.py"], kept
    assert len(notes) == 1 and "#7" in notes[0] and "cap" in notes[0], notes


def test_cap_closures_keeps_a_closure_at_a_quarter_exactly():
    small = {"tickets": [7], "files": ["a.py"], "closure": ["a.py", "b.py"]}
    kept, notes = loop.closure_mod.cap_closures([small], total=8)
    assert kept == [small] and notes == [], (kept, notes)


def cap_dispatch(tmp, live_closure, holds=()):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [{"tickets": [500], "files": ["shared.py"], "closure": ["shared.py"]}], fh
        )
    with Path(live).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [351],
                    "workspace": "/w/351",
                    "agent": "sm-351",
                    "files": ["own.py"],
                    "closure": live_closure,
                    "job": NO_JOB,
                }
            ],
            fh,
        )
    return loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "2",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        holds=holds,
    )


def test_a_live_closure_over_the_cap_holds_only_its_own_files(tmp):
    got = cap_dispatch(tmp, ["own.py", "shared.py", *wide_closure()])
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout, got.stdout
    assert "closure cap" in got.stdout and "#351" in got.stdout, got.stdout


def test_a_live_closure_under_the_cap_holds_as_before(tmp):
    got = cap_dispatch(tmp, ["own.py", "shared.py"], holds=(500,))
    assert got.returncode == 0, got
    assert "dispatch  #500" not in got.stdout, got.stdout
    assert "closure cap" not in got.stdout, got.stdout
    assert "held" in got.stdout and "shared.py" in got.stdout, got.stdout


def test_a_candidate_closure_over_the_cap_holds_only_its_own_files(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [500],
                    "files": ["mine.py"],
                    "closure": ["mine.py", "shared.py", *wide_closure()],
                }
            ],
            fh,
        )
    with Path(live).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [351],
                    "workspace": "/w/351",
                    "agent": "sm-351",
                    "files": ["shared.py"],
                    "job": NO_JOB,
                }
            ],
            fh,
        )
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "2",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout and "closure cap" in got.stdout, got.stdout


def test_a_closure_of_non_source_files_is_not_capped():
    html = {"tickets": [7], "files": ["a.html"], "closure": ["a.html", "b.html"]}
    kept, notes = loop.closure_mod.cap_closures([html], total=0)
    assert kept == [html] and notes == [], (kept, notes)


def test_source_total_is_none_for_a_directory_git_cannot_list(tmp):
    assert loop.closure_mod.source_total(str(Path(tmp, "missing"))) is None


def test_dispatch_says_so_when_the_source_files_cannot_be_counted(
    tmp, monkeypatch, capsys
):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [20], "closure": ["b.js"]}], fh)
    with Path(live).open("w") as fh:
        json.dump([], fh)
    cache = str(Path(tmp, "cache"))
    Path(cache).mkdir()
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", cache)
    monkeypatch.setattr(loop.closure_mod, "source_total", lambda repo: None)
    args = argparse.Namespace(
        candidates=cand,
        in_flight=live,
        run=fixture_run(cache, live),
        free=1,
        no_workspace_diff=True,
        processes=4,
        committed_gb=4.0,
    )
    assert loop.cmd_dispatch(args) == 0
    out = capsys.readouterr().out
    assert "closure cap: not applied" in out and "dispatch  #20" in out, out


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
