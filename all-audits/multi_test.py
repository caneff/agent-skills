"""Tests for the sweep driver: multi."""

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "common"))
import fixture_identity
from driver_testlib import (  # noqa: F401
    DRIVER,
    _bodies,
    _git_out,
    _multi,
    _multi_fixture,
    _sandboxed_home,
    _sweep_with_fake_claude,
)


def test_multi_sweeps_the_recorded_default_branch_not_main(tmp_path):
    """#2288: a repo whose default is `dev` (main is prod) is swept at origin/dev."""
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _git_out(a, "checkout", "-q", "-b", "dev")
    Path(a, "newer.py").write_text("z = 3\n")
    _git_out(a, "add", "newer.py")
    _git_out(a, "commit", "-q", "-m", "dev only")
    _git_out(a, "push", "-q", "origin", "dev")
    _git_out(a, "remote", "set-head", "origin", "dev")
    dev_sha = _git_out(a, "rev-parse", "origin/dev")
    assert dev_sha != _git_out(a, "rev-parse", "origin/main")
    r = _multi([a], env, FAKE_GH_BODIES=str(Path(tmp, "bodies.log")))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"Audited commit: {dev_sha}" in _bodies(env), _bodies(env)[:400]


def test_multi_refuses_a_repo_with_no_recorded_default_branch(tmp_path):
    """#2288: no origin/HEAD means no sweep, never an assumed `main`."""
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _git_out(a, "remote", "set-head", "origin", "--delete")
    r = _multi([a], env, FAKE_GH_BODIES=str(Path(tmp, "bodies.log")))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "alpha: failed" in r.stdout and "origin/HEAD" in r.stdout + r.stderr
    assert not Path(tmp, "data", "all-audits", "alpha").exists()


def test_multi_sweeps_two_owned_repos_in_turn_from_origin_main(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    # Local clone: dirty tree on a non-main branch must not reach the sweep.
    _git_out(a, "checkout", "-q", "-b", "wip")
    Path(a, "wip.py").write_text("y = 2\n")
    r = _multi([a, b], env, FAKE_GH_BODIES=str(Path(tmp, "bodies.log")))
    assert r.returncode == 0, r.stdout + r.stderr
    for name in ("alpha", "beta"):
        sweeps = [p.name for p in Path(tmp, "data", "all-audits", name).iterdir()]
        assert len(sweeps) == 1
        stored = str(Path(tmp, "data", "all-audits", name, sweeps[0]))
        assert Path(stored, "collection", "index.html").is_file()
        assert Path(stored, "collection", "dead-code", "report.html").is_file()
        assert f"{name}: swept" in r.stdout
    paths = [
        l.split()[1] for l in Path(env["FAKE_CLAUDE_STARTS"]).read_text().splitlines()
    ]
    assert all(p.endswith(os.sep + "checkout") and p not in (a, b) for p in paths), (
        paths
    )
    owners = ["alpha" if os.sep + "alpha-" in p else "beta" for p in paths]
    # Never overlapping: all of alpha's audits start before any of beta's.
    assert owners == sorted(owners) and set(owners) == {"alpha", "beta"}, owners
    # Each record names its repo's origin/main sha as the audited commit, and
    # alpha's wip branch tip is not it.
    bodies = _bodies(env)
    for repo in (a, b):
        assert (
            f"Audited commit: {_git_out(repo, 'rev-parse', 'origin/main')}" in bodies
        ), bodies[:400]
    for repo in (a, b):
        assert _git_out(repo, "worktree", "list").count("\n") == 0


def test_multi_refuses_a_repo_not_owned_by_caneff_before_any_claude_starts_for_it(
    tmp_path,
):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    r = _multi([a, b], env, FAKE_GH_OWNER_FOR="beta=someoneelse")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "beta: refused (owner is someoneelse, not caneff)" in r.stdout, r.stdout
    assert "alpha: swept" in r.stdout
    assert not Path(tmp, "data", "all-audits", "beta").exists()
    starts = Path(env["FAKE_CLAUDE_STARTS"]).read_text()
    assert "beta" not in starts and "alpha" in starts


def test_multi_gh_failure_refuses_the_repo(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, FAKE_GH_EXIT="1")
    assert "alpha: refused (owner check failed" in r.stdout, r.stdout + r.stderr
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()


def test_multi_sweeps_origin_main_not_a_dirty_or_other_branch_checkout(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _git_out(a, "checkout", "-q", "-b", "wip")
    Path(a, "wip.py").write_text("y = 2\n")
    _git_out(a, "add", ".")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "wip")
    Path(a, "dirty.py").write_text("z = 3\n")
    r = _multi([a], env, FAKE_GH_BODIES=str(Path(tmp, "bodies.log")))
    assert r.returncode == 0, r.stdout + r.stderr
    # The audit ran in a worktree outside the clone, at origin/main, which the
    # wip commit is not.
    prompts = list(Path(env["FAKE_CLAUDE_STARTS"]).read_text().splitlines())
    wt = prompts[0].split()[1]
    assert wt.endswith("checkout") and str(Path(wt).parent) != a
    body = _bodies(env)
    assert f"Audited commit: {_git_out(a, 'rev-parse', 'origin/main')}" in body, body[
        :400
    ]
    assert _git_out(a, "rev-parse", "wip") not in body


def test_multi_short_runs_only_the_short_set_in_each_repo(tmp_path):
    from audits_data import SHORT_SET

    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "multi",
            a,
            b,
            "--short",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    starts = [
        l.split()[0] for l in Path(env["FAKE_CLAUDE_STARTS"]).read_text().splitlines()
    ]
    assert sorted(set(starts)) == sorted("/" + n for n in SHORT_SET), (starts, r.stdout)
    assert len(starts) == 2 * len(SHORT_SET)


def test_single_repo_sweep_is_unchanged_by_multi(tmp_path):
    tmp = str(tmp_path)
    Path(tmp, "bin").mkdir()
    r = _sweep_with_fake_claude(
        tmp, str(Path(tmp, "cache")), str(Path(tmp, "bin")), "dead-code"
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "multi-repo summary" not in r.stdout
    assert Path(tmp, "out", "collection", "index.html").is_file()
    assert not Path(tmp, "data").exists()


def test_a_repo_that_cannot_be_read_does_not_stop_the_others(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([str(Path(tmp, "gone")), a], env)
    assert "gone: refused (no such directory)" in r.stdout, r.stdout + r.stderr
    assert "alpha: swept" in r.stdout and "== multi-repo summary ==" in r.stdout


def test_a_stored_sweep_with_no_record_is_deleted_after_three_days(tmp_path):
    tmp = str(tmp_path)
    root = str(Path(tmp, "data", "all-audits", "alpha"))
    old, new = (
        str(Path(root, "20200101-000000")),
        str(Path(root, "20991231-000000")),
    )
    for d in (old, new):
        Path(d, "collection").mkdir(parents=True)
    past = time.time() - 4 * 86400
    os.utime(old, (past, past))
    Path(tmp, "bin").mkdir()
    r = _sweep_with_fake_claude(
        tmp, str(Path(tmp, "cache")), str(Path(tmp, "bin")), "dead-code"
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(old).exists() and Path(new).is_dir()
