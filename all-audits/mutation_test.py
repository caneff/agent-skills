"""Tests for the sweep driver: mutation."""

import contextlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import mutation
import procs
from driver_testlib import (  # noqa: F401
    DRIVER,
    _fake_tools_env,
    _init_git_repo,
    _leaked_git_env,
    _mkdirs,
    _mutation_no_modules,
    _mutation_repo,
    _mutation_with_fake_claude,
    _repo_with_env_manifest,
    _run_index,
    _sandboxed_home,
    _seed_run_dir,
    _sweep_with_fake_claude,
)


def test_mutation_worktree_add_ignores_leaked_git_dir(tmp_path):
    """The mutation worktree is the one git call that bypasses _run —
    under a leaked GIT_DIR it registered its worktree in the caller's repo
    instead of the audited one."""
    victim, repo, tmp = _mkdirs(tmp_path, "victim", "repo", "tmp")
    # the victim has no commit, so a `worktree add HEAD` aimed at it by a
    # leak fails outright while the same call on `repo` succeeds
    clean_env = procs.scrubbed_env()
    subprocess.run(["git", "init", "-q", victim], check=True, env=clean_env)
    _init_git_repo(repo)
    run = _seed_run_dir(tmp, worktrees=True)
    with _leaked_git_env(victim):
        mutation._run_mutation_module(
            repo, "solver.py", run
        )  # no env manifest: setup-failure, then cleanup

    report = Path(run.collection, "solver.py", "report.html").read_text()
    assert "git worktree add failed" not in report, (
        "a leaked GIT_DIR must not aim `git worktree add` at another repo"
    )
    assert "no recognized env manifest" in report, report
    assert not any(Path(run.worktrees).iterdir()), (
        "the worktree must still be cleaned up"
    )


def test_crashed_no_tests_probe_renders_could_not_determine_not_zero(tmp_path):
    """A no-tests probe that crashes or returns garbage must render as
    "could not determine" in the sub-index and the main-index verdict —
    never as a silent zero, which would read as a clean 0%-no-tests repo."""
    tmp = str(tmp_path)
    d = str(Path(tmp, "collection", "solver.py"))
    Path(d).mkdir(parents=True)
    Path(d, "report.html").write_text("<html>x</html>")
    row = {
        "bucket": "rewrite",
        "file": "solver.py",
        "line": 1,
        "category": "surviving-mutant",
        "summary": "s",
        "failure": "",
        "extra": {
            "mutant": "x",
            "killed": False,
            "survived": True,
            "killed_count": 1,
            "survived_count": 0,
            "no_coverage_count": 0,
        },
    }
    Path(d, "findings.jsonl").write_text(json.dumps(row) + "\n")
    # The crash shape mutation.mutation_mode writes instead of a silent
    # {"no_tests": [], "total": 0}.
    Path(tmp, "collection", "mutation-no-tests.json").write_text(
        json.dumps({"error": "no-tests probe crashed or returned unparseable output"})
    )

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index_text = Path(tmp, "collection", "index.html").read_text()
    assert "could not be determined" in index_text
    assert "0 with no tests" not in index_text

    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "could not be determined" in sub


