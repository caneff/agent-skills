# ruff: noqa: F811  (a test parameter naming an imported fixture)

import fcntl
import os
import subprocess
import sys
from pathlib import Path

import pytest
import runfile
from run_fixtures import SHA_A
from runfile_testlib import (  # noqa: F401  (fixtures are requested by name)
    REPO,
    RUNFILE,
    cache,
    cli,
    git_checkout,
    names_in,
    runs_in,
)


def test_checkout_top_ignores_git_environment_that_repoints_git(
    git_checkout, monkeypatch
):
    # A GIT_WORK_TREE inherited from a hook or a parent shell makes raw
    # `git -C <target> rev-parse --show-toplevel` answer with the other repo.
    target = git_checkout("target")
    other = git_checkout("other")
    monkeypatch.setenv("GIT_WORK_TREE", other)
    assert runfile.checkout_top(target) == target


def test_the_file_lands_at_run_id_dot_json_under_the_cache_dir(cache):
    runfile.start("run-1", root=cache, repo=REPO)
    assert Path(cache, "run-1.json").is_file(), names_in(cache)


@pytest.mark.parametrize("bad", ["../escape", "a/b", "", ".", "..", ".hidden"])
def test_a_run_id_that_would_leave_the_cache_dir_is_refused(cache, bad):
    with pytest.raises(runfile.RunFileError):
        runfile.start(bad, root=cache, repo=REPO)
    assert names_in(cache) == [], names_in(cache)


def test_loading_a_run_that_was_never_started_names_the_path(cache):
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-nope", root=cache)
    assert "run-nope.json" in str(exc.value), exc.value


def test_a_write_that_dies_before_it_finishes_leaves_the_old_run_intact(
    cache, monkeypatch
):
    root = cache
    runfile.start("run-1", root=root, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=root)
    before = Path(runfile.path("run-1", root=root)).read_text()

    def power_cut(*a, **k):
        raise OSError("power cut")

    monkeypatch.setattr(os, "replace", power_cut)
    with pytest.raises(runfile.RunFileError):
        runfile.land("run-1", 901, SHA_A, root=root)
    monkeypatch.undo()

    assert Path(runfile.path("run-1", root=root)).read_text() == before
    assert runs_in(root) == ["run-1.json"], names_in(root)
    assert not [n for n in names_in(root) if ".tmp" in n], names_in(root)


def test_the_default_home_is_the_cache_dir_that_survives_a_wsl_restart(monkeypatch):
    monkeypatch.delenv("SPEC_RUN_CACHE_DIR", raising=False)
    got = runfile.path("run-1", root=None)
    assert got == str(Path("~/.cache/spec-run/run-1.json").expanduser()), got


def test_a_cache_dir_under_a_file_is_a_refusal_not_a_traceback(cache):
    with Path(cache, "afile").open("w") as fh:
        fh.write("not a directory")
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.start("run-1", root=str(Path(cache, "afile", "sub")), repo=REPO)
    assert "run-1.json" in str(exc.value), exc.value


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_a_cache_dir_under_a_read_only_parent_is_a_refusal(cache):
    closed = str(Path(cache, "closed"))
    Path(closed).mkdir(0o500)
    with pytest.raises(runfile.RunFileError):
        runfile.start("run-1", root=str(Path(closed, "sub")), repo=REPO)


def test_a_cache_dir_that_cannot_be_read_still_records_the_write(cache):
    Path(cache).chmod(0o300)
    try:
        runfile.start("run-1", root=cache, repo=REPO)
    finally:
        Path(cache).chmod(0o700)
    assert runfile.load("run-1", root=cache)["run_id"] == "run-1"


def test_the_cli_expands_a_tilde_in_the_cache_dir_override(tmp_path):
    root = tmp_path / "cwd"
    home = root / "home"
    home.mkdir(parents=True)
    got = subprocess.run(
        [sys.executable, RUNFILE, "start", "--repo", REPO, "run-1"],
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(home), "SPEC_RUN_CACHE_DIR": "~/cachedir"},
        cwd=root,
    )
    assert got.returncode == 0, got.stderr
    assert Path(home, "cachedir", "run-1.json").is_file(), sorted(names_in(root))
    assert "~" not in names_in(root), names_in(root)


def test_two_concurrent_writers_do_not_lose_an_update(cache, cli):
    cli("start", "--repo", REPO, "run-1")
    env = {
        **os.environ,
        "SPEC_RUN_CACHE_DIR": cache,
        "SPEC_RUN_RUNFILE_DELAY_MS": "400",
    }
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                RUNFILE,
                "clump",
                "run-1",
                "--tickets",
                str(n),
                "--workspace",
                f"/w/{n}",
                "--agent",
                f"agent-{n}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for n in (901, 902, 903)
    ]
    for proc in procs:
        _out, err = proc.communicate(timeout=60)
        assert proc.returncode == 0, err

    got = runfile.load("run-1", root=cache)["clumps"]
    assert [c["tickets"][0] for c in got] == [901, 902, 903], got


