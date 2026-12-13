"""Tests for the sweep driver: sweep."""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import audits_data
import procs
import records
import sweep
from driver_testlib import (
    DRIVER,
    _git_init_tracking,
    _init_git_repo,
    _mkdirs,
    _sweep_with_fake_claude,
)


def _inflight_counts(inflight):
    """What each fake `claude` saw in flight when it started."""
    return [int(n) for n in Path(inflight, "counts").read_text().split()]


def test_sweep_runs_at_most_sweep_jobs_audits_at_once(tmp_path):
    """With SWEEP_JOBS=2 and five audits, no audit starts with more than
    two in flight and some overlap; SWEEP_JOBS=1 never overlaps."""
    only = "dead-code,duplication,test-audit,comment-audit,error-handling"
    for jobs, overlaps in (("2", True), ("1", False)):
        (tmp_path / jobs).mkdir()
        tmp, cache_dir, bin_dir, inflight = _mkdirs(
            tmp_path / jobs, "tmp", "cache_dir", "bin_dir", "inflight"
        )
        _sweep_with_fake_claude(
            tmp,
            cache_dir,
            bin_dir,
            only,
            SWEEP_JOBS=jobs,
            FAKE_CLAUDE_INFLIGHT=inflight,
        )
        counts = _inflight_counts(inflight)
        assert len(counts) == 5, counts
        assert max(counts) <= int(jobs), (jobs, counts)
        assert (max(counts) >= 2) is overlaps, (jobs, counts)


def test_sweep_jobs_defaults_to_four(tmp_path):
    only = "dead-code,duplication,test-audit,comment-audit,error-handling,type-tightness,domain-drift,docstring-coverage"
    tmp, cache_dir, bin_dir, inflight = _mkdirs(
        tmp_path, "tmp", "cache_dir", "bin_dir", "inflight"
    )
    _sweep_with_fake_claude(
        tmp, cache_dir, bin_dir, only, FAKE_CLAUDE_INFLIGHT=inflight
    )
    counts = _inflight_counts(inflight)
    assert len(counts) == 8, counts
    assert 2 <= max(counts) <= 4, counts


def test_sweep_jobs_must_be_a_positive_integer(tmp_path):
    for bad in ("0", "many", "-1"):
        (tmp_path / bad).mkdir()
        tmp, cache_dir, bin_dir = _mkdirs(tmp_path / bad, "tmp", "cache_dir", "bin_dir")
        r = _sweep_with_fake_claude(
            tmp, cache_dir, bin_dir, "dead-code", SWEEP_JOBS=bad
        )
        assert (
            r.returncode == 2 and "SWEEP_JOBS must be a positive integer" in r.stderr
        ), r.stdout + r.stderr
        assert "smoke test" not in r.stdout
        assert not Path(tmp, "out").exists(), (
            "a bad value must stop before the run dir exists"
        )


def test_audit_claude_gets_the_unlimited_bg_wait_ceiling(tmp_path):
    """`claude -p` kills itself after 600 s of background tasks unless the
    ceiling variable is 0; the audit's own log records what it
    received."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    r = _sweep_with_fake_claude(tmp, cache_dir, bin_dir, "dead-code")
    assert r.returncode == 0, r.stdout + r.stderr
    log = Path(tmp, "out", "logs", "dead-code.log").read_text()
    assert "ceiling=0" in log, log


def test_audit_exiting_nonzero_fails_the_sweep_even_with_a_manifest(tmp_path):
    """A nonzero `claude` exit is a failure line and a nonzero sweep exit,
    never `done`, whatever is on disk."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    r = _sweep_with_fake_claude(
        tmp, cache_dir, bin_dir, "dead-code", FAKE_CLAUDE_EXIT_DEAD_CODE="3"
    )
    assert r.returncode != 0, r.stdout + r.stderr
    assert "[dead-code] FAILED: exit 3" in r.stdout, r.stdout
    assert "[dead-code] done" not in r.stdout, r.stdout
    assert "smoke test passed" not in r.stdout, (
        "a failed smoke audit must not be announced as passed"
    )
    assert Path(tmp, "out", "collection", "index.html").is_file(), (
        "the index is still built"
    )


def test_manifest_naming_a_missing_report_fails_the_sweep(tmp_path):
    """Success in `run_one` is what `collect_from_manifest` means — the
    manifest's report file exists. The console and exit code must agree
    with the index's failure row."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    r = _sweep_with_fake_claude(
        tmp, cache_dir, bin_dir, "dead-code", FAKE_CLAUDE_MISSING_REPORT="1"
    )
    assert r.returncode != 0, r.stdout + r.stderr
    assert "[dead-code] FAILED: manifest names a missing report:" in r.stdout, r.stdout
    assert "[dead-code] done" not in r.stdout, r.stdout


def test_stale_manifest_from_an_earlier_run_does_not_count_as_success(tmp_path):
    """`--out` accumulates, so a rerun into the same dir (the issue's own
    recovery command) finds the last run's manifest. An audit that writes
    nothing this time must still fail, not inherit the old manifest."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    _git_init_tracking(
        tmp
    )  # out/ later holds untracked .js assets, which must not make the repo read as JavaScript
    first = _sweep_with_fake_claude(tmp, cache_dir, bin_dir, "dead-code")
    assert first.returncode == 0, first.stdout + first.stderr
    assert Path(tmp, "out", "manifests", "dead-code", "manifest.json").is_file(), (
        "fixture setup: run 1 leaves a manifest"
    )
    again = _sweep_with_fake_claude(
        tmp,
        cache_dir,
        bin_dir,
        "dead-code",
        extra_args=("--force",),
        FAKE_CLAUDE_NOOP="1",
    )
    assert again.returncode != 0, again.stdout + again.stderr
    assert "[dead-code] FAILED: no manifest" in again.stdout, again.stdout


