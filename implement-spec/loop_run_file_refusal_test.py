"""`loop.py dispatch`'s refusals where the run file and the in-flight list disagree."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from loop_testlib import LOOP, NO_JOB, REPO, loop_py, run_file_dispatch
from run_fixtures import drop_job


def test_dispatch_names_runfile_clump_for_an_unregistered_clump_1126(tmp):
    # `runfile.py job` fails with "has no clump" on a clump the run file never
    # registered, so the refusal must name `runfile.py clump`, not `job`.

    cand, live, env = run_file_dispatch(tmp, ("none",))
    cache = env["SPEC_RUN_CACHE_DIR"]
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
    assert got.returncode == 1, got
    assert "#777" in got.stderr and "runfile.py clump" in got.stderr, got.stderr
    assert "no job record" not in got.stderr, got.stderr
    # A registered clump with no job still names `job`.
    runfile.clump("run-t", [888], "/w/888", "sm-888", root=cache)
    drop_job("run-t", cache, 888)
    clumps[-1]["tickets"] = [888]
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
    assert got.returncode == 1, got
    assert "#888 is live with no job record" in got.stderr, got.stderr
    assert "not registered" not in got.stderr, got.stderr


def test_dispatch_names_the_overlap_when_an_unregistered_key_shares_tickets(tmp):
    # In-flight [300, 351] against a registered [351]: `runfile.py clump
    # --tickets 300,351` refuses on "already in clump #351", so the refusal
    # names the overlap instead of prescribing it.
    cand, live, env = run_file_dispatch(tmp, ("none",))
    with Path(live).open() as fh:
        clumps = json.load(fh)
    clumps[0]["tickets"] = [300, 351]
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
    assert got.returncode == 1, got
    assert "#300" in got.stderr and "#351" in got.stderr, got.stderr
    assert "overlaps" in got.stderr, got.stderr
    assert "runfile.py clump" not in got.stderr, got.stderr


def test_dispatch_refuses_when_only_the_in_flight_file_carries_the_job_1107(tmp):
    # The refusal must come from the run file's silence: an in-flight `job`
    # that would charge cleanly is ignored once --run is given.
    cand, live, env = run_file_dispatch(tmp, None)
    with Path(live).open() as fh:
        clumps = json.load(fh)
    clumps[0]["job"] = NO_JOB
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
    assert got.returncode == 1, got
    assert "#351 is live with no job record" in got.stderr, got.stderr


def test_dispatch_matches_a_multi_ticket_clump_by_its_lowest_ticket_1107(tmp):
    # The run file, not a stale in-flight `job`, is the charge, and the
    # clump is found by min(tickets) whatever order its tickets are listed.

    cache = str(Path(tmp, "cache"))
    Path(cache).mkdir(parents=True)
    runfile.start("run-t", 5, None, root=cache, repo=REPO)
    runfile.clump("run-t", [351, 360], "/w/351", "sm-351", root=cache)
    runfile.job("run-t", 351, "running", 8, root=cache)
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": ["fresh.py"]}], fh)
    with Path(live).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [360, 351],
                    "workspace": "/w/351",
                    "agent": "sm-351",
                    "closure": ["verify.py"],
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
        "--run",
        "run-t",
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env={"SPEC_RUN_CACHE_DIR": cache},
    )
    assert got.returncode == 0, got
    assert "#351 declared 8 cores" in got.stdout, got.stdout


def test_dispatch_requires_a_run_id_1107(tmp, empty_live):
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": ["fresh.py"]}], fh)
    got = subprocess.run(
        [
            sys.executable,
            LOOP,
            "dispatch",
            "--candidates",
            cand,
            "--in-flight",
            empty_live,
            "--free",
            "1",
            "--processes",
            "4",
            "--committed-gb",
            "4",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert got.returncode != 0, got
    assert "--run" in got.stderr, got.stderr
    assert "dispatch  #500" not in got.stdout, got.stdout


def test_a_job_field_in_the_in_flight_file_is_never_charged_1107(tmp):
    # The in-flight file claims an 8-core job; the run file records none.
    # Only the run file's record is charged, so the slot is free.
    cand, live, env = run_file_dispatch(tmp, ("done",))
    with Path(live).open() as fh:
        clumps = json.load(fh)
    clumps[0]["job"] = {"state": "running", "cores": 8}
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
    assert "declared 8 cores" not in got.stdout, got.stdout
    assert "dispatch  #500" in got.stdout, got.stdout