def test_mutation_audit_that_succeeds_prints_done_and_exits_zero(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    r = _mutation_with_fake_claude(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[mutation:solver.py] done" in r.stdout, r.stdout
    log = Path(tmp, "out", "logs", "mutation-solver.py.log").read_text()
    assert "ceiling=0" in log, (
        log
    )  # the mutation audit gets claude_env's wait ceiling too


def test_mutation_audit_exiting_nonzero_fails_the_run_even_with_a_manifest(tmp_path):
    """The sweep's nonzero-exit rule in mutation mode: a nonzero `claude`
    exit is a failure line and a nonzero exit, never `done`."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    r = _mutation_with_fake_claude(
        repo, tmp, str(Path(tmp, "out")), FAKE_CLAUDE_EXIT_MUTATION="3"
    )
    assert r.returncode != 0, r.stdout + r.stderr
    assert "[mutation:solver.py] FAILED: exit 3" in r.stdout, r.stdout
    assert "[mutation:solver.py] done" not in r.stdout, r.stdout


def test_mutation_stale_manifest_from_an_earlier_run_does_not_count_as_success(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    out = str(Path(tmp, "out"))
    first = _mutation_with_fake_claude(repo, tmp, out)
    assert first.returncode == 0, first.stdout + first.stderr
    again = _mutation_with_fake_claude(repo, tmp, out, FAKE_CLAUDE_NOOP="1")
    assert again.returncode != 0, again.stdout + again.stderr
    assert "[mutation:solver.py] FAILED: no manifest" in again.stdout, again.stdout


def test_every_claude_launch_runs_in_auto_permission_mode(tmp_path):
    """#2338: the audit, the synthesis pass, the mutation prepass and the
    mutation audit all launch with `--permission-mode auto`, never a
    permission-skipping flag."""
    swept, cache_dir, bin_dir, repo, tools = _mkdirs(
        tmp_path, "swept", "cache_dir", "bin_dir", "repo", "tools"
    )
    flags = Path(tmp_path, "flags")
    r = _sweep_with_fake_claude(
        swept,
        cache_dir,
        bin_dir,
        "dead-code",
        AUDITS_NO_SYNTH="0",
        FAKE_CLAUDE_FLAGS=str(flags),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    _mutation_repo(repo, ["m.py"])
    r = _mutation_no_modules(
        repo,
        tools,
        AUDITS_NO_SYNTH="0",
        FAKE_CLAUDE_PREPASS="m.py",
        FAKE_CLAUDE_FLAGS=str(flags),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert flags.read_text().splitlines() == ["-p --permission-mode auto"] * 4


def _js_mutation(tmp_path, tracked=(), npm_exit=0):
    """Mutation mode over `solver.mjs` in a repo with no Python manifest, fake
    claude on PATH, a `uv` that fails and an `npm` that records its arguments
    and cwd. Returns (run, the npm calls, the module's log)."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _init_git_repo(repo)
    env = procs.scrubbed_env()
    for name in ("solver.mjs", "solver.test.mjs", *tracked):
        Path(repo, name).parent.mkdir(parents=True, exist_ok=True)
        Path(repo, name).write_text("{}\n")
    subprocess.run(["git", "-C", repo, "add", "-f", "."], check=True, env=env)
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "js"], check=True, env=env)
    run_env = _fake_tools_env(tmp)
    calls = Path(tmp, "npm-calls")
    for tool, body in (
        ("uv", "exit 1"),
        ("npm", f'echo "$* in $PWD" >>"{calls}"\necho npm-output\nexit {npm_exit}'),
    ):
        Path(tmp, tool).write_text(f"#!/bin/sh\n{body}\n")
        Path(tmp, tool).chmod(0o755)
    out = str(Path(tmp, "out"))
    r = subprocess.run(
        [
            *(sys.executable, str(DRIVER), "mutation", repo),
            *("--modules", "solver.mjs", "--out", out),
        ],
        capture_output=True,
        text=True,
        env=run_env,
    )
    log = Path(out, "logs", "mutation-solver.mjs.log").read_text()
    return r, calls.read_text().splitlines() if calls.exists() else [], log


def test_mutation_js_module_with_no_python_manifest_runs_its_audit(tmp_path):
    """#2208: the uv env step is for a `.py` target only."""
    r, npm_calls, log = _js_mutation(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[mutation:solver.mjs] done" in r.stdout, r.stdout
    assert "prompt=/mutation-audit solver.mjs" in log, log
    assert npm_calls == [], "no package-lock.json: nothing to install"
    assert "no npm ci: no package-lock.json" in log, log


def test_mutation_js_module_with_a_lockfile_runs_npm_ci_in_its_worktree(tmp_path):
    r, npm_calls, log = _js_mutation(tmp_path, tracked=("package-lock.json",))
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(npm_calls) == 1, npm_calls
    assert re.fullmatch(r"ci in .*/worktrees/solver\.mjs", npm_calls[0]), npm_calls
    assert re.search(r"npm-output\n(.|\n)*prompt=/mutation-audit solver\.mjs", log), (
        f"the audit's output must follow the install's in the same log: {log}"
    )


def test_mutation_js_module_with_node_modules_skips_npm_ci(tmp_path):
    r, npm_calls, log = _js_mutation(
        tmp_path, tracked=("package-lock.json", "node_modules/dep/index.js")
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert npm_calls == [], npm_calls
    assert "no npm ci: node_modules is already there" in log, log


def test_mutation_js_module_whose_npm_ci_fails_is_failed_and_not_audited(tmp_path):
    r, _, log = _js_mutation(tmp_path, tracked=("package-lock.json",), npm_exit=1)
    assert r.returncode != 0, r.stdout + r.stderr
    assert "[mutation:solver.mjs] FAILED: npm ci failed" in r.stdout, r.stdout
    assert "prompt=" not in log, log


def test_mutation_worktree_is_removed_even_when_the_failure_report_raises(tmp_path):
    """Worktree cleanup is one try/finally per worktree. Before it, an
    exception between `git worktree add` and the explicit cleanup call left
    the worktree registered and on disk; here the failure-report write is made
    to fail (a regular file where the collection should be) and the worktree must still be gone."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _init_git_repo(repo)
    run = _seed_run_dir(tmp, worktrees=True)
    # The module has no env manifest, so the driver writes a setup-failure report
    # into the collection. A regular file in its place makes that write fail for
    # root too, where a chmod would be ignored.
    shutil.rmtree(run.collection)
    Path(run.collection).write_text("")
    with contextlib.suppress(OSError):
        mutation._run_mutation_module(repo, "solver.py", run)
    assert not any(Path(run.worktrees).iterdir()), (
        "the worktree must be removed on every exit path"
    )