def test_a_lock_someone_else_holds_times_out_as_a_refusal(cache, cli):
    cli("start", "--repo", REPO, "run-1")
    lock = runfile.path("run-1", root=cache) + ".lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        # Bounded: a waiter that never gives up would otherwise hang the suite
        # instead of failing it, which is how this guard regresses unseen.
        got = subprocess.run(
            [
                sys.executable,
                RUNFILE,
                "clump",
                "run-1",
                "--tickets",
                "901",
                "--workspace",
                "/w/a",
                "--agent",
                "agent-a",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            env={
                **os.environ,
                "SPEC_RUN_CACHE_DIR": cache,
                "SPEC_RUN_RUNFILE_LOCK_TIMEOUT": "1",
            },
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the writer never gave up waiting for the lock")
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert got.returncode == 1, got
    assert "lock" in got.stderr, got.stderr
    assert "Traceback" not in got.stderr, got.stderr
    assert runfile.load("run-1", root=cache)["clumps"] == []


@pytest.mark.parametrize(
    "name, value",
    [
        ("SPEC_RUN_RUNFILE_LOCK_TIMEOUT", "30s"),
        ("SPEC_RUN_RUNFILE_LOCK_TIMEOUT", "inf"),
        ("SPEC_RUN_RUNFILE_LOCK_TIMEOUT", "nan"),
        ("SPEC_RUN_RUNFILE_LOCK_TIMEOUT", "-5"),
        ("SPEC_RUN_RUNFILE_DELAY_MS", "abc"),
        ("SPEC_RUN_RUNFILE_DELAY_MS", "-1"),
        ("SPEC_RUN_RUNFILE_DELAY_MS", "nan"),
    ],
)
def test_a_malformed_environment_value_is_a_refusal_not_a_traceback(
    cache, cli, name, value
):
    cli("start", "--repo", REPO, "run-1")
    got = subprocess.run(
        [
            sys.executable,
            RUNFILE,
            "clump",
            "run-1",
            "--tickets",
            "901",
            "--workspace",
            "/w/a",
            "--agent",
            "agent-a",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "SPEC_RUN_CACHE_DIR": cache, name: value},
    )
    assert got.returncode == 1, (name, value, got.stdout, got.stderr)
    assert "Traceback" not in got.stderr, got.stderr
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr
    assert name in got.stderr, got.stderr
    assert runfile.load("run-1", root=cache)["clumps"] == []


def test_an_empty_environment_value_reads_as_unset(cache):
    got = subprocess.run(
        [sys.executable, RUNFILE, "start", "--repo", REPO, "run-1"],
        capture_output=True,
        text=True,
        timeout=30,
        env={
            **os.environ,
            "SPEC_RUN_CACHE_DIR": cache,
            "SPEC_RUN_RUNFILE_LOCK_TIMEOUT": "",
            "SPEC_RUN_RUNFILE_DELAY_MS": "",
        },
    )
    assert got.returncode == 0, got.stderr
    assert runfile.load("run-1", root=cache)["run_id"] == "run-1"


def test_run_files_parses_each_run_file_once_and_still_checks_its_name(
    cache, monkeypatch
):
    # `run_files` parses each file once and no longer calls `load`; it must still
    # make the filename check `path()` does.
    import json as json_module

    import run_store

    runfile.start("run-1", root=cache, repo=REPO)
    Path(cache, "bad name.json").write_text(Path(cache, "run-1.json").read_text())
    parsed = []
    real_loads, real_load = json_module.loads, json_module.load
    monkeypatch.setattr(
        json_module, "loads", lambda *a, **k: (parsed.append(1), real_loads(*a, **k))[1]
    )
    monkeypatch.setattr(
        json_module, "load", lambda *a, **k: (parsed.append(1), real_load(*a, **k))[1]
    )
    got = list(run_store.run_files(cache))
    assert len(parsed) == 2, parsed
    by_name = {file.name: (run, error) for file, run, error in got}
    assert by_name["run-1.json"][1] is None
    assert by_name["run-1.json"][0]["run_id"] == "run-1"
    assert by_name["bad name.json"][0] is None
    assert "not a run id" in str(by_name["bad name.json"][1])


def test_clumps_of_lists_every_clump_an_agent_holds_and_raises_only_when_it_holds_none(
    cache,
):
    runfile.start("run-1", root=cache, repo=REPO)
    runfile.start("run-2", root=cache, repo=REPO)
    runfile.clump("run-1", [351], "/w/351", "a1", cache)
    runfile.clump("run-1", [352], "/w/352", "a2", cache)
    runfile.clump("run-2", [353], "/w/353", "a1", cache)
    Path(cache, "broken.json").write_text("{")
    got = runfile.clumps_of("a1", cache)  # the unread file is no reason to refuse
    assert sorted((run["run_id"], c["tickets"]) for run, c in got) == [
        ("run-1", [351]),
        ("run-2", [353]),
    ]
    with pytest.raises(runfile.RunFileError, match=r"broken\.json"):
        runfile.clumps_of("nobody", cache)
    Path(cache, "broken.json").unlink()
    assert runfile.clumps_of("nobody", cache) == []