def test_mutation_run_dir_prunes_old_runs_and_makes_worktrees(tmp_path):
    """Mutation mode resolves its run folder through the same `RunDir` as
    the sweep, so it inherits the 3-day prune of old `run-*` dirs that it
    used to skip. No `claude` is needed: naming the module skips the prepass,
    and a module with no env manifest fails setup before any audit runs."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    base = str(Path(cache_dir, "all-audits"))
    stale = str(Path(base, "run-20200101-000000"))
    Path(stale).mkdir(parents=True)
    os.utime(stale, (0, 0))

    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--modules",
            "solver.py",
        ],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "XDG_CACHE_HOME": cache_dir,
            "AUDITS_NO_OPEN": "1",
            "AUDITS_NO_SYNTH": "1",
        },
    )
    # A setup failure is a failed module, so the run exits nonzero.
    assert r.returncode != 0, r.stdout + r.stderr
    assert "[mutation:solver.py] FAILED: no recognized env manifest" in r.stdout, (
        r.stdout
    )
    # The failure line points at a log; that log exists and says why (#1730 C7).
    log = re.search(r"FAILED: .* — see (\S+)", r.stdout).group(1)
    assert (
        Path(log).is_file() and "no recognized env manifest" in Path(log).read_text()
    ), log
    assert not Path(stale).exists(), "mutation mode must prune run dirs past the TTL"

    runs = [p.name for p in Path(base).iterdir() if p.name.startswith("run-")]
    assert len(runs) == 1, runs
    run_dir = str(Path(base, runs[0]))
    for sub in ("logs", "collection", "manifests", "worktrees"):
        assert Path(run_dir, sub).is_dir(), sub
    assert not any(Path(run_dir, "worktrees").iterdir()), (
        "the worktree must be cleaned up on the setup-failure path"
    )
    # The setup-failure page links ../assets/, so mutation mode delivers
    # the shell's assets into the collection like the sweep does.
    failure_page = Path(run_dir, "collection", "solver.py", "report.html").read_text()
    assert "../assets/base/base.css" in failure_page
    assert Path(run_dir, "collection", "assets", "base", "base.css").is_file()


def test_plan_reuses_the_cached_report_and_runs_the_rest(tmp_path):
    """The plan step decides alone — cache in, lists out. No audit process
    is spawned, so it needs a tmp dir and no fake `claude`."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    report_dir = str(Path(cache_dir, "domain-drift-report"))
    Path(report_dir).mkdir(parents=True)
    records.update_cache(repo, "domain-drift", report_dir, base=cache_dir)

    plan = sweep.plan_sweep(
        repo, ["domain-drift", "dead-code"], force=False, base=cache_dir
    )
    assert plan.to_run == ["dead-code"], plan
    assert plan.reused == {"domain-drift": report_dir}, plan
    assert plan.skip_note["domain-drift"].startswith("unchanged since"), plan

    forced = sweep.plan_sweep(
        repo, ["domain-drift", "dead-code"], force=True, base=cache_dir
    )
    assert forced.to_run == ["domain-drift", "dead-code"], forced
    assert forced.reused == {} and forced.skip_note == {}, forced


def test_domain_drift_is_gated_on_the_glossary_file():
    assert "GLOSSARY.md" in audits_data.GATED["domain-drift"], audits_data.GATED[
        "domain-drift"
    ]
    assert "CONTEXT.md" not in audits_data.GATED["domain-drift"], audits_data.GATED[
        "domain-drift"
    ]


def test_ci_downloads_is_planned_only_for_a_repo_with_a_github_folder(tmp_path):
    """A repo with no `.github/` has no CI step to read, so ci-downloads is
    reported not applicable there, never run to a clean "nothing" (#2053)."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    subprocess.run(
        ["git", "-C", repo, "init", "-q"], check=True, env=procs.scrubbed_env()
    )
    plan = sweep.plan_sweep(repo, ["ci-downloads"], force=False, base=cache_dir)
    assert plan.to_run == ["ci-downloads"]
    assert plan.not_applicable == {"ci-downloads": "no .github/"}

    Path(repo, ".github").mkdir()
    plan = sweep.plan_sweep(repo, ["ci-downloads"], force=False, base=cache_dir)
    assert plan.not_applicable == {}
