"""What `dispatch` reads and prints: the run file, each live workspace's
diff, and the dispatch lines."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatch_view
import holds as holds_mod
import runfile
from loop_testlib import REPO, loop_py, make_workspace, run_file_dispatch, run_in
from run_fixtures import HOLD_ALL, SHA_A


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
    assert "Traceback" not in got.stderr, got.stderr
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


def test_load_run_reads_a_run_file_and_wraps_its_refusal_as_a_loop_error(tmp):
    # One loader behind `with_run_jobs` and `sweep --run`.
    runfile.start("run-loader", slots=2, root=tmp, repo=REPO)
    runfile.clump("run-loader", [7], "/w/7", "skills-7", root=tmp)
    run = dispatch_view.load_run("run-loader", tmp)
    assert [c["tickets"] for c in run["clumps"]] == [[7]], run
    with pytest.raises(holds_mod.LoopError) as exc:
        dispatch_view.load_run("run-none", tmp)
    assert "run-none" in str(exc.value)


def test_a_workspaces_real_diff_joins_its_in_flight_closure():
    # The closure resolved from the ticket's named files misses what the
    # worker's diff really reaches; the diff is unioned in at every dispatch.
    live = [{"tickets": [431], "workspace": "/w/431", "closure": ["rig.mjs"]}]
    got = dispatch_view.with_workspace_diffs(
        live, lambda ws: ["server.collection.test.mjs", "rig.mjs"]
    )
    assert holds_mod.paths(got[0]) == {"rig.mjs", "server.collection.test.mjs"}, got
    assert holds_mod.paths(live[0]) == {"rig.mjs"}, "the input was mutated"


def test_an_undeclared_file_in_the_diff_holds_a_candidate_off_the_frontier():
    live = dispatch_view.with_workspace_diffs(
        [{"tickets": [431], "workspace": "/w/431", "closure": ["rig.mjs"]}],
        lambda ws: ["docs/obs-layout.md"],
    )
    cand = [{"tickets": [442], "closure": ["docs/obs-layout.md"]}]
    state = holds_mod.frontier(cand, live, HOLD_ALL)
    assert state["dispatchable"] == [], state
    assert state["held"][0]["over"] == ["docs/obs-layout.md"], state


def test_a_subtree_clump_without_a_closure_gets_the_diff_in_its_files():
    got = dispatch_view.with_workspace_diffs(
        [{"tickets": [5], "workspace": "/w/5", "files": ["a/x.js"]}],
        lambda ws: ["b/y.js"],
    )
    assert holds_mod.paths(got[0]) == {"a/x.js", "b/y.js"}, got
    assert "closure" not in got[0], got


def test_a_landed_clump_is_not_diffed():
    asked = []
    live = [{"tickets": [9], "workspace": "/w/9", "closure": ["a"], "landed": True}]
    got = dispatch_view.with_workspace_diffs(live, lambda ws: asked.append(ws) or ["z"])
    assert asked == [] and holds_mod.paths(got[0]) == {"a"}, (asked, got)


def test_a_diff_that_cannot_be_read_refuses_rather_than_reading_empty():
    def broken(ws):
        raise holds_mod.LoopError(f"no diff for {ws}")

    with pytest.raises(holds_mod.LoopError) as exc:
        dispatch_view.with_workspace_diffs(
            [{"tickets": [3], "workspace": "/w/3", "closure": ["a"]}], broken
        )
    assert "clump #3" in str(exc.value) and "/w/3" in str(exc.value)


def test_workspace_diff_lists_files_changed_against_the_origin_default(tmp):
    # A default that is not `main` and two commits on the branch: a diff
    # against a hard-coded `origin/main`, or against `HEAD~1`, reads wrong.
    work = make_workspace(tmp, ["b.txt", "c.txt"], default="trunk")
    assert sorted(dispatch_view.workspace_diff(work)) == ["b.txt", "c.txt"]
    with pytest.raises(holds_mod.LoopError):
        dispatch_view.workspace_diff(str(Path(tmp, "missing")))


def make_slice_workspace(tmp, own, landed):
    """`make_workspace`, plus an origin `spec-9` holding each of `landed`
    (other slices' files), and a branch cut from it that adds each of `own`
    and records `branch.implement-1.base` as `spec-9` the way dispatch does."""
    work = make_workspace(tmp, [])
    run_in(work, "git", "checkout", "-q", "-b", "spec-9", "origin/main")
    for name in landed:
        with Path(work, name).open("w") as fh:
            fh.write("s")
        run_in(work, "git", "add", name)
        run_in(work, "git", "commit", "-qm", f"landed {name}")
    run_in(work, "git", "push", "-q", "origin", "spec-9")
    run_in(work, "git", "checkout", "-q", "implement-1")
    run_in(work, "git", "reset", "-q", "--hard", "origin/spec-9")
    run_in(work, "git", "config", "branch.implement-1.base", "spec-9")
    for name in own:
        with Path(work, name).open("w") as fh:
            fh.write("b")
        run_in(work, "git", "add", name)
        run_in(work, "git", "commit", "-qm", f"add {name}")
    return work


def test_workspace_diff_of_a_slice_is_against_its_integration_branch_1486(tmp):
    # A slice branch holds every slice already landed on `spec-<p>`; against
    # the default they all read as its own files and hold unrelated clumps.
    work = make_slice_workspace(tmp, own=["own.txt"], landed=["landed.txt"])
    assert dispatch_view.workspace_diff(work) == ["own.txt"]


def test_workspace_diff_of_a_branch_with_no_recorded_base_is_against_default(tmp):
    work = make_slice_workspace(tmp, own=["own.txt"], landed=["landed.txt"])
    run_in(work, "git", "config", "--unset", "branch.implement-1.base")
    assert sorted(dispatch_view.workspace_diff(work)) == ["landed.txt", "own.txt"]


def test_workspace_diff_of_a_slice_that_merged_an_advanced_integration_branch_1486(tmp):
    # spec-9 moved on after the slice was cut and the slice merged it in;
    # the other slice's file is still not its own.
    work = make_slice_workspace(tmp, own=["own.txt"], landed=[])
    run_in(work, "git", "checkout", "-q", "spec-9")
    with Path(work, "later.txt").open("w") as fh:
        fh.write("s")
    run_in(work, "git", "add", "later.txt")
    run_in(work, "git", "commit", "-qm", "later slice")
    run_in(work, "git", "push", "-q", "origin", "spec-9")
    run_in(work, "git", "checkout", "-q", "implement-1")
    run_in(work, "git", "merge", "-q", "--no-edit", "origin/spec-9")
    assert dispatch_view.workspace_diff(work) == ["own.txt"]


def test_workspace_diff_reads_a_base_that_is_not_an_integration_branch_as_no_slice(tmp):
    # As `implement/fix_check.py` reads it: only `spec-<n>` marks a slice.
    work = make_slice_workspace(tmp, own=["own.txt"], landed=["landed.txt"])
    run_in(work, "git", "config", "branch.implement-1.base", "main")
    assert sorted(dispatch_view.workspace_diff(work)) == ["landed.txt", "own.txt"]


def test_workspace_diff_of_a_slice_whose_integration_branch_is_gone_names_the_key(tmp):
    work = make_slice_workspace(tmp, own=["own.txt"], landed=[])
    run_in(work, "git", "config", "branch.implement-1.base", "spec-77")
    with pytest.raises(holds_mod.LoopError) as exc:
        dispatch_view.workspace_diff(work)
    assert "branch.implement-1.base" in str(exc.value)
    assert "origin/spec-77" in str(exc.value)


def test_workspace_diff_includes_uncommitted_and_untracked_edits_1254(tmp):
    # A worker that has not committed yet has still reached its files; the
    # committed history alone reads it as touching nothing.
    work = make_workspace(tmp, ["b.txt"])
    with Path(work, "a.txt").open("w") as fh:
        fh.write("edited, unstaged")
    with Path(work, "staged.txt").open("w") as fh:
        fh.write("s")
    run_in(work, "git", "add", "staged.txt")
    with Path(work, "untracked.txt").open("w") as fh:
        fh.write("u")
    assert sorted(dispatch_view.workspace_diff(work)) == [
        "a.txt",
        "b.txt",
        "staged.txt",
        "untracked.txt",
    ]


def test_workspace_diff_names_both_sides_of_a_rename(tmp):
    # A candidate naming the old path collides with the rename.
    work = make_workspace(tmp, [])
    run_in(work, "git", "mv", "a.txt", "renamed.txt")
    run_in(work, "git", "commit", "-qm", "rename")
    assert sorted(dispatch_view.workspace_diff(work)) == ["a.txt", "renamed.txt"]


def test_workspace_diff_returns_a_non_ascii_path_unquoted(tmp):
    # git's default output quotes it, so it never matches a raw path.
    work = make_workspace(tmp, ["caf\u00e9.md"])
    assert dispatch_view.workspace_diff(work) == ["caf\u00e9.md"]


def test_workspace_diff_refuses_a_directory_that_is_not_its_own_checkout(tmp):
    # A workspace path with its `.git` gone resolves to the checkout around
    # it and would read as a branch that changed nothing.
    work = make_workspace(tmp, ["b.txt"])
    inner = str(Path(work, "gone"))
    Path(inner).mkdir()
    with pytest.raises(holds_mod.LoopError) as exc:
        dispatch_view.workspace_diff(inner)
    assert "not a checkout root" in str(exc.value)


def test_the_cli_dispatch_says_when_it_skipped_the_workspace_diff(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [10], "closure": ["a.js"]}], fh)
    with Path(live).open("w") as fh:
        json.dump([], fh)
    args = (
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
    skipped = loop_py(*args)
    assert "workspace diff: SKIPPED" in skipped.stdout, skipped.stdout
    read = loop_py(*args, real_workspaces=True)
    assert read.returncode == 0, read.stderr
    assert "SKIPPED" not in read.stdout, read.stdout


def test_the_cli_dispatch_holds_a_candidate_on_a_file_only_the_diff_reaches(tmp):
    work = make_workspace(tmp, ["b.txt"])
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [442], "closure": ["b.txt"]}], fh)
    with Path(live).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [431],
                    "workspace": work,
                    "closure": ["a.txt"],
                    "job": {"state": "running", "cores": 1},
                }
            ],
            fh,
        )
    args = (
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
    got = loop_py(*args, real_workspaces=True, holds=(442,))
    assert got.returncode == 0, got.stderr
    assert "dispatch  #442" not in got.stdout, got.stdout
    assert "b.txt" in got.stdout, got.stdout
    with Path(live).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [431],
                    "workspace": work + "-gone",
                    "closure": ["a.txt"],
                    "job": {"state": "running", "cores": 1},
                }
            ],
            fh,
        )
    refused = loop_py(*args, real_workspaces=True)
    assert refused.returncode == 1, refused.stdout
    assert "Traceback" not in refused.stderr, refused.stderr
    assert "431" in refused.stderr, refused.stderr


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
