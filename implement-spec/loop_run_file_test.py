"""`loop.py dispatch` reading job records from the run file."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from loop_testlib import LOOP, candidates_781, loop_py, run_file_dispatch


def test_dispatch_without_an_in_flight_snapshot_is_refused(tmp):
    # An omitted snapshot must not read as "no worker is live".
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    got = subprocess.run(
        [
            sys.executable,
            LOOP,
            "dispatch",
            "--candidates",
            cand,
            "--free",
            "1",
            "--processes",
            "1",
            "--committed-gb",
            "0",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert got.returncode != 0, got
    assert "--in-flight" in got.stderr, got.stderr
    assert "dispatch  #" not in got.stdout, got.stdout


def test_dispatch_reads_the_job_record_from_the_run_file_1107(tmp):
    cand, live, env = run_file_dispatch(tmp, ("running", 8))
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env=env,
    )
    assert got.returncode == 0, got
    assert "#351 declared 8 cores" in got.stdout, got.stdout
    assert "dispatch  #500" not in got.stdout, got.stdout


def test_dispatch_refuses_a_clump_the_run_file_has_no_job_for_1107(tmp):
    cand, live, env = run_file_dispatch(tmp, None)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env=env,
    )
    assert got.returncode == 1, got
    assert "#351 is live with no job record" in got.stderr, got.stderr


def test_dispatch_does_not_wait_for_pr_up_on_a_freshly_registered_clump_1311(tmp):
    # A clump registered and never declared (the worker has sent nothing yet)
    # charges nothing, so the free slot is dispatched into at once.
    cand, live, env = run_file_dispatch(tmp, ("none",))
    cache = env["SPEC_RUN_CACHE_DIR"]
    runfile.clump("run-t", [777], "/w/777", "sm-777", root=cache)
    with Path(live).open() as fh:
        clumps = json.load(fh)
    clumps.append(
        {
            "tickets": [777],
            "workspace": "/w/777",
            "agent": "sm-777",
            "closure": ["x.py"],
        }
    )
    with Path(live).open("w") as fh:
        json.dump(clumps, fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env=env,
    )
    assert got.returncode == 0, got
    assert "dispatch  #500" in got.stdout, got.stdout


def test_a_tick_between_the_workers_own_write_and_the_controllers_turn_holds_the_slots_1339(
    tmp,
):
    # Registration records `none`, so a tick before any declaration dispatches
    # into the free slot. The worker then records its own 8-core job with the
    # CLI, in its own process, and no controller turn follows: the next tick
    # must read that record and hold the slots.
    cand, live, env = run_file_dispatch(tmp, ("none",))
    tick = (
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    before = loop_py(*tick, env=env)
    assert "dispatch  #500" in before.stdout, before
    wrote = subprocess.run(
        [
            sys.executable,
            runfile.__file__,
            "job",
            "run-t",
            "--clump",
            "351",
            "--cores",
            "8",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, **env},
    )
    assert wrote.returncode == 0, wrote
    after = loop_py(*tick, env=env)
    assert after.returncode == 0, after
    assert "#351 declared 8 cores" in after.stdout, after.stdout
    assert "dispatch  #500" not in after.stdout, after.stdout
