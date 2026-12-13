"""Tests for the dispatch loop's command line. The seams: a fixture run over
a stub tracker and a stub agent list. The loop's prose has no test: there is
no harness that runs a skill's own text. Shared setup: `loop_testlib.py`.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
import loop
import seat_box
from loop_testlib import (
    HOT,
    candidates_781,
    fixture_run,
    loop_py,
    make_workspace,
    parked_455,
    run_in,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity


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
    "sweep": "cmd_sweep",
    "hub": "cmd_hub",
    "landing": "cmd_landing",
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
        "sweep": ["sweep", "--run", "r"],
        "hub": ["hub", "--candidates", "c", "--landed", "a"],
        "landing": ["landing", "--clump", "1", "--agent", "a"],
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


def test_origin_default_reads_the_repo_it_is_given_and_never_assumes_main(tmp):
    work = make_workspace(tmp, [], default="trunk")
    assert seat_box.origin_default(work) == "origin/trunk"
    run_in(work, "git", "remote", "set-head", "origin", "-d")
    with pytest.raises(holds_mod.LoopError) as exc:
        seat_box.origin_default(work)
    assert "git remote set-head origin -a" in str(exc.value)


def test_a_leaked_git_dir_does_not_repoint_the_loops_git(tmp, monkeypatch):
    work = make_workspace(tmp, [], default="trunk")
    want = run_in(work, "git", "branch", "--show-current").strip()
    other = str(Path(tmp, "other"))
    run_in(tmp, "git", "init", "-q", "-b", "elsewhere", other)
    monkeypatch.setenv("GIT_DIR", str(Path(other, ".git")))
    assert want != "elsewhere"
    assert seat_box.git(["branch", "--show-current"], cwd=work).strip() == want
