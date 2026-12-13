"""`loop.py dispatch` over declared parallel jobs and settled clumps."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from loop_testlib import NO_JOB, REPO, dispatch_files, in_flight_clumps, loop_py
from run_fixtures import SHA_A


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
    for n in (1258, 1293):
        assert f"landed #{n}: skipped" in got.stdout, got.stdout
        assert f"dispatch  #{n}" not in got.stdout, got.stdout
    # Still in flight (neither landed nor closed): not skipped.
    assert "landed #1278" not in got.stdout, got.stdout
    assert "dispatch  #1400" in got.stdout, got.stdout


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
