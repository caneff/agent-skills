"""Tests for the dispatch loop's command line. The seams: a fixture run over
a stub tracker and a stub agent list. The loop's prose has no test: there is
no harness that runs a skill's own text. Shared setup: `loop_testlib.py`.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import fixture_identity
import holds as holds_mod
import loop
import pytest
from loop_testlib import HOT, LOOP, candidates_781, fixture_run, loop_py, parked_455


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
    assert "Traceback" not in refused.stderr, refused.stderr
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
    assert "Traceback" not in full.stderr, full.stderr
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
    assert "Traceback" not in got.stderr, got.stderr
    assert "box ok" not in got.stdout and "dispatch" not in got.stdout
    assert "--processes" in got.stderr and "negative" in got.stderr, got.stderr


def test_the_cli_accepts_a_processes_override_of_zero():
    zero = loop_py("box", "--processes", "0", "--committed-gb", "0", "--live", "0")
    assert zero.returncode == 0, zero.stderr


def test_the_cli_dispatch_refuses_when_a_run_file_cannot_be_read(tmp, empty_live):
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    runs = Path(tmp, "runs")
    runs.mkdir()
    run_id = fixture_run(str(runs), empty_live)
    (runs / "broken.json").write_text('{"run_id": "broken"}')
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
        "--run",
        run_id,
        env={"SPEC_RUN_CACHE_DIR": str(runs)},
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "could not read the run file" in got.stderr, got.stderr
    assert "dispatch  #" not in got.stdout, got.stdout
    assert_refusal_shape(got)


def test_the_cli_refuses_when_a_run_file_cannot_be_read(tmp):
    runs = Path(tmp, "runs")
    runs.mkdir()
    (runs / "broken.json").write_text('{"run_id": "broken"}')
    env = {**os.environ, "SPEC_RUN_CACHE_DIR": str(runs)}
    got = subprocess.run(
        [sys.executable, LOOP, "box", "--committed-gb", "0", "--live", "0"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "could not read the run file" in got.stderr, got.stderr
    assert_refusal_shape(got)
    assert "box ok" not in got.stdout, got.stdout


# The count's refusal is an `agents.AgentError`, raised outside `loop.py`: an
# uncaught one also exits 1 and its traceback also names `--processes`, so
# only the refusal's own shape tells a handled refusal from a crash.
def assert_refusal_shape(got):
    assert got.stderr.startswith("loop.py: "), got.stderr
    assert "--processes" in got.stderr, got.stderr


def test_the_cli_box_check_exits_nonzero_on_a_refusal():
    ok = loop_py("box", "--processes", "4", "--committed-gb", "4", "--live", "0")
    assert ok.returncode == 0, ok.stderr
    refused = loop_py("box", "--processes", "40", "--committed-gb", "0", "--live", "0")
    assert refused.returncode == 1
    assert "Traceback" not in refused.stderr, refused.stderr
    assert "agent processes" in refused.stderr, refused.stderr


def test_the_cli_box_charges_live_workers_and_demands_the_count():
    # 18 measured + 2 live x 3 + 1 new x 4 = 28 fits; 3 live makes 31.
    ok = loop_py("box", "--processes", "18", "--committed-gb", "0", "--live", "2")
    assert ok.returncode == 0, ok.stderr
    refused = loop_py("box", "--processes", "18", "--committed-gb", "0", "--live", "3")
    assert refused.returncode == 1
    assert "Traceback" not in refused.stderr, refused.stderr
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
    assert "Traceback" not in got.stderr, got.stderr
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


def test_the_cli_dispatch_prints_the_picks_and_what_holds_the_rest(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    with Path(live).open("w") as fh:
        json.dump(parked_455(), fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "2",
        "--processes",
        "6",
        "--committed-gb",
        "4",
        holds=(452, 457, 458),
    )
    assert got.returncode == 0, got.stderr
    assert "dispatch  #501" in got.stdout, got.stdout
    assert "held      #452" in got.stdout, got.stdout
    assert HOT in got.stdout and "/w/implement-455" in got.stdout


def test_the_cli_hub_says_whether_a_landing_moved_the_queues_closures(tmp):
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    hub = loop_py("hub", "--candidates", cand, "--landed", HOT)
    assert hub.returncode == 0, hub.stderr
    assert "re-explore" in hub.stdout, hub.stdout
    quiet = loop_py("hub", "--candidates", cand, "--landed", "tests/all.sh")
    assert quiet.returncode == 0, quiet.stderr
    assert "no hub" in quiet.stdout, quiet.stdout


def test_the_cli_dispatch_refuses_when_the_box_has_no_room(tmp, empty_live):
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    got = loop_py(
        "dispatch",
        "--in-flight",
        empty_live,
        "--candidates",
        cand,
        "--free",
        "1",
        "--processes",
        "40",
        "--committed-gb",
        "0",
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "dispatch" not in got.stdout, got.stdout
    assert "agent processes" in got.stderr, got.stderr


def test_the_cli_refuses_a_seat_in_a_worktree_it_makes_itself(tmp):
    # Deterministic, unlike reading whichever seat the suite happens to run
    # in: a repo with a linked worktree, built here, refused there.
    primary = str(Path(tmp, "primary"))
    linked = str(Path(tmp, "linked"))
    git = ["git", *fixture_identity.c_args()]
    subprocess.run(["git", "init", "-q", primary], check=True, timeout=60)
    Path(primary, "f").open("w").close()
    subprocess.run([*git, "-C", primary, "add", "f"], check=True, timeout=60)
    subprocess.run(
        [*git, "-C", primary, "commit", "-q", "-m", "one"], check=True, timeout=60
    )
    subprocess.run(
        ["git", "-C", primary, "worktree", "add", "-q", linked, "-b", "implement-1"],
        check=True,
        timeout=60,
    )
    got = loop_py("seat", cwd=linked)
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "worktree" in got.stderr and "worker" in got.stderr, got.stderr
    subprocess.run(
        ["git", "-C", primary, "worktree", "remove", "--force", linked],
        check=True,
        timeout=60,
    )


def test_the_cli_accepts_a_seat_in_a_spec_worktree_it_makes_itself(tmp):
    primary = str(Path(tmp, "primary"))
    linked = str(Path(tmp, "linked"))
    git = ["git", *fixture_identity.c_args()]
    subprocess.run(["git", "init", "-q", primary], check=True, timeout=60)
    Path(primary, "f").open("w").close()
    subprocess.run([*git, "-C", primary, "add", "f"], check=True, timeout=60)
    subprocess.run(
        [*git, "-C", primary, "commit", "-q", "-m", "one"], check=True, timeout=60
    )
    subprocess.run(
        ["git", "-C", primary, "worktree", "add", "-q", linked, "-b", "spec-1262"],
        check=True,
        timeout=60,
    )
    got = loop_py("seat", cwd=linked)
    assert got.returncode == 0, got
    assert got.stdout.startswith("spec-1262"), got.stdout
    subprocess.run(
        ["git", "-C", primary, "worktree", "remove", "--force", linked],
        check=True,
        timeout=60,
    )


def test_an_in_flight_entry_with_no_workspace_is_one_line_not_a_traceback(tmp):
    # The other flag's hand-built file: `frontier` indexes `workspace` on
    # every live entry, so the reader has to require it there.
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    with Path(live).open("w") as fh:
        json.dump([{"tickets": [455], "closure": [HOT]}], fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "2",
        "--committed-gb",
        "0",
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "workspace" in got.stderr, got.stderr
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr


def test_the_cli_dispatch_takes_only_what_the_box_has_room_for(tmp, empty_live):
    cand = str(Path(tmp, "candidates.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [
                {"tickets": [452], "closure": ["a.js"]},
                {"tickets": [457], "closure": ["b.js"]},
                {"tickets": [458], "closure": ["c.js"]},
            ],
            fh,
        )
    got = loop_py(
        "dispatch",
        "--in-flight",
        empty_live,
        "--candidates",
        cand,
        "--free",
        "3",
        "--processes",
        "23",
        "--committed-gb",
        "23",
    )
    assert got.returncode == 0, got.stderr
    assert got.stdout.count("dispatch  ") == 1, got.stdout
    assert "room for 1 of 3" in got.stdout, got.stdout


# --- one handler per subcommand (#1769) ---------------------------------

SUBCOMMAND_HANDLERS = {
    "seat": "cmd_seat",
    "box": "cmd_box",
    "dispatch": "cmd_dispatch",
    "hub": "cmd_hub",
    "landing": "cmd_landing",
    "tail": "cmd_tail",
    "pr-check": "cmd_pr_check",
}


def test_each_subcommand_parses_to_its_own_handler_1769():
    argv = {
        "seat": ["seat"],
        "box": ["box", "--committed-gb", "1", "--live", "0"],
        "dispatch": [
            "dispatch",
            "--candidates",
            "c",
            "--in-flight",
            "f",
            "--run",
            "r",
            "--free",
            "1",
            "--committed-gb",
            "1",
        ],
        "hub": ["hub", "--candidates", "c", "--landed", "a"],
        "landing": ["landing", "--clump", "1", "--agent", "a"],
        "tail": ["tail", "r", "--clump", "1", "--sha", "a", "--no-outstanding"],
        "pr-check": ["pr-check", "r", "--clump", "1", "--pr", "2"],
    }
    parser = loop.build_parser()
    for command, handler in SUBCOMMAND_HANDLERS.items():
        assert parser.parse_args(argv[command]).func is getattr(loop, handler)


def test_cmd_dispatch_runs_alone_without_the_parser_1769(tmp, monkeypatch, capsys):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [20], "closure": ["b.js"]}], fh)
    with Path(live).open("w") as fh:
        json.dump([], fh)
    cache = str(Path(tmp, "cache"))
    Path(cache).mkdir()
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", cache)
    run_id = fixture_run(cache, live)
    args = argparse.Namespace(
        candidates=cand,
        in_flight=live,
        run=run_id,
        free=1,
        no_workspace_diff=True,
        start=None,
        processes=4,
        committed_gb=4.0,
    )
    assert loop.cmd_dispatch(args) == 0
    assert "dispatch  #20  #20" in capsys.readouterr().out


def test_run_turns_a_handlers_loop_error_into_a_refusal_1769(monkeypatch, capsys):
    def refuse(args):
        raise holds_mod.LoopError("nope")

    monkeypatch.setattr(loop, "cmd_seat", refuse)
    assert loop.run(["loop.py", "seat"]) == 1
    assert "loop.py: nope" in capsys.readouterr().err


def test_box_ok_says_which_counter_won(capsys, monkeypatch):
    monkeypatch.setattr(
        loop.agents,
        "agent_count",
        lambda args: (
            7,
            "live claude/agy processes (7) over run files (2)",
            None,
            None,
        ),
    )
    args = argparse.Namespace(processes=None, committed_gb=0, live=0)
    assert loop.cmd_box(args) == 0
    assert "live claude/agy processes (7)" in capsys.readouterr().out
