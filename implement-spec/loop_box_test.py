"""`loop.py box` and the box check `loop.py dispatch` makes."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from loop_testlib import LOOP, candidates_781, loop_py, parked_455


def test_the_cli_dispatch_charges_live_workers_at_their_peak(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    with Path(live).open("w") as fh:
        json.dump(parked_455(), fh)
    # 1 live worker, 16 measured: 16 + 3 + 4 = 23 fits.
    ok = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "16",
        "--committed-gb",
        "0",
    )
    assert ok.returncode == 0, ok.stderr
    assert (
        "peak: 16 agent processes measured, 1 live worker holding 3 of fan-out headroom"
    ) in ok.stdout, ok.stdout
    assert "1 more at 4 each projects 23" in ok.stdout, ok.stdout
    # 22 measured: 22 + 3 + 4 = 29 is over the cap of 28.
    refused = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "22",
        "--committed-gb",
        "0",
    )
    assert refused.returncode == 1
    assert "3 of review fan-out headroom for 1 live" in refused.stderr


def test_an_idle_boxs_os_process_count_is_not_the_cap_reading(tmp, empty_live):
    # A WSL box idles at ~190 OS processes. The cap counts agent processes,
    # so the CLI must dispatch when the agent count is small, and the
    # refusal must name what it counted.
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    idle = loop_py(
        "dispatch",
        "--in-flight",
        empty_live,
        "--candidates",
        cand,
        "--free",
        "1",
        "--processes",
        "19",
        "--committed-gb",
        "0",
    )
    assert idle.returncode == 0, idle.stderr
    assert "dispatch  #" in idle.stdout, idle.stdout
    full = loop_py(
        "dispatch",
        "--in-flight",
        empty_live,
        "--candidates",
        cand,
        "--free",
        "1",
        "--processes",
        "28",
        "--committed-gb",
        "0",
    )
    assert full.returncode == 1
    assert "28 agent processes" in full.stderr, full.stderr
    assert "not OS processes" in full.stderr, full.stderr


# A negative count would sit under the cap for any workers asked about,
# so the documented escape hatch would switch the gate off on a typo.
@pytest.mark.parametrize(
    "cmd", [("box", "--live", "0"), ("dispatch", "--candidates", "x", "--free", "1")]
)
def test_the_cli_refuses_a_negative_processes_override(cmd):
    got = loop_py(*cmd, "--processes", "-1", "--committed-gb", "0")
    assert got.returncode != 0, got
    assert "box ok" not in got.stdout and "dispatch" not in got.stdout
    assert "--processes" in got.stderr and "negative" in got.stderr, got.stderr


def test_the_cli_accepts_a_processes_override_of_zero():
    zero = loop_py("box", "--processes", "0", "--committed-gb", "0", "--live", "0")
    assert zero.returncode == 0, zero.stderr


def test_the_cli_dispatch_refuses_when_ps_cannot_be_run(tmp, empty_live):
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    nobin = str(Path(tmp, "empty-path"))
    Path(nobin).mkdir()
    got = loop_py(
        "dispatch",
        "--in-flight",
        empty_live,
        "--candidates",
        cand,
        "--free",
        "1",
        "--committed-gb",
        "0",
        env={"PATH": nobin},
    )
    assert got.returncode == 1, got
    assert "dispatch  #" not in got.stdout, got.stdout
    assert_refused_without_traceback(got)


def test_the_cli_refuses_when_ps_cannot_be_run(tmp):
    env = {**os.environ, "PATH": tmp}
    got = subprocess.run(
        [sys.executable, LOOP, "box", "--committed-gb", "0", "--live", "0"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert got.returncode == 1, got
    assert_refused_without_traceback(got)
    assert "box ok" not in got.stdout, got.stdout


# The count's refusal is an `agents.AgentError`, raised outside `loop.py`: an
# uncaught one also exits 1 and its traceback also names `--processes`, so
# only the refusal's own shape tells a handled refusal from a crash.
def assert_refused_without_traceback(got):
    assert "Traceback" not in got.stderr, got.stderr
    assert got.stderr.startswith("loop.py: "), got.stderr
    assert "--processes" in got.stderr, got.stderr


def test_the_cli_box_check_exits_nonzero_on_a_refusal():
    ok = loop_py("box", "--processes", "4", "--committed-gb", "4", "--live", "0")
    assert ok.returncode == 0, ok.stderr
    refused = loop_py("box", "--processes", "40", "--committed-gb", "0", "--live", "0")
    assert refused.returncode == 1
    assert "agent processes" in refused.stderr, refused.stderr


def test_the_cli_box_charges_live_workers_and_demands_the_count():
    # 18 measured + 2 live x 3 + 1 new x 4 = 28 fits; 3 live makes 31.
    ok = loop_py("box", "--processes", "18", "--committed-gb", "0", "--live", "2")
    assert ok.returncode == 0, ok.stderr
    refused = loop_py("box", "--processes", "18", "--committed-gb", "0", "--live", "3")
    assert refused.returncode == 1
    assert "9 of review fan-out headroom for 3 live" in refused.stderr


# Absent or negative is refused, never read as zero live workers.
@pytest.mark.parametrize(
    "extra, said",
    [
        ((), ["--live"]),
        (("--live", "-1"), ["--live", "negative"]),
    ],
)
def test_the_cli_box_refuses_an_absent_or_negative_live_count(extra, said):
    got = loop_py("box", "--processes", "27", "--committed-gb", "0", *extra)
    assert got.returncode != 0 and "box ok" not in got.stdout, got
    for word in said:
        assert word in got.stderr, got.stderr


def test_a_landed_clump_is_not_a_live_worker_for_the_peak_charge(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    clumps = parked_455()
    for c in clumps:
        c["landed"] = "abc1234"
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
        "20",
        "--committed-gb",
        "0",
    )
    assert "0 live workers" in got.stdout + got.stderr, got
