"""The `dispatch` lines and the `implement-dispatch` command under each pick."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatch_view
import holds as holds_mod
import sweep_view
from loop_testlib import (
    HERDR_GONE,
    HOT,
    agent_stub,
    dispatch_files,
    herdr_agent,
    live_clumps,
    loop_py,
    parked_455,
    picked_for,
    run_file_dispatch,
)
from run_fixtures import HOLD_ALL


def test_picks_takes_the_widest_closure_first():
    # Two free slots, three independent candidates (no collisions) with
    # closure sizes 1, 4 and 2 in ticket order — the widest goes out first,
    # then the next-widest, ahead of ticket order.
    candidates = [
        {"tickets": [10], "closure": ["a.js"]},
        {"tickets": [20], "closure": ["b.js", "c.js", "d.js", "e.js"]},
        {"tickets": [30], "closure": ["f.js", "g.js"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(candidates, []), 2)
    assert [c["tickets"] for c in picked] == [[20], [30]]
    assert held == []


def test_a_wide_clump_held_by_a_live_workspace_stays_off_the_frontier():
    # The widest-first sort runs inside `picks`, on what `frontier` already
    # filtered — a regression that moved the sort above the frontier's
    # exclusion would dispatch #20 straight into #455's collision. #20 is
    # the widest candidate here and still held; #30, the narrower one, is
    # what goes out.
    candidates = [
        {"tickets": [20], "closure": ["b.js", "c.js", "d.js", HOT]},
        {"tickets": [30], "closure": ["f.js", "g.js"]},
    ]
    picked = picked_for(candidates, parked_455(), 2, HOLD_ALL)
    assert [c["tickets"] for c in picked] == [[30]]


def test_the_cli_dispatch_names_the_widest_clump_first(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [
                {"tickets": [10], "closure": ["a.js"]},
                {"tickets": [20], "closure": ["b.js", "c.js", "d.js", "e.js"]},
                {"tickets": [30], "closure": ["f.js", "g.js"]},
            ],
            fh,
        )
    with Path(live).open("w") as fh:
        json.dump([], fh)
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
    assert got.returncode == 0, got.stderr
    lines = [line for line in got.stdout.splitlines() if line.startswith("dispatch")]
    assert lines == ["dispatch  #20  #20", "dispatch  #30  #30"], got.stdout


def test_each_pick_prints_its_implement_dispatch_command_carrying_the_run(tmp):
    # A run's --run on every plain dispatch was prose only: the command the
    # controller runs is printed here, with the run id dispatch was itself
    # given. It also carries the run's recorded target checkout, not the
    # cwd's: `implement-dispatch` resolves issue numbers against a
    # checkout, and the cwd may be another repo.
    target = str(Path(tmp, "target").resolve())
    Path(target).mkdir(parents=True)
    subprocess.run(["git", "init", "-q", target], check=True)
    cand, live, env = run_file_dispatch(tmp, ("none",), repo=target)
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500, 502], "closure": ["fresh.py"]}], fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "2",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env=env,
    )
    assert got.returncode == 0, got
    commands = [line for line in got.stdout.splitlines() if line.startswith("command")]
    assert commands == [
        f"command   implement-dispatch 500 502 --clump --run run-t --repo {target}"
    ], got.stdout


def test_the_printed_command_shell_quotes_a_target_path_with_a_space_1190(tmp):
    target = str(Path(tmp, "a repo").resolve())
    Path(target).mkdir(parents=True)
    subprocess.run(["git", "init", "-q", target], check=True)
    cand, live, env = run_file_dispatch(tmp, ("none",), repo=target)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "2",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env=env,
    )
    assert got.returncode == 0, got
    assert f"--run run-t --repo '{target}'" in got.stdout, got.stdout


def test_dispatch_refuses_a_run_file_that_names_no_target_repo_1190(tmp):
    # A run file from before the field loads, but a command printed without
    # `--repo` would claim against the cwd's origin: refuse, never omit.
    cand, live, env = run_file_dispatch(tmp, ("none",), legacy=True)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--run",
        "run-t",
        "--free",
        "2",
        "--processes",
        "4",
        "--committed-gb",
        "4",
        env=env,
    )
    assert got.returncode == 1, got
    assert "names no target repo" in got.stderr, got.stderr
    assert "implement-dispatch" not in got.stdout, got.stdout


def test_a_closed_clump_is_not_diffed():
    asked = []
    live = [
        {
            "tickets": [9],
            "workspace": "/w/9",
            "closure": ["a"],
            "closed": "nested spec run",
        }
    ]
    got = dispatch_view.with_workspace_diffs(live, lambda ws: asked.append(ws) or ["z"])
    assert asked == [] and holds_mod.paths(got[0]) == {"a"}, (asked, got)


def test_the_sweep_skips_a_closed_clump():
    calls = []
    clumps = live_clumps()
    clumps[1]["closed"] = "already fixed on main"
    get = agent_stub(
        {"skills-1": herdr_agent("working"), "skills-3": HERDR_GONE}, calls
    )
    state = sweep_view.sweep(clumps, get)
    assert calls == ["skills-1", "skills-3"], calls
    assert [w["agent"] for w in state["workers"]] == ["skills-1", "skills-3"], state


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
