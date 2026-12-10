"""Tests for the audit sweep driver: the hermetic index test (parses the
index rather than grepping it, per the family's plain-assert pytest
convention — see crap-audit/audit_test.py), plus a cache-decision test
against a real temporary git repo, including the bad-last-run-SHA case,
which must mean RUN.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("AUDITS_NO_OPEN", "1")
# A test that lifts AUDITS_NO_OPEN must never reach the real Chrome.
os.environ["AUDITS_CHROME"] = "/nonexistent/chrome"
os.environ.setdefault("AUDITS_NO_SYNTH", "1")
import driver
import ignore_match
import mutation_run
import procs

sys.path.insert(0, str(Path(Path(__file__).absolute().parent, "../common")))
import fixture_identity

DRIVER = Path(__file__).absolute().parent / "driver.py"


@pytest.fixture(autouse=True)
def _sandboxed_home(tmp_path_factory, monkeypatch):
    """#1815: no test reads or writes the machine's stored sweeps or run
    folders. `HOME` and both XDG roots point at a tmp dir for every test, so a
    `main(argv)` that routes wrongly into a real sweep prunes and writes there,
    and a child process inherits the same sandbox through `os.environ`."""
    home = str(tmp_path_factory.mktemp("home"))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("XDG_DATA_HOME", str(Path(home, "data")))
    monkeypatch.setenv("XDG_CACHE_HOME", str(Path(home, "cache")))
    assert driver.stored_sweeps_base().startswith(home), "sandbox failed"
    return home


MODE_ENTRIES = (
    "sweep",
    "rebuild_index",
    "multi_mode",
    "multi_index_mode",
    "load_mode",
    "suggest_mode",
    "mutation_mode",
)


def _stub_every_entry(monkeypatch, handler):
    """Replace every mode entry and every `claude` spawn with
    `handler(name, args, kwargs)`, so a routing mismatch reaches the handler
    instead of doing real work (#1815)."""
    for entry in MODE_ENTRIES:
        monkeypatch.setattr(driver, entry, lambda *a, _e=entry, **k: handler(_e, a, k))
    real_run = subprocess.run

    def guarded(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "claude":
            return handler("claude", (cmd,), k)
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", guarded)


def _run_driver(*args):
    return subprocess.run(
        [sys.executable, str(DRIVER), *args],
        capture_output=True,
        text=True,
        env={**os.environ, "AUDITS_NO_OPEN": "1", "AUDITS_NO_SYNTH": "1"},
    )


def _index_repo(out):
    """A fixture repo for `index`, beside `out`: the mode's default repo is
    the cwd, this checkout, which a recomputing mutant would read whole."""
    repo = str(Path(out).absolute()).rstrip("/") + "-repo"
    Path(repo).mkdir(parents=True, exist_ok=True)
    return repo


def _run_index(out):
    return _run_driver("index", _index_repo(out), "--out", out)


def _mkdirs(base, *names):
    """Create `names` as directories under `base` and return their paths."""
    paths = [str(base / name) for name in names]
    for path in paths:
        Path(path).mkdir()
    return paths


def test_index_rerun_replaces_assets_without_nesting(tmp_path):
    tmp = str(tmp_path)
    Path(tmp, "collection", "dead-code", "assets", "base").mkdir(parents=True)
    with Path(tmp, "collection", "dead-code", "assets", "base", "base.css").open(
        "w"
    ) as f:
        f.write("body{}")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(tmp, "collection", "assets", "base", "base.css").is_file()

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(tmp, "collection", "assets", "base", "base.css").is_file()
    assert not Path(tmp, "collection", "assets", "assets").is_dir(), (
        "assets/assets nesting"
    )


def test_index_over_an_empty_collection_still_links_to_real_assets(tmp_path):
    """Assets come from pagelib.copy_assets, not hoisted out of the first
    report folder — so an index whose audits all skipped still links to
    files that exist."""
    tmp = str(tmp_path)
    Path(tmp, "collection").mkdir(parents=True)

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index = str(Path(tmp, "collection", "index.html"))
    text = Path(index).read_text()
    assert 'href="assets/base/base.css"' in text
    for linked in (
        "assets/base/base.css",
        "assets/base/base.js",
        "assets/components/callout/callout.css",
        "assets/components/table/table.css",
    ):  # vt-table-wrap's CSS
        assert Path(tmp, "collection", linked).is_file(), linked


def test_index_over_an_old_run_dir_does_not_prune_it(tmp_path):
    """`index --out <run older than the TTL>` must index that run, not
    delete it — pruning happens after `--out` is resolved and skips the
    resolved dir."""
    cache_dir = str(tmp_path)
    base = str(Path(cache_dir, "all-audits"))
    old_run = str(Path(base, "run-20200101-000000"))
    report = str(Path(old_run, "collection", "dead-code", "report.html"))
    Path(report).parent.mkdir(parents=True)
    Path(report).write_text("<html>old report</html>")
    os.utime(old_run, (0, 0))

    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "index",
            _index_repo(old_run),
            "--out",
            old_run,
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
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(report).is_file(), "the run being indexed was pruned"
    assert "dead-code" in Path(old_run, "collection", "index.html").read_text()


def test_collect_from_manifest_mutation_style(tmp_path):
    """Mutation mode finds its report the same way the sweep does —
    through a manifest, never by grepping a log for a stray .html path."""
    manifests_dir, collection, reportdir = _mkdirs(
        tmp_path, "manifests_dir", "collection", "reportdir"
    )
    report = str(Path(reportdir, "report.html"))
    with Path(report).open("w") as f:
        f.write("<html>module report</html>")
    manifest = driver.manifest_path_for(manifests_dir, "solver_py")
    Path(manifest).parent.mkdir(parents=True, exist_ok=True)
    with Path(manifest).open("w") as f:
        json.dump({"report_path": report, "count": 1, "headline": "one finding"}, f)

    reason = driver.collect_from_manifest(
        manifests_dir, "solver_py", collection, "solver_py"
    )
    assert reason is None, reason
    assert Path(collection, "solver_py", "report.html").is_file()


def test_collect_from_manifest_no_manifest_or_missing_report(tmp_path):
    manifests_dir, collection = _mkdirs(tmp_path, "manifests_dir", "collection")
    assert (
        driver.collect_from_manifest(manifests_dir, "missing", collection, "missing")
        == "no manifest"
    )

    manifest = driver.manifest_path_for(manifests_dir, "ghost")
    Path(manifest).parent.mkdir(parents=True, exist_ok=True)
    with Path(manifest).open("w") as f:
        json.dump(
            {"report_path": "/no/such/report.html", "count": 0, "headline": "x"}, f
        )
    reason = driver.collect_from_manifest(manifests_dir, "ghost", collection, "ghost")
    assert reason == "manifest names a missing report: /no/such/report.html"


def test_audit_prompt_whole_repo_override_and_ignore_file(tmp_path):
    prompt = driver.audit_prompt("dead-code", "/some/repo")
    assert prompt.startswith("/dead-code /some/repo")
    assert "ENTIRE repository" in prompt
    assert "not a git diff" in prompt
    assert "rejected" not in prompt

    tmp = str(tmp_path)
    with Path(tmp, ".audit-ignore.md").open("w") as f:
        f.write("### god object in solver.py\n- adr: docs/adr/0009-solver-shape.md\n")
    with_file = driver.audit_prompt("dead-code", tmp)
    assert "ENTIRE repository" in with_file
    assert "god object in solver.py" in with_file
    assert "0009-solver-shape.md" in with_file


def test_every_sweep_audit_prompt_points_at_the_existence_rule():
    harness = Path(driver.__file__).resolve().parent / "harness"
    rule_file = harness / "AUDIT-RUN.md"
    pointer = f"§ Whether it should exist of {rule_file}"
    without = [
        name
        for name in driver.AUDIT_NAMES
        if pointer not in driver.audit_prompt(name, "/some/repo")
    ]
    assert without == []
    assert "\n## Whether it should exist\n" in rule_file.read_text(encoding="utf-8")


def test_audit_prompt_ignore_block_names_the_new_evidence_exception(tmp_path):
    Path(tmp_path, ".audit-ignore.md").write_text("### dialog keys\n")
    prompt = driver.audit_prompt("dead-code", str(tmp_path))
    ignore_doc = Path(driver.__file__).resolve().parent / "harness" / "IGNORE-FILE.md"
    assert f"§ New evidence of {ignore_doc}" in prompt
    assert "\n## New evidence\n" in ignore_doc.read_text(encoding="utf-8")


def test_mutation_subindex_and_single_main_row(tmp_path):
    tmp = str(tmp_path)
    for name in ("dead-code", "test-audit"):
        d = str(Path(tmp, "collection", name))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text(f"<html>{name}</html>")

    for module, killed, survived, nocov in (
        ("solver.py", 8, 2, 0),
        ("oracle.py", 5, 1, 2),
    ):
        d = str(Path(tmp, "collection", module))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text("<html>report</html>")
        row = {
            "bucket": "rewrite",
            "file": module,
            "line": 1,
            "category": "surviving-mutant",
            "summary": "s",
            "failure": "",
            "extra": {
                "mutant": "x",
                "killed": False,
                "survived": True,
                "killed_count": killed,
                "survived_count": survived,
                "no_coverage_count": nocov,
            },
        }
        Path(d, "findings.jsonl").write_text(json.dumps(row) + "\n")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index_text = Path(tmp, "collection", "index.html").read_text()
    assert index_text.count("<td>mutation</td>") == 1
    assert 'href="mutation/index.html"' in index_text
    assert 'href="solver.py/report.html"' not in index_text

    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "solver.py" in sub and "oracle.py" in sub
    assert 'href="../solver.py/report.html"' in sub
    assert 'href="../oracle.py/report.html"' in sub
    assert "8/10" in sub  # solver: killed 8, total 8+2+0
    assert "5/8" in sub  # oracle: killed 5, total 5+1+2


def test_a_corrupt_mutation_log_line_shows_in_the_module_row_not_as_a_tally(tmp_path):
    tmp = str(tmp_path)
    d = str(Path(tmp, "collection", "solver.py"))
    Path(d).mkdir(parents=True)
    Path(d, "report.html").write_text("<html>x</html>")
    row = {"extra": {"killed_count": 8, "survived_count": 2, "no_coverage_count": 0}}
    Path(d, "findings.jsonl").write_text("{not json\n" + json.dumps(row) + "\n")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "CORRUPT: findings.jsonl line 1" in sub and "8/10" not in sub


def test_no_mutation_reports_no_row(tmp_path):
    tmp = str(tmp_path)
    for name in ("dead-code", "test-audit"):
        d = str(Path(tmp, "collection", name))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text("<html>x</html>")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    index_text = Path(tmp, "collection", "index.html").read_text()
    assert "<td>mutation</td>" not in index_text
    assert not Path(tmp, "collection", "mutation").exists()


def test_no_test_modules_section(tmp_path):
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
            "killed_count": 8,
            "survived_count": 2,
            "no_coverage_count": 3,
        },
    }
    Path(d, "findings.jsonl").write_text(json.dumps(row) + "\n")
    Path(tmp, "collection", "mutation-no-tests.json").write_text(
        json.dumps({"no_tests": ["widget.py", "gadget.py"], "total": 6})
    )

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index_text = Path(tmp, "collection", "index.html").read_text()
    assert "with no tests" in index_text and "2 with no tests" in index_text

    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "2 of 6 source modules have no tests" in sub
    assert "widget.py" in sub and "gadget.py" in sub
    # solver.py's row: killed/total, weak (survived) and no-coverage counts, in that order
    assert "<td>solver.py</td><td>8/13</td><td>2</td><td>3</td>" in sub


def test_index_from_manifests_missing_manifest_is_a_failure_row(tmp_path):
    """The driver reads each audit's manifest, never a transcript. A
    fixture log containing an unrelated .html path must not land in the
    index — the audit that never wrote a manifest renders as a named
    failure row instead of silently reusing a stray path from its log."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    # A stray .html path in duplication's log — must never be mistaken
    # for its report now that the driver reads manifests, not logs.
    r = _sweep_with_fake_claude(tmp, cache_dir, bin_dir, "dead-code,duplication")
    assert r.returncode != 0, (
        "an audit that wrote no manifest must fail the sweep (#1278)"
    )
    assert "[dead-code] done" in r.stdout, r.stdout
    assert "[duplication] done" not in r.stdout, (
        "no manifest must never print done (#1278)"
    )
    assert "[duplication] FAILED: no manifest" in r.stdout, r.stdout

    # duplication's fake process printed a stray .html path to its own
    # log (see fake_claude_fixture.sh) and wrote no manifest — a
    # log-grepping collector would wrongly pick that path up.
    dup_log = Path(tmp, "out", "logs", "duplication.log").read_text()
    assert "unrelated-1234" in dup_log, (
        "fixture setup: the stray path must land in duplication's own log"
    )

    index_text = Path(tmp, "out", "collection", "index.html").read_text()
    assert "dead-code/report.html" in index_text, (
        "the manifest-backed report must be linked"
    )
    assert "unrelated-1234" not in index_text, (
        "the driver must never pick up a stray path from a log"
    )
    assert "no manifest" in index_text, (
        "duplication (no manifest written) must render as a named failure"
    )


def _sweep_with_fake_claude(tmp, cache_dir, bin_dir, only, extra_args=(), **extra_env):
    here = str(Path(__file__).absolute().parent)
    for name, fixture in (
        ("claude", "fake_claude_fixture.sh"),
        ("gh", "fake_gh_fixture.sh"),
    ):
        if not os.path.lexists(
            str(Path(bin_dir, name))
        ):  # a second run reuses the same bin_dir
            Path(bin_dir, name).symlink_to(str(Path(here, fixture)))
    # The ceiling variable is dropped from the ambient env so a shell that
    # already exports it cannot make the driver's own setting look unneeded.
    ambient = {
        k: v
        for k, v in os.environ.items()
        if k not in ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "SWEEP_JOBS")
    }
    env = {
        **ambient,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "XDG_CACHE_HOME": cache_dir,
        # Never the machine's stored sweeps or its real `gh`: the sweep prunes
        # closed records.
        "XDG_DATA_HOME": str(Path(tmp, "data")),
        "AUDITS_NO_OPEN": "1",
        "AUDITS_NO_SYNTH": "1",
        **extra_env,
    }
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "sweep",
            tmp,
            "--only",
            only,
            *extra_args,
            "--out",
            str(Path(tmp, "out")),
        ],
        capture_output=True,
        text=True,
        env=env,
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


@contextlib.contextmanager
def _leaked_git_env(victim):
    """Run the body with GIT_DIR/GIT_WORK_TREE pointing at `victim`, the way a
    caller's shell (or a git hook) leaks them into the driver."""
    saved = {k: os.environ.get(k) for k in procs.GIT_REDIRECT_VARS}
    os.environ["GIT_DIR"] = str(Path(victim, ".git"))
    os.environ["GIT_WORK_TREE"] = victim
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _init_git_repo(path):
    # A caller's leaked GIT_DIR/GIT_WORK_TREE would redirect these calls at
    # that repo instead of `path` — scrub them from the child env.
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", path, "init", "-q"], check=True, env=env)
    fixture_identity.configure(path, tempfile.gettempdir(), env=env)
    Path(path, "a.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", path, "commit", "-q", "-m", "init"], check=True, env=env
    )


def test_init_git_repo_ignores_leaked_git_dir(tmp_path):
    """_init_git_repo must write only inside its own temp dir even when
    the caller's shell leaked GIT_DIR/GIT_WORK_TREE pointing at a real
    repo — regression witness for the 2026-09-07 incident, where a leaked
    GIT_DIR made `git init` on a /tmp path silently reinitialize that other
    repo instead and rewrite its .git/config."""
    victim, target = _mkdirs(tmp_path, "victim", "target")
    clean_env = driver.scrubbed_env()
    subprocess.run(["git", "init", "-q", victim], check=True, env=clean_env)
    subprocess.run(
        [
            "git",
            "-C",
            victim,
            *fixture_identity.c_args(),
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "victim",
        ],
        check=True,
        env=clean_env,
    )
    config_path = str(Path(victim, ".git", "config"))
    before = Path(config_path).read_text()
    head_before = subprocess.run(
        ["git", "-C", victim, "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        env=clean_env,
    ).stdout

    with _leaked_git_env(victim):
        _init_git_repo(target)

    after = Path(config_path).read_text()
    assert after == before, (
        "a leaked GIT_DIR must not let _init_git_repo touch another repo's config"
    )
    head_after = subprocess.run(
        ["git", "-C", victim, "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        env=clean_env,
    ).stdout
    assert head_after == head_before, (
        "a leaked GIT_DIR must not let _init_git_repo commit onto another repo (#622)"
    )
    assert Path(target, ".git").is_dir(), (
        "_init_git_repo must still create a repo in its own temp dir"
    )


def test_decide_and_head_sha_ignore_leaked_git_dir(tmp_path):
    """The driver's own git calls must read the repo they were handed.
    Under a leaked GIT_DIR pointing at a dirty repo, decide() on a clean,
    freshly-cached repo returned run=True "dirty working tree" and
    head_sha() returned the other repo's SHA."""
    victim, repo, cache_dir = _mkdirs(tmp_path, "victim", "repo", "cache_dir")
    _init_git_repo(victim)
    # a second commit, so the victim's HEAD can never coincide with the
    # audited repo's (both repos hold the same tree otherwise)
    clean_env = driver.scrubbed_env()
    subprocess.run(
        ["git", "-C", victim, "commit", "-q", "--allow-empty", "-m", "second"],
        check=True,
        env=clean_env,
    )
    Path(victim, "untracked.py").write_text("x = 2\n")  # victim reads dirty
    _init_git_repo(repo)
    sha = driver.head_sha(repo)
    report_dir = str(Path(cache_dir, "report"))
    Path(report_dir).mkdir(parents=True)
    driver.update_cache(repo, "domain-drift", report_dir, base=cache_dir)

    with _leaked_git_env(victim):
        leaked_sha = driver.head_sha(repo)
        d = driver.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)

    assert leaked_sha == sha, (
        "head_sha must read the repo it was handed, not the leaked GIT_DIR"
    )
    assert d.run is False, d
    assert d.report_dir == report_dir, d


def test_mutation_worktree_add_ignores_leaked_git_dir(tmp_path):
    """The mutation worktree is the one git call that bypasses _run —
    under a leaked GIT_DIR it registered its worktree in the caller's repo
    instead of the audited one."""
    victim, repo, tmp = _mkdirs(tmp_path, "victim", "repo", "tmp")
    # the victim has no commit, so a `worktree add HEAD` aimed at it by a
    # leak fails outright while the same call on `repo` succeeds
    clean_env = driver.scrubbed_env()
    subprocess.run(["git", "init", "-q", victim], check=True, env=clean_env)
    _init_git_repo(repo)
    run = _seed_run_dir(tmp, worktrees=True)
    with _leaked_git_env(victim):
        driver._run_mutation_module(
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


def test_cache_decision_bad_sha_forces_run(tmp_path):
    """AC: a bad/unknown last-run SHA on a real temp git repo must yield
    RUN — `git diff` against a SHA that doesn't exist can't prove the repo
    is unchanged, so it must never read as SKIP. The timestamp here is
    fresh (regression witness: an old timestamp would trip the backstop
    and pass even if the bad-SHA path itself silently read as unchanged —
    that's exactly the bug this test caught)."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    record_path = driver._record_file(repo, cache_dir)
    driver.save_record(
        record_path,
        {
            "domain-drift": {
                "last_sha": "0" * 40,  # a SHA that was never a real commit
                "timestamp": driver._dt.datetime.now(
                    driver._dt.timezone.utc
                ).isoformat(),
                "report_dir": str(Path(cache_dir, "nope")),
            }
        },
    )
    d = driver.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is True, d


def test_cache_decision_clean_recent_repo_skips(tmp_path):
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    report_dir = str(Path(cache_dir, "report"))
    Path(report_dir).mkdir(parents=True)
    driver.update_cache(repo, "domain-drift", report_dir, base=cache_dir)
    d = driver.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is False, d
    assert d.report_dir == report_dir


def test_corrupt_cache_record_forces_run(tmp_path):
    """A truncated/corrupt record file must read as "no cached run", never
    crash the sweep — matches the old bash cache.py, whose crashing
    subprocess printed nothing, failed the `= "SKIP"` check, and let the
    audit run."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    record_path = driver._record_file(repo, cache_dir)
    Path(record_path).parent.mkdir(parents=True, exist_ok=True)
    with Path(record_path).open("w") as f:
        f.write('{"domain-drift": {"last_s')  # truncated mid-write
    d = driver.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is True, d


def test_legacy_cache_entry_missing_report_dir_forces_run(tmp_path):
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    sha = driver.head_sha(repo)
    driver.save_record(
        driver._record_file(repo, cache_dir),
        {
            "domain-drift": {
                "last_sha": sha,
                "timestamp": driver._dt.datetime.now(
                    driver._dt.timezone.utc
                ).isoformat(),
                # no "report_dir" — a legacy/incomplete entry
            }
        },
    )
    d = driver.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is True, d


def test_save_record_is_atomic_a_failed_write_keeps_the_prior_record(
    tmp_path, monkeypatch
):
    path = str(Path(tmp_path, "sub", "record.json"))
    driver.save_record(path, {"a": 1})
    assert json.loads(Path(path).read_text()) == {"a": 1}

    def boom(*args, **kwargs):
        raise RuntimeError("interrupted mid-write")

    monkeypatch.setattr(driver.json, "dump", boom)
    with pytest.raises(RuntimeError):
        driver.save_record(path, {"a": 2})
    assert json.loads(Path(path).read_text()) == {"a": 1}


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
    # The crash shape driver.mutation_mode writes instead of a silent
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


def _fake_tools_env(tmp, **extra_env):
    """An env whose PATH has the fake `claude` and a succeeding `uv`; `tmp`
    holds both the cache and the fake binaries."""
    here = str(Path(__file__).absolute().parent)
    if not os.path.lexists(str(Path(tmp, "claude"))):
        Path(tmp, "claude").symlink_to(str(Path(here, "fake_claude_fixture.sh")))
        with Path(tmp, "uv").open("w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        Path(tmp, "uv").chmod(0o755)
    # The ceiling is dropped from the ambient env, as in `_sweep_with_fake_claude`.
    ambient = {
        k: v
        for k, v in os.environ.items()
        if k != "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"
    }
    return {
        **ambient,
        "PATH": f"{tmp}:{os.environ['PATH']}",
        "XDG_CACHE_HOME": tmp,
        "AUDITS_NO_OPEN": "1",
        "AUDITS_NO_SYNTH": "1",
        **extra_env,
    }


def _mutation_with_fake_claude(repo, tmp, out, **extra_env):
    """Mutation mode over `solver.py` with the fake `claude` and a `uv` that
    succeeds, so the module reaches its audit. `tmp` holds both the cache and
    the fake binaries."""
    str(Path(__file__).absolute().parent)
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--modules",
            "solver.py",
            "--out",
            out,
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp, **extra_env),
    )


def _repo_with_env_manifest(path):
    _init_git_repo(path)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", path, "commit", "-q", "-m", "env"], check=True, env=env
    )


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
    env = driver.scrubbed_env()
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


def _seed_run_dir(tmp, worktrees=False):
    run = driver.RunDir(
        root=tmp,
        logs=str(Path(tmp, "logs")),
        collection=str(Path(tmp, "collection")),
        manifests=str(Path(tmp, "manifests")),
        worktrees=str(Path(tmp, "worktrees")) if worktrees else "",
    )
    for d in (run.logs, run.collection, run.manifests, run.worktrees):
        if d:
            Path(d).mkdir(parents=True, exist_ok=True)
    return run


def test_plan_reuses_the_cached_report_and_runs_the_rest(tmp_path):
    """The plan step decides alone — cache in, lists out. No audit process
    is spawned, so it needs a tmp dir and no fake `claude`."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    report_dir = str(Path(cache_dir, "domain-drift-report"))
    Path(report_dir).mkdir(parents=True)
    driver.update_cache(repo, "domain-drift", report_dir, base=cache_dir)

    plan = driver.plan_sweep(
        repo, ["domain-drift", "dead-code"], force=False, base=cache_dir
    )
    assert plan.to_run == ["dead-code"], plan
    assert plan.reused == {"domain-drift": report_dir}, plan
    assert plan.skip_note["domain-drift"].startswith("unchanged since"), plan

    forced = driver.plan_sweep(
        repo, ["domain-drift", "dead-code"], force=True, base=cache_dir
    )
    assert forced.to_run == ["domain-drift", "dead-code"], forced
    assert forced.reused == {} and forced.skip_note == {}, forced


def test_collect_copies_both_report_kinds_and_returns_the_index(tmp_path):
    """The collect step assembles the collection from what is already on
    disk — a manifest for what ran, the cache dir for what was reused —
    and renders. Also needs only a tmp dir and no fake `claude`."""
    tmp, srcdir = _mkdirs(tmp_path, "tmp", "srcdir")
    run = _seed_run_dir(tmp)
    ran = str(Path(srcdir, "ran"))
    Path(ran).mkdir(parents=True)
    Path(ran, "report.html").write_text("<html>dead-code</html>")
    manifest = driver.manifest_path_for(run.manifests, "dead-code")
    Path(manifest).parent.mkdir(parents=True)
    Path(manifest).write_text(
        json.dumps(
            {
                "report_path": str(Path(ran, "report.html")),
                "count": 1,
                "headline": "h",
            }
        )
    )

    cached = str(Path(srcdir, "cached"))
    Path(cached).mkdir(parents=True)
    Path(cached, "report.html").write_text("<html>domain-drift</html>")

    plan = driver.Plan(
        to_run=["dead-code", "duplication"],
        reused={"domain-drift": cached},
        skip_note={"domain-drift": "unchanged since abcd1234"},
    )
    index = driver.collect(run, "/some/repo", plan, base=str(Path(tmp, "cache")))

    assert index == str(Path(run.collection, "index.html"))
    assert Path(run.collection, "dead-code", "report.html").is_file()
    assert Path(run.collection, "domain-drift", "report.html").is_file()
    text = Path(index).read_text()
    assert 'href="dead-code/report.html"' in text
    assert 'href="domain-drift/report.html"' in text
    assert "unchanged since abcd1234" in text
    assert "no manifest" in text, (
        "duplication ran and wrote no manifest — a named failure row"
    )


def _collect_one_report(tmp_path, report_html):
    """Collect one `dead-code` report through its manifest; returns the index text."""
    tmp, srcdir = _mkdirs(tmp_path, "tmp", "srcdir")
    run = _seed_run_dir(tmp)
    ran = str(Path(srcdir, "ran"))
    Path(ran).mkdir(parents=True)
    Path(ran, "report.html").write_text(report_html)
    manifest = driver.manifest_path_for(run.manifests, "dead-code")
    Path(manifest).parent.mkdir(parents=True)
    Path(manifest).write_text(
        json.dumps(
            {
                "report_path": str(Path(ran, "report.html")),
                "count": 1,
                "headline": "h",
            }
        )
    )
    index = driver.collect(
        run,
        "/some/repo",
        driver.Plan(to_run=["dead-code"]),
        base=str(Path(tmp, "cache")),
    )
    assert Path(run.collection, "dead-code", "report.html").is_file(), "still collected"
    return Path(index).read_text()


MERMAID_REPORT = '<html><div class="vt-mermaid">flowchart LR\n A --> B</div></html>'


def test_a_report_with_a_broken_mermaid_block_shows_the_failure_in_the_index(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        driver.pagelib, "check_mermaid", lambda path: {"total": 3, "failed": [1]}
    )
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert "DIAGRAM CHECK FAILED" in text and "block 2 of 3" in text


def test_a_report_with_no_mermaid_blocks_shows_no_diagram_status(tmp_path, monkeypatch):
    monkeypatch.setattr(
        driver.pagelib, "check_mermaid", lambda path: {"total": 0, "failed": []}
    )
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert "DIAGRAM CHECK" not in text.upper() and "diagram check" not in text
    # A page with no `vt-mermaid` text is never even rendered.
    monkeypatch.setattr(
        driver.pagelib,
        "check_mermaid",
        lambda path: pytest.fail("rendered a diagram-free report"),
    )
    (tmp_path / "b").mkdir()
    assert (
        "DIAGRAM CHECK"
        not in _collect_one_report(tmp_path / "b", "<html>dead-code</html>").upper()
    )


def test_a_clean_mermaid_report_shows_no_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        driver.pagelib, "check_mermaid", lambda path: {"total": 2, "failed": []}
    )
    assert "FAILED" not in _collect_one_report(tmp_path, MERMAID_REPORT)


def test_a_diagram_check_that_cannot_run_is_could_not_run_never_a_pass(
    tmp_path, monkeypatch
):
    def boom(path):
        raise RuntimeError("shot-scraper is not installed")

    monkeypatch.setattr(driver.pagelib, "check_mermaid", boom)
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert (
        "diagram check could not run" in text
        and "shot-scraper is not installed" in text
    )


def test_a_hung_renderer_is_could_not_run_and_the_report_is_still_collected(
    tmp_path, monkeypatch
):
    def hang(path):
        raise subprocess.TimeoutExpired("shot-scraper", 80)

    monkeypatch.setattr(driver.pagelib, "check_mermaid", hang)
    assert "diagram check could not run" in _collect_one_report(
        tmp_path, MERMAID_REPORT
    )


def test_the_could_not_run_reason_is_html_escaped_in_the_index(tmp_path, monkeypatch):
    def boom(path):
        raise RuntimeError("shot-scraper failed (1): <script>x</script>")

    monkeypatch.setattr(driver.pagelib, "check_mermaid", boom)
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert "&lt;script&gt;x&lt;/script&gt;" in text and "<script>x</script>" not in text


def test_index_only_rebuild_spawns_nothing_and_needs_no_run_branch(tmp_path):
    """`index --out DIR` calls the collect step over an existing
    collection. Nothing is spawned — the PATH here holds no `claude` and no
    `git` — and no logs/ or manifests/ content is read."""
    tmp, empty_bin = _mkdirs(tmp_path, "tmp", "empty_bin")
    d = str(Path(tmp, "collection", "dead-code"))
    Path(d).mkdir(parents=True)
    Path(d, "report.html").write_text("<html>x</html>")

    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "index",
            _index_repo(tmp),
            "--out",
            tmp,
        ],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": empty_bin,
            "AUDITS_NO_OPEN": "1",
            "AUDITS_NO_SYNTH": "1",
        },
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        'href="dead-code/report.html"'
        in Path(tmp, "collection", "index.html").read_text()
    )
    assert not any(Path(tmp, "manifests").iterdir())
    assert not any(Path(tmp, "logs").iterdir())


def _main_exit(argv, capsys):
    """`driver.main` on `argv`, which must exit through argparse: (code, stdout, stderr)."""
    with pytest.raises(SystemExit) as e:
        driver.main(["driver.py", *argv])
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


MODE_FLAGS = {
    "sweep": ("--out", "--only", "--short", "--force"),
    "index": ("--out",),
    "multi": ("--out", "--only", "--short", "--force"),
    "multi-index": (),
    "load": (),
    "suggest": ("--roots",),
    "mutation": ("--out", "--modules", "--all"),
}
EVERY_FLAG = sorted({f for flags in MODE_FLAGS.values() for f in flags})


def test_top_level_help_prints_the_docstring_and_names_every_mode(capsys, monkeypatch):
    """The module docstring is the help text, so the reference has one
    home, and the modes are subcommands it lists."""
    _stub_every_entry(
        monkeypatch, lambda name, a, k: pytest.fail(f"{name} ran on --help")
    )
    code, out, _ = _main_exit(["--help"], capsys)
    assert code == 0 and out.startswith("usage:"), out
    assert driver.__doc__.splitlines()[0] in out and "SWEEP_JOBS" in out
    for mode in MODE_FLAGS:
        assert mode in out, mode


@pytest.mark.parametrize("mode", sorted(MODE_FLAGS))
def test_each_mode_help_lists_its_own_flags_and_no_other(mode, capsys, monkeypatch):
    """#1747: a mode's `--help` names exactly the flags it takes."""
    _stub_every_entry(
        monkeypatch, lambda name, a, k: pytest.fail(f"{name} ran on {mode} --help")
    )
    code, out, _ = _main_exit([mode, "--help"], capsys)
    assert code == 0, out
    for flag in EVERY_FLAG:
        assert (re.search(rf"(?<![\w-]){flag}(?![\w-])", out) is not None) == (
            flag in MODE_FLAGS[mode]
        ), (mode, flag, out)


@pytest.mark.parametrize(
    "argv, refusal",
    [
        ([], "required"),
        (["--nope"], "required: MODE"),
        (["nope"], "invalid choice"),
        (["load", "42", "--force"], "unrecognized arguments: --force"),
        (["load", "42", "--only", "dead-code"], "unrecognized arguments: --only"),
        (["suggest", "--short"], "unrecognized arguments: --short"),
        (
            ["multi-index", "20990101-000000", "--force"],
            "unrecognized arguments: --force",
        ),
        (
            ["multi-index", "20990101-000000", "--roots", "/x"],
            "unrecognized arguments: --roots",
        ),
        (
            ["index", "--out", "/x", "--only", "dead-code"],
            "unrecognized arguments: --only",
        ),
        (["index"], "--out"),
        (["sweep", "--roots", "/x"], "unrecognized arguments: --roots"),
        (["sweep", "--modules", "a.py"], "unrecognized arguments: --modules"),
        (["multi", "a", "--all"], "unrecognized arguments: --all"),
        (["multi"], "REPO"),
        (["mutation", "--all", "--modules", "a.py"], "not allowed with"),
        (["mutation", "--only", "dead-code"], "unrecognized arguments: --only"),
        (["mutation", "--modules", ""], "names no module"),
        (["mutation", "--modules", " , "], "names no module"),
        (["load", "x"], "invalid int value"),
    ],
)
def test_each_mode_refuses_a_flag_it_does_not_take_through_argparse(
    argv, refusal, capsys, monkeypatch
):
    """#1747: argparse, not a hand-written exclusion chain, refuses the flag,
    exit 2, before any mode starts. Every mode entry is replaced with one that
    fails the test, so a refusal that came late cannot pass."""
    _stub_every_entry(
        monkeypatch, lambda name, a, k: pytest.fail(f"{name} ran on {argv}")
    )
    code, _, err = _main_exit(argv, capsys)
    assert code == 2 and refusal in err, err


@pytest.mark.parametrize(
    "argv, entry, call",
    [
        (
            ["sweep", "/r", "--only", "a,b", "--short", "--force", "--out", "/o"],
            "sweep",
            (("/r", "/o", ["a", "b"], True, True), {}),
        ),
        (["sweep"], "sweep", ((str(Path.cwd()), None, None, False, False), {})),
        (["index", "/r", "--out", "/o"], "rebuild_index", (("/r", "/o"), {})),
        (
            ["multi", "/a", "/b", "--only", "x", "--force"],
            "multi_mode",
            ((["/a", "/b"], None, ["x"], False, True), {}),
        ),
        (
            ["multi-index", "20990101-000000"],
            "multi_index_mode",
            (("20990101-000000",), {}),
        ),
        (["load", "42", "skills"], "load_mode", ((42, "skills"), {})),
        (["load", "42"], "load_mode", ((42, None), {})),
        (["suggest", "--roots", "/a,/b"], "suggest_mode", ((["/a", "/b"],), {})),
        (
            ["suggest"],
            "suggest_mode",
            (
                (
                    [
                        driver.DEFAULT_ROOTS.split(",")[0],
                        driver.DEFAULT_ROOTS.split(",")[1],
                    ],
                ),
                {},
            ),
        ),
        (
            ["mutation", "/r", "--modules", "a.py,b.py", "--out", "/o"],
            "mutation_mode",
            (("/r", ["a.py", "b.py"], "/o"), {"whole_repo": False}),
        ),
        (
            ["mutation", "/r"],
            "mutation_mode",
            (("/r", None, None), {"whole_repo": False}),
        ),
        (
            ["mutation", "/r", "--all"],
            "mutation_mode",
            (("/r", None, None), {"whole_repo": True}),
        ),
    ],
)
def test_each_mode_calls_its_entry_with_its_own_arguments(
    argv, entry, call, monkeypatch
):
    """#1747: `main(argv)` routes each subcommand to its mode with the values
    its flags were given, and nothing else."""
    calls = []

    def handler(name, a, k):
        if name != entry:
            pytest.fail(f"{name} ran on {argv}, expected {entry}")
        calls.append((a, k))

    _stub_every_entry(monkeypatch, handler)
    driver.main(["driver.py", *argv])
    assert calls == [call]


@pytest.mark.parametrize(
    "audit, record, state, run, reason",
    [
        ({}, None, {"dirty": False, "changed_files": []}, True, "no cached run"),
        (
            {},
            {"age_days": 0},
            {"dirty": True, "changed_files": []},
            True,
            "dirty working tree",
        ),
        (
            {"ground_truth": ["skills/"]},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["skills/a.md"]},
            True,
            "ground-truth change: skills/a.md",
        ),
        (
            {"ground_truth": ["GLOSSARY.md"]},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["GLOSSARY.md"]},
            True,
            "ground-truth change: GLOSSARY.md",
        ),
        (
            {"ground_truth": ["skills"]},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["skillset/a.md"]},
            False,
            "unchanged: 1 files < threshold 10, clean, within backstop",
        ),
        (
            {"backstop_days": 7},
            {"age_days": 7.5},
            {"dirty": False, "changed_files": []},
            True,
            "last run older than backstop (7.5d > 7d)",
        ),
        (
            {"backstop_days": 7},
            {"age_days": 7},
            {"dirty": False, "changed_files": []},
            False,
            "unchanged: 0 files < threshold 10, clean, within backstop",
        ),
        (
            {},
            {"age_days": driver.DEFAULT_BACKSTOP_DAYS + 1},
            {"dirty": False, "changed_files": []},
            True,
            f"last run older than backstop ({driver.DEFAULT_BACKSTOP_DAYS + 1}d > {driver.DEFAULT_BACKSTOP_DAYS}d)",
        ),
        (
            {"threshold": 2},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["a", "b"]},
            True,
            "2 files changed >= threshold 2",
        ),
        (
            {"threshold": 3},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["a", "b"]},
            False,
            "unchanged: 2 files < threshold 3, clean, within backstop",
        ),
        (
            {},
            {"age_days": 0},
            {
                "dirty": False,
                "changed_files": [str(i) for i in range(driver.DEFAULT_THRESHOLD)],
            },
            True,
            f"{driver.DEFAULT_THRESHOLD} files changed >= threshold {driver.DEFAULT_THRESHOLD}",
        ),
    ],
)
def test_should_run(audit, record, state, run, reason):
    """#1729: the staleness rule, in its order: no record, a dirty tree, a
    ground-truth path (a prefix only at a `/`), the backstop, the threshold."""
    assert driver.should_run(audit, record, state) == (run, reason)


def test_report_headings_reads_the_first_html_of_the_audit_folder(tmp_path):
    """#1729: the headings come from the audit's first HTML by name; a folder
    with none, or no folder, gives []."""
    collection = str(tmp_path)
    assert driver._report_headings(collection, "dead-code") == []
    Path(collection, "dead-code").mkdir(parents=True)
    Path(collection, "dead-code", "notes.txt").write_text("<h1>not html</h1>")
    assert driver._report_headings(collection, "dead-code") == []
    Path(collection, "dead-code", "b.html").write_text("<h1>Second</h1>")
    Path(collection, "dead-code", "a.html").write_text(
        "<h1> Dead  code </h1><p>body</p><h2></h2><h3>Kept <em>here</em></h3><h4>Too deep</h4>"
    )
    assert driver._report_headings(collection, "dead-code") == [
        "Dead code",
        "Kept here",
    ]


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
        driver._run_mutation_module(repo, "solver.py", run)
    assert not any(Path(run.worktrees).iterdir()), (
        "the worktree must be removed on every exit path"
    )


def test_domain_drift_is_gated_on_the_glossary_file():
    assert "GLOSSARY.md" in driver.GATED["domain-drift"], driver.GATED["domain-drift"]
    assert "CONTEXT.md" not in driver.GATED["domain-drift"], driver.GATED[
        "domain-drift"
    ]


def _rec(sha, date):
    return {"sha": sha, "date": date}


def test_record_mutation_sits_beside_audit_records(tmp_path):
    repo, cache = _mkdirs(tmp_path, "repo", "cache")
    _init_git_repo(repo)
    driver.update_cache(repo, "dead-code", "/r", base=cache)
    driver.record_mutation(repo, "a.py", base=cache)
    rec = driver.load_record(driver._record_file(repo, cache))
    assert rec["dead-code"]["report_dir"] == "/r"
    assert rec[mutation_run.MUTATION_KEY]["a.py"]["sha"] == driver.head_sha(repo)
    assert rec[mutation_run.MUTATION_KEY]["a.py"]["date"]


def _commit_all(repo, msg):
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", msg], check=True, env=env)


def _mutation_repo(path, modules):
    _init_git_repo(path)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for m in modules:
        Path(path, m).write_text("x = 1\n")
        Path(path, f"test_{m}").write_text("def test_x(): pass\n")
    _commit_all(path, "mods")


def _mutation_no_modules(repo, tmp, **extra_env):
    """`mutation` with neither `--modules` nor `--all` over a repo, fake claude and uv on PATH."""
    str(Path(__file__).absolute().parent)
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--out",
            str(Path(tmp, "out")),
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp, **extra_env),
    )


def _cache_record(repo, tmp):
    return driver.load_record(driver._record_file(repo, str(Path(tmp, "all-audits"))))


def test_mutation_without_a_value_runs_the_mechanical_list_unranked_and_records(
    tmp_path,
):
    """AUDITS_NO_SYNTH=1 skips the prepass; the candidate list is mechanical,
    so the run still has targets, and each finished module is recorded."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py", "n.py"])
    r = _mutation_no_modules(repo, tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        "mutation-target: m.py" in r.stdout and "mutation-target: n.py" in r.stdout
    ), r.stdout
    rec = _cache_record(repo, tmp)
    assert sorted(rec[mutation_run.MUTATION_KEY]) == ["m.py", "n.py"], rec


def test_mutation_prepass_ranks_but_never_adds_and_never_run_goes_first(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py", "n.py", "o.py"])
    driver.save_record(
        driver._record_file(repo, str(Path(tmp, "all-audits"))),
        {
            mutation_run.MUTATION_KEY: {
                "o.py": _rec(driver.head_sha(repo), "2026-10-01T00:00:00+00:00")
            }
        },
    )
    r = _mutation_no_modules(
        repo,
        tmp,
        AUDITS_NO_SYNTH="0",
        MUTATION_MAX="2",
        FAKE_CLAUDE_PREPASS="o.py\nghost.py\nn.py\nm.py",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    targets = [ln for ln in r.stdout.splitlines() if ln.startswith("mutation-target:")]
    # o.py is top-ranked but already ran and is unchanged: pushed behind
    # the never-run n.py and m.py.
    assert targets == ["mutation-target: n.py", "mutation-target: m.py"], r.stdout
    assert "1 more modules skipped" in r.stdout, r.stdout


def test_explicit_mutation_run_records_too(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    r = _mutation_with_fake_claude(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    rec = _cache_record(repo, tmp)
    assert rec[mutation_run.MUTATION_KEY]["solver.py"]["sha"] == driver.head_sha(repo)
    # a dotted spelling of the same module is the same key, never a second one
    again = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--modules",
            "./solver.py",
            "--out",
            str(Path(tmp, "out2")),
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp),
    )
    assert again.returncode == 0, again.stdout + again.stderr
    assert list(_cache_record(repo, tmp)[mutation_run.MUTATION_KEY]) == ["solver.py"]


def test_failed_module_is_not_recorded(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    r = _mutation_with_fake_claude(
        repo, tmp, str(Path(tmp, "out")), FAKE_CLAUDE_EXIT_MUTATION="3"
    )
    assert r.returncode != 0
    rec = _cache_record(repo, tmp)
    assert "solver.py" not in rec.get(mutation_run.MUTATION_KEY, {}), rec


def test_prepass_prompt_names_each_candidate_once_and_no_other_module(tmp_path):
    p = driver.mutation_prepass_prompt("/r", ["a.py", "b.py"])
    assert p.count("a.py") == 1 and p.count("b.py") == 1
    assert "c.py" not in p


def test_record_mutation_keys_a_dotted_path_as_the_repo_relative_one(tmp_path):
    repo, cache = _mkdirs(tmp_path, "repo", "cache")
    _init_git_repo(repo)
    driver.record_mutation(repo, "./a.py", base=cache)
    assert list(
        driver.load_record(driver._record_file(repo, cache))[mutation_run.MUTATION_KEY]
    ) == ["a.py"]


def test_changed_module_runs_first_and_max_cuts_after_ordering(tmp_path):
    """Through the real run: o.py is the newest run and alphabetically last,
    but changed since its sha, so it leads; MUTATION_MAX=1 keeps only it."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py", "n.py", "o.py"])
    before = driver.head_sha(repo)
    Path(repo, "o.py").write_text("x = 2\n")
    _commit_all(repo, "o changes")
    now = driver.head_sha(repo)
    driver.save_record(
        driver._record_file(repo, str(Path(tmp, "all-audits"))),
        {
            mutation_run.MUTATION_KEY: {
                "m.py": _rec(now, "2026-10-01T00:00:00+00:00"),
                "n.py": _rec(now, "2026-09-01T00:00:00+00:00"),
                "o.py": _rec(before, "2026-10-05T00:00:00+00:00"),
            }
        },
    )
    r = _mutation_no_modules(repo, tmp, MUTATION_MAX="1")
    assert r.returncode == 0, r.stdout + r.stderr
    targets = [ln for ln in r.stdout.splitlines() if ln.startswith("mutation-target:")]
    assert targets == ["mutation-target: o.py"], r.stdout


def test_a_failed_plan_fails_the_run_not_an_empty_target_list(
    tmp_path, monkeypatch, capsys
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py"])
    monkeypatch.setenv("XDG_CACHE_HOME", tmp)

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(driver.mutation_run, "run", boom)
    with pytest.raises(SystemExit) as e:
        driver.mutation_mode(repo, None, str(Path(tmp, "out")))
    assert e.value.code == 1
    err = capsys.readouterr()
    assert "mutation-target probe failed" in err.err and "boom" in err.err, err.err
    assert "mutation-target:" not in err.out


def test_a_failed_prepass_is_named_and_the_run_orders_by_recency_alone(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py"])
    r = _mutation_no_modules(
        repo,
        tmp,
        AUDITS_NO_SYNTH="0",
        FAKE_CLAUDE_PREPASS="m.py",
        FAKE_CLAUDE_PREPASS_EXIT="1",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "mutation prepass gave no ranking (exit 1)" in r.stderr, r.stderr
    assert "mutation-target: m.py" in r.stdout


def test_mutation_estimate_names_count_jobs_and_worst_case():
    """The whole-repo run prints the module count and a cost estimate before
    it starts. A module is at most two bounded commands (mutmut run and
    results) and `jobs` modules overlap."""
    line = driver.mutation_cost_estimate(4, jobs=2, timeout_s=3600)
    assert "4 modules" in line and "2 at a time" in line and "up to 4h" in line, line
    assert "1 module to" in driver.mutation_cost_estimate(1, timeout_s=3600)
    assert "up to 0.5h" in driver.mutation_cost_estimate(1, timeout_s=900.0)


def test_mutation_estimate_reads_a_decimal_timeout_like_audit_py(monkeypatch):
    monkeypatch.setenv("MUTATION_AUDIT_TIMEOUT", "90.5")
    assert "90.5s per module" in driver.mutation_cost_estimate(1)


def _repo_with_two_tested_modules(path):
    _init_git_repo(path)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for stem in ("alpha", "beta"):
        Path(path, f"{stem}.py").write_text("def f():\n    return 1\n")
        Path(path, f"{stem}_test.py").write_text(
            f"import {stem}\n\ndef test_f():\n    assert {stem}.f() == 1\n"
        )
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", path, "commit", "-q", "-m", "mods"], check=True, env=env
    )


def _mutation_all(repo, tmp, out, *flags, **extra_env):
    str(Path(__file__).absolute().parent)
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--all",
            "--out",
            out,
            *flags,
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp, **extra_env),
    )


def _recorded_mutation_modules(repo, tmp):
    os.environ["XDG_CACHE_HOME"], old = tmp, os.environ.get("XDG_CACHE_HOME")
    try:
        return set(
            mutation_run.recorded_runs(driver.load_record(driver._record_file(repo)))
        )
    finally:
        if old is None:
            del os.environ["XDG_CACHE_HOME"]
        else:
            os.environ["XDG_CACHE_HOME"] = old


def test_mutation_all_runs_every_candidate_past_the_cap_and_prints_the_estimate_once(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")), MUTATION_MAX="1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "2 modules" in r.stdout and "skipped" not in r.stdout, r.stdout
    assert (
        "[mutation:alpha.py] done" in r.stdout and "[mutation:beta.py] done" in r.stdout
    ), r.stdout
    # The repo's own untested a.py makes the no-test filter fire: still one line.
    assert r.stdout.count("mutation-all:") == 1, r.stdout
    assert r.stdout.index("mutation-all:") < r.stdout.index("creating worktree"), (
        r.stdout
    )
    assert _recorded_mutation_modules(repo, tmp) == {"alpha.py", "beta.py"}


def test_mutation_all_skips_the_model_prepass_and_runs_in_recency_order(tmp_path):
    """A prepass ranking beta first would put it first among the never-run
    modules; whole-repo mode has no prepass, so alpha leads."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(
        repo,
        tmp,
        str(Path(tmp, "out")),
        AUDITS_NO_SYNTH="0",
        FAKE_CLAUDE_PREPASS="beta.py\nalpha.py",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.index("mutation-target: alpha.py") < r.stdout.index(
        "mutation-target: beta.py"
    ), r.stdout


def test_mutation_all_lists_an_inconclusive_module_in_the_report_never_as_clean(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    out = str(Path(tmp, "out"))
    why = "mutmut run failed (exit 1)"
    r = _mutation_all(repo, tmp, out, FAKE_CLAUDE_INCONCLUSIVE=why)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"INCONCLUSIVE: {why}" in r.stdout, r.stdout
    assert _recorded_mutation_modules(repo, tmp) == set(), (
        "an INCONCLUSIVE module measured nothing and is not recorded"
    )
    idx = _run_index(out)
    assert idx.returncode == 0, idx.stdout + idx.stderr
    sub = Path(out, "collection", "mutation", "index.html").read_text()
    for module in ("alpha.py", "beta.py"):
        assert (
            f"<td>{module}</td><td>INCONCLUSIVE: {why}</td><td>—</td><td>—</td>" in sub
        ), sub
    assert "2 of 2 modules INCONCLUSIVE" in sub, sub
    top = Path(out, "collection", "index.html").read_text()
    assert "0 modules measured" in top and "2 INCONCLUSIVE" in top, top


def test_mutation_all_prompt_asks_for_the_findings_log_and_the_inconclusive_key(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    log = Path(tmp, "out", "logs", "mutation-alpha.py.log").read_text()
    assert (
        '"inconclusive" key' in log
        and "findings.jsonl" in log
        and "still write the report" in log
    ), log


def test_a_page_that_cannot_open_does_not_fail_the_sweep(tmp_path, monkeypatch, capsys):
    page = tmp_path / "index.html"
    page.write_text("x")
    monkeypatch.setenv("AUDITS_NO_OPEN", "0")
    asked = []

    def refuse(path):
        asked.append(path)
        raise RuntimeError("no window here")

    monkeypatch.setattr(driver.pagelib, "open_report", refuse)
    driver.open_index(str(page))
    assert asked == [str(page)]
    assert "no window here" in capsys.readouterr().err


def test_sweep_prompt_excludes_the_scratch_tree_that_holds_earlier_reports():
    assert "any .scratch/ tree" in driver.audit_prompt("dead-code", "/some/repo")


def test_sweep_prompt_carries_the_shared_no_open_instruction():
    assert driver.NO_OPEN_INSTRUCTION in driver.audit_prompt("dead-code", "/some/repo")


def test_mutation_module_prompt_forbids_opening_its_report(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    log = Path(tmp, "out", "logs", "mutation-alpha.py.log").read_text()
    assert driver.NO_OPEN_INSTRUCTION in log, log


def _fake_openers(tmp):
    """Opener stubs in `tmp` (first on the fake-tools PATH): a Chrome named by
    `AUDITS_CHROME`, a `wslpath` that answers the path unchanged, and
    `xdg-open`/`open`. Each appends the page it was given to `opened.txt`.
    Returns (that path, the env to merge in)."""
    opened = str(Path(tmp, "opened.txt"))
    stubs = {
        "xdg-open": f'echo "$1" >> {opened}',
        "open": f'echo "$1" >> {opened}',
        "chrome": f'echo "$2" >> {opened}',
        "wslpath": 'echo "$2"',
    }
    for name, body in stubs.items():
        with Path(tmp, name).open("w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        Path(tmp, name).chmod(0o755)
    return opened, {"AUDITS_NO_OPEN": "0", "AUDITS_CHROME": str(Path(tmp, "chrome"))}


def _pages_opened(opened):
    return Path(opened).read_text().split() if Path(opened).exists() else []


def test_mutation_run_opens_one_page_and_it_is_the_index(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    opened, opener_env = _fake_openers(tmp)
    out = str(Path(tmp, "out"))
    r = _mutation_all(repo, tmp, out, **opener_env)
    assert r.returncode == 0, r.stdout + r.stderr
    index = str(Path(out, "collection", "mutation", "index.html"))
    assert _pages_opened(opened) == [index]
    assert f"index: {index}" in r.stdout, r.stdout


def test_mutation_run_with_no_module_to_mutate_still_opens_the_index(tmp_path):
    """Every target filtered out as testless: no module runs, but the no-tests
    page exists and is the one page opened."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    Path(repo, "solver.py").write_text("def f():\n    return 1\n")
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", repo, "commit", "-q", "-m", "solver"], check=True, env=env
    )
    opened, opener_env = _fake_openers(tmp)
    out = str(Path(tmp, "out"))
    r = _mutation_with_fake_claude(repo, tmp, out, **opener_env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[mutation:solver.py] done" not in r.stdout, r.stdout
    assert _pages_opened(opened) == [
        str(Path(out, "collection", "mutation", "index.html"))
    ], r.stdout


def test_mutation_run_does_not_rebuild_the_top_index_of_a_sweep_in_out(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    out = str(Path(tmp, "out"))
    top = str(Path(out, "collection", "index.html"))
    Path(top).parent.mkdir(parents=True)
    Path(top).write_text("sweep index")
    r = _mutation_all(repo, tmp, out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(top).read_text() == "sweep index"


def test_mutation_module_answering_neither_findings_nor_inconclusive_is_a_failure(
    tmp_path,
):
    """A manifest with no `inconclusive` key and no findings.jsonl is no answer:
    a failure line, never a clean module that went unrecorded."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")), FAKE_CLAUDE_NO_FINDINGS_LOG="1")
    assert r.returncode != 0, r.stdout + r.stderr
    assert (
        "FAILED: manifest has no `inconclusive` key and the report has no findings.jsonl"
        in r.stdout
    ), r.stdout
    assert _recorded_mutation_modules(repo, tmp) == set()


def test_mutation_all_stale_inconclusive_from_an_earlier_run_does_not_label_a_failure(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    out = str(Path(tmp, "out"))
    assert (
        _mutation_all(repo, tmp, out, FAKE_CLAUDE_INCONCLUSIVE="OLD REASON").returncode
        == 0
    )
    again = _mutation_all(repo, tmp, out, FAKE_CLAUDE_NOOP="1")
    assert again.returncode != 0, again.stdout + again.stderr
    _run_index(out)
    sub = Path(out, "collection", "mutation", "index.html").read_text()
    assert "OLD REASON" not in sub, sub


def test_mutation_modules_run_at_once_up_to_mutation_jobs(tmp_path):
    """Two modules in flight together under MUTATION_JOBS=2, one at a time
    under MUTATION_JOBS=1. The fake audit waits for another to start."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    for jobs, overlapped in (("2", True), ("1", False)):
        rv = str(Path(tmp, f"rv{jobs}"))
        Path(rv).mkdir()
        r = _mutation_all(
            repo,
            tmp,
            str(Path(tmp, f"out{jobs}")),
            MUTATION_JOBS=jobs,
            FAKE_CLAUDE_RENDEZVOUS=rv,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert Path(rv, "overlap").exists() is overlapped, (
            jobs,
            r.stdout,
        )
        assert f"{jobs} at a time" in r.stdout, r.stdout
        for module in ("alpha.py", "beta.py"):
            assert f"[mutation:{module}] done" in r.stdout


def test_parallel_modules_keep_one_log_each_and_a_failed_one_is_listed(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(
        repo,
        tmp,
        str(Path(tmp, "out")),
        MUTATION_JOBS="2",
        FAKE_CLAUDE_EXIT_MUTATION="3",
    )
    assert r.returncode != 0, r.stdout + r.stderr
    assert "FAILED modules: alpha.py, beta.py" in r.stderr, r.stderr
    for module in ("alpha.py", "beta.py"):
        log = Path(tmp, "out", "logs", f"mutation-{module}.log").read_text()
        assert (
            f"/mutation-audit {module}" in log
            and f"/mutation-audit {'beta.py' if module == 'alpha.py' else 'alpha.py'}"
            not in log
        )
    assert _recorded_mutation_modules(repo, tmp) == set()


def test_mutation_jobs_must_be_a_positive_integer(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    for bad in ("0", "many"):
        r = _mutation_all(repo, tmp, str(Path(tmp, "out")), MUTATION_JOBS=bad)
        assert (
            r.returncode == 2 and "MUTATION_JOBS must be a positive integer" in r.stderr
        ), r.stdout + r.stderr
        assert "creating worktree" not in r.stdout


def test_mutation_concurrency_must_be_a_positive_integer(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    for bad in ("0", "many"):
        r = _mutation_all(repo, tmp, str(Path(tmp, "out")), MUTATION_CONCURRENCY=bad)
        assert (
            r.returncode == 2
            and "MUTATION_CONCURRENCY must be a positive integer" in r.stderr
        ), r.stdout + r.stderr
        assert "creating worktree" not in r.stdout


def _multi_fixture(tmp, names):
    """Local clones named `names`, each with a bare `origin` holding `main`;
    returns (repo paths, env with the fake claude and fake gh on PATH)."""
    here = str(Path(__file__).absolute().parent)
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir(parents=True)
    Path(bindir, "claude").symlink_to(str(Path(here, "fake_claude_fixture.sh")))
    Path(bindir, "gh").symlink_to(str(Path(here, "fake_gh_fixture.sh")))
    genv = driver.scrubbed_env()
    repos = []
    for name in names:
        bare, repo = str(Path(tmp, "bare-" + name)), str(Path(tmp, name))
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", bare], check=True, env=genv
        )
        Path(repo).mkdir()
        _init_git_repo(repo)
        subprocess.run(
            ["git", "-C", repo, "branch", "-M", "main"], check=True, env=genv
        )
        subprocess.run(
            ["git", "-C", repo, "remote", "add", "origin", bare], check=True, env=genv
        )
        subprocess.run(
            ["git", "-C", repo, "push", "-q", "origin", "main"], check=True, env=genv
        )
        subprocess.run(  # a real clone records origin/HEAD; `remote add` does not
            ["git", "-C", repo, "remote", "set-head", "origin", "main"],
            check=True,
            env=genv,
        )
        repos.append(repo)
    ambient = {
        k: v
        for k, v in os.environ.items()
        if k not in ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "SWEEP_JOBS")
    }
    env = {
        **ambient,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "XDG_CACHE_HOME": str(Path(tmp, "cache")),
        "XDG_DATA_HOME": str(Path(tmp, "data")),
        "AUDITS_NO_OPEN": "1",
        "AUDITS_NO_SYNTH": "1",
        "FAKE_GH_LOG": str(Path(tmp, "gh.log")),
        "FAKE_CLAUDE_STARTS": str(Path(tmp, "starts.log")),
    }
    return repos, env


def _multi(repos, env, *args, **extra_env):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "multi",
            *repos,
            "--only",
            "dead-code",
            *args,
        ],
        capture_output=True,
        text=True,
        env={**env, **extra_env},
    )


def _git_out(repo, *args):
    return subprocess.run(
        ["git", "-C", repo, *args],
        capture_output=True,
        text=True,
        env=driver.scrubbed_env(),
    ).stdout.strip()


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


def _finding(n, **over):
    row = {
        "bucket": "cut",
        "file": f"src/mod{n}.py",
        "line": 10 + n,
        "category": "unused",
        "summary": f"unused helper number {n}",
        "failure": f"nothing calls helper{n}",
        "after": f"delete helper{n}",
    }
    return {**row, **over}


def _findings_file(tmp, rows, name="findings.jsonl"):
    path = str(Path(tmp, name))
    with Path(path).open("w") as f:
        for row in rows:
            f.write((row if isinstance(row, str) else json.dumps(row)) + "\n")
    return path


def _record_env(tmp, rows, **extra):
    return {
        "FAKE_CLAUDE_FINDINGS_FILE": _findings_file(tmp, rows),
        "FAKE_GH_BODIES": str(Path(tmp, "bodies.log")),
        "AUDITS_NO_SYNTH": "1",
        **extra,
    }


def _gh_calls(env, verb):
    lines = [
        l.split("\t", 1)[1] for l in Path(env["FAKE_GH_LOG"]).read_text().splitlines()
    ]
    return [l for l in lines if l.startswith(verb)]


def _bodies(env):
    path = str(Path(Path(env["FAKE_GH_LOG"]).parent, "bodies.log"))
    return Path(path).read_text() if Path(path).exists() else ""


def _stored_record(tmp, name):
    sweep = next(Path(tmp, "data", "all-audits", name).iterdir()).name
    return json.loads(
        Path(tmp, "data", "all-audits", name, sweep, "audit-record.json").read_text()
    )


def test_record_one_issue_with_the_mapped_label_holding_every_finding_of_every_audit(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(a, "docs", "agents").mkdir(parents=True)
    Path(a, "docs", "agents", "triage-labels.md").write_text(
        "| Label in mattpocock/skills | Label in our tracker | Meaning |\n| --- | --- | --- |\n"
        "| `needs-triage` | `to-look-at` | x |\n| `needs-info` | `info` | y |\n"
    )
    _git_out(a, "add", ".")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "labels")
    _git_out(a, "push", "-q", "origin", "main")
    rows = [_finding(1), _finding(2), _finding(3)]
    r = _multi(
        [a],
        env,
        "--only",
        "dead-code,domain-drift",
        **_record_env(tmp, rows, FAKE_GH_LABELS='[{"name":"to-look-at"}]'),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    creates = _gh_calls(env, "issue create")
    assert len(creates) == 1, creates
    assert "--label to-look-at" in creates[0], creates[0]
    body = _bodies(env)
    for audit in ("dead-code", "domain-drift"):
        section = body.split(f"### {audit}\n", 1)[1].split("\n### ", 1)[0]
        for n in (1, 2, 3):
            assert f"unused helper number {n}" in section, (audit, n)
            assert (
                f"src/mod{n}.py:{10 + n}" in section and f"delete helper{n}" in section
            )
    assert "issues/1" in r.stdout and "alpha: swept" in r.stdout, r.stdout


def test_record_names_the_commit_the_clean_worktree_and_the_stored_path(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [_finding(1)]))
    assert r.returncode == 0, r.stdout + r.stderr
    body = _bodies(env)
    sha = _git_out(a, "rev-parse", "origin/main")
    stored = str(Path(tmp, "data", "all-audits", "alpha"))
    assert f"Audited commit: {sha}" in body, body[:600]
    assert "Worktree clean: yes" in body
    assert f"Stored sweep: {stored}" in body
    assert "Audits run: dead-code" in body


def test_record_shows_a_failed_audit_with_its_error_tail_and_files_for_that_alone(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, "--only", "duplication", **_record_env(tmp, []))
    assert len(_gh_calls(env, "issue create")) == 1, r.stdout + r.stderr
    body = _bodies(env)
    assert "## Failed audits" in body and "Skipped as unchanged" not in body, body[:600]
    failed = body.split("Failed audits", 1)[1].split("\n## ", 1)[0]
    assert "duplication" in failed and "no manifest" in failed
    assert "see /tmp/unrelated-1234/other.html" in failed, failed
    assert (
        r.returncode == 1 and "alpha: failed" in r.stdout and "issues/1" in r.stdout
    ), r.stdout


def test_record_lists_an_unchanged_audit_with_the_earlier_sha_and_copies_none_of_its_findings(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    out = str(Path(tmp, "out"))
    only = ("--only", "domain-drift,duplication", "--out", out)
    first = _multi([a], env, *only, **_record_env(tmp, [_finding(1)]))
    assert first.returncode == 1, first.stdout + first.stderr
    assert "unused helper number 1" in _bodies(env).split("### domain-drift", 1)[1]
    Path(tmp, "bodies.log").write_text("")
    time.sleep(1.1)  # the sweep id is a second-resolution timestamp
    second = _multi(
        [a], env, *only, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="CLOSED")
    )  # triaged since
    assert len(_gh_calls(env, "issue create")) == 2, second.stdout + second.stderr
    body = _bodies(env)
    sha = _git_out(a, "rev-parse", "origin/main")
    skipped = body.split("Skipped as unchanged", 1)[1].split("\n## ", 1)[0]
    assert "domain-drift" in skipped and sha in skipped, skipped
    assert "Earlier audit record: https://github.com/caneff/fake/issues/1" in skipped, (
        skipped
    )
    assert "unused helper number" not in body


def test_record_not_filed_for_a_repo_with_no_findings_and_no_failure(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, []))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _gh_calls(env, "issue create") == []
    assert "alpha: swept" in r.stdout and "issues/" not in r.stdout
    stored = str(Path(tmp, "data", "all-audits", "alpha"))
    assert Path(
        stored, next(p.name for p in Path(stored).iterdir()), "collection", "index.html"
    ).is_file()
    assert not Path(
        stored, next(p.name for p in Path(stored).iterdir()), "audit-record.json"
    ).exists()


def test_record_past_the_limit_continues_in_ordered_comments_holding_every_finding_once(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    rows = [_finding(n, summary=f"S{n:03d}-" + "x" * 900) for n in range(150)]
    r = _multi([a], env, **_record_env(tmp, rows))
    assert r.returncode == 0, r.stdout + r.stderr
    comments = _gh_calls(env, "issue comment")
    assert len(comments) >= 1 and all(
        c.startswith("issue comment 1 ") for c in comments
    ), comments
    parts = re.split(r"^=== (issue [^\n]*) ===\n", _bodies(env), flags=re.M)[1:]
    texts = parts[1::2]
    assert parts[0].startswith("issue create") and all(
        p.startswith("issue comment") for p in parts[2::2]
    )
    assert all(len(t) <= 65536 for t in texts), [len(t) for t in texts]
    joined = "\n".join(texts)
    for n in range(150):
        assert joined.count(f"S{n:03d}-") == 1, n
    order = [int(m) for m in re.findall(r"S(\d{3})-", joined)]
    assert order == sorted(order)


def test_repo_without_its_triage_label_is_refused_before_any_claude_starts(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    r = _multi([a, b], env, FAKE_GH_LABELS='[{"name":"bug"}]')
    assert "alpha: refused (label `needs-triage` is missing" in r.stdout, (
        r.stdout + r.stderr
    )
    assert "beta: refused (label `needs-triage` is missing" in r.stdout
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()
    assert _gh_calls(env, "label create") == []
    # Only the pass's own page (#1721) is stored: no sweep of either repo.
    assert sorted(p.name for p in Path(tmp, "data", "all-audits").iterdir()) == [
        "multi"
    ]


def test_stored_sweep_records_the_issue_number(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/42",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    rec = _stored_record(tmp, "alpha")
    assert (
        rec["issue"] == 42 and rec["url"] == "https://github.com/caneff/alpha/issues/42"
    ), rec
    assert "https://github.com/caneff/alpha/issues/42" in r.stdout


def _first_sweep_then(tmp, env, repo, url):
    """Sweep `repo` once, filing record `url`, then clear the logs a second
    sweep's assertions read."""
    r = _multi([repo], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_URL=url))
    assert r.returncode == 0, r.stdout + r.stderr
    base = str(Path(tmp, "data", "all-audits", Path(repo).name))
    Path(base, next(p.name for p in Path(base).iterdir())).rename(
        str(Path(base, "20200101-000000"))
    )  # an earlier day's sweep
    Path(env["FAKE_CLAUDE_STARTS"]).unlink()
    Path(tmp, "bodies.log").unlink()
    Path(env["FAKE_GH_LOG"]).write_text("")


def test_open_earlier_record_means_no_sweep_and_triage_pending_with_the_link(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    url = "https://github.com/caneff/alpha/issues/42"
    _first_sweep_then(tmp, env, a, url)
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="OPEN"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"alpha: triage pending ({url})" in r.stdout, r.stdout
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()
    assert any(c.startswith("issue view 42") for c in _gh_calls(env, "issue view")), (
        _gh_calls(env, "issue view")
    )
    assert _gh_calls(env, "issue create") == []


def test_closed_earlier_record_is_swept_normally(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _first_sweep_then(tmp, env, a, "https://github.com/caneff/alpha/issues/42")
    r = _multi(
        [a],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_STATE="CLOSED",
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/43",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "triage pending" not in r.stdout and "alpha: swept" in r.stdout, r.stdout
    assert Path(env["FAKE_CLAUDE_STARTS"]).exists()
    assert "issues/42" not in _bodies(env)


def test_force_sweeps_a_pending_repo_and_the_new_record_names_the_open_one(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    url = "https://github.com/caneff/alpha/issues/42"
    _first_sweep_then(tmp, env, a, url)
    r = _multi(
        [a],
        env,
        "--force",
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_STATE="OPEN",
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/43",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(env["FAKE_CLAUDE_STARTS"]).exists() and "triage pending" not in r.stdout
    assert f"Earlier open audit record: {url}" in _bodies(env), _bodies(env)


def test_unanswerable_earlier_record_check_refuses_the_repo_and_starts_nothing(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _first_sweep_then(tmp, env, a, "https://github.com/caneff/alpha/issues/42")
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="BOGUS"))
    assert "alpha: refused (earlier record check failed" in r.stdout, (
        r.stdout + r.stderr
    )
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()


def _stored_log(tmp, name, audit):
    root = str(Path(tmp, "data", "all-audits", name))
    return Path(
        root,
        sorted(p.name for p in Path(root).iterdir())[-1],
        "logs",
        audit + ".log",
    ).read_text()


def test_record_counts_what_the_ignore_file_suppressed(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(a, ".audit-ignore.md").write_text("- src/mod1.py: rejected\n")
    _git_out(a, "add", ".audit-ignore.md")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "ignore")
    _git_out(a, "push", "-q", "origin", "main")
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_CLAUDE_SUPPRESSED="7"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Suppressed by .audit-ignore.md: 7" in _bodies(env)
    assert 'Also put "suppressed" in the manifest' in _stored_log(
        tmp, "alpha", "dead-code"
    )


def test_no_suppressed_count_is_asked_for_without_an_ignore_file(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [_finding(1)]))
    assert r.returncode == 0, r.stdout + r.stderr
    log = _stored_log(tmp, "alpha", "dead-code")
    assert "prompt=" in log and '"suppressed"' not in log, log[:400]


def _sweep_with_ignore(tmp, ignore, rows, only="dead-code", expect=0, **extra):
    """One `multi` sweep of a repo whose `.audit-ignore.md` is `ignore`, its
    dead-code audit writing `rows`; returns (completed process, env)."""
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(a, ".audit-ignore.md").write_text(ignore)
    _git_out(a, "add", ".audit-ignore.md")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "ignore")
    _git_out(a, "push", "-q", "origin", "main")
    r = _multi([a], env, "--only", only, **_record_env(tmp, rows, **extra))
    assert r.returncode == expect, r.stdout + r.stderr
    return r, env


def _stored_rows(tmp, name, audit="dead-code"):
    """The rows of alpha's stored `audit` log called `name`."""
    root = Path(tmp, "data", "all-audits", "alpha")
    path = next(root.iterdir()) / "collection" / audit / name
    return [json.loads(line) for line in path.read_text().splitlines()]


_WHY_ROWS = [
    _finding(1, category="inferable-why"),
    _finding(2, category="restatement"),
    _finding(3, bucket="keep", category="why"),
]
_WHY_ENTRY = "### cut reason comments as inferable-why\n- reason: they say why\n"


def test_a_match_line_drops_only_its_audit_and_category_from_log_and_record(tmp_path):
    tmp = str(tmp_path)
    ignore = (
        _WHY_ENTRY
        + "- match: comment-audit inferable-why\n"
        + "- match: comment-audit why\n"  # keep rows are never dropped
        + "- match: duplication restatement\n"  # another audit's category
    )
    r, env = _sweep_with_ignore(tmp, ignore, _WHY_ROWS, only="comment-audit")
    body = _bodies(env)
    assert "unused helper number 1" not in body, body
    assert "unused helper number 2" in body and "unused helper number 3" in body
    assert "## Findings (2)" in body
    assert "Dropped by .audit-ignore.md match lines: 1" in body
    assert [
        row["line"] for row in _stored_rows(tmp, "findings.jsonl", "comment-audit")
    ] == [12, 13]
    (dropped,) = _stored_rows(tmp, "findings.ignored.jsonl", "comment-audit")
    assert dropped["entry"] == "cut reason comments as inferable-why"
    assert dropped["row"] == _WHY_ROWS[0]
    assert "[comment-audit] dropped 1 finding(s)" in r.stdout, r.stdout


def test_a_path_glob_limits_the_drop_to_matching_files(tmp_path):
    tmp = str(tmp_path)
    rows = [
        _finding(1, file="live/a.mjs"),
        _finding(2, file="live/deep/b.mjs"),
        _finding(3, file="lib/c.mjs"),
    ]
    _sweep_with_ignore(
        tmp, "### live helpers\n- match: dead-code unused live/*\n", rows
    )
    assert [r["file"] for r in _stored_rows(tmp, "findings.jsonl")] == ["lib/c.mjs"]


@pytest.mark.parametrize(
    "line",
    [
        "- match: dead-code",
        "- match: dead-code unused live/* trailing",
        "- match: no-such-audit unused",
        "- match dead-code unused",
        "- Match: dead-code unused",
        "  * matches: dead-code unused",
        "1. match: dead-code unused",
        "2) match dead-code unused",
        "> - match: dead-code unused",
    ],
)
def test_a_malformed_match_line_is_reported_and_drops_nothing(tmp_path, line):
    tmp = str(tmp_path)
    r, env = _sweep_with_ignore(tmp, f"### broken\n{line}\n", [_finding(1)])
    body = _bodies(env)
    assert "unused helper number 1" in body
    assert "match line(s) in .audit-ignore.md that drop nothing" in body, body
    assert f"line 2: `{line.strip()}`" in body, body
    assert "drops nothing" in r.stdout and line.strip() in r.stdout, r.stdout


def test_a_malformed_match_line_files_a_record_even_with_no_findings(tmp_path):
    tmp = str(tmp_path)
    _, env = _sweep_with_ignore(tmp, "### broken\n- match: dead-code\n", [])
    assert "match line(s) in .audit-ignore.md that drop nothing" in _bodies(env)


def test_an_ignore_file_with_no_match_line_gives_the_same_record_and_log(tmp_path):
    tmp = str(tmp_path)
    ignore = "### rejected\n- reason: the match is intended\n- match the house style\n"
    r, env = _sweep_with_ignore(tmp, ignore, _WHY_ROWS)
    body = _bodies(env)
    assert "## Findings (3)" in body
    assert "match line" not in body, body
    assert "dropped" not in r.stdout, r.stdout
    assert _stored_rows(tmp, "findings.jsonl") == _WHY_ROWS
    assert not list(Path(tmp, "data").rglob("findings.ignored.jsonl"))


def test_a_match_that_drops_nothing_is_silent(tmp_path):
    tmp = str(tmp_path)
    r, env = _sweep_with_ignore(tmp, "### x\n- match: dead-code banner\n", _WHY_ROWS)
    assert "match line" not in _bodies(env)
    assert "dropped" not in r.stdout and "drops nothing" not in r.stdout, r.stdout


def test_a_corrupt_log_line_survives_a_drop(tmp_path):
    tmp = str(tmp_path)
    ignore = "### x\n- match: dead-code unused\n"
    _, env = _sweep_with_ignore(tmp, ignore, [_finding(1), "{not json"])
    assert "{not json" in _bodies(env)
    assert "unused helper number 1" not in _bodies(env)


def test_the_report_cache_stays_unfiltered_and_a_reused_report_is_filtered(tmp_path):
    """A deleted ignore entry must bring its rows back from the cache, and a
    cached report reused under a `match` line must not offer them."""
    repo, cache = _mkdirs(tmp_path, "repo", "cache")
    _init_git_repo(repo)
    Path(repo, ".audit-ignore.md").write_text("### x\n- match: domain-drift unused\n")
    run = driver.RunDir.create(str(Path(tmp_path, "run")))
    report = Path(tmp_path, "report")
    report.mkdir()
    (report / "report.html").write_text("<html>r</html>")
    _findings_file(str(report), [_finding(1)])
    manifest = Path(driver.manifest_path_for(run.manifests, "domain-drift"))
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"report_path": str(report / "report.html"), "count": 1})
    )
    log = Path(run.collection, "domain-drift", "findings.jsonl")

    matches = ignore_match.load(repo, driver.AUDIT_NAMES).matches
    plan = driver.Plan(to_run=["domain-drift"])
    driver.collect(run, repo, plan, base=cache, matches=matches)
    assert log.read_text() == ""
    (cached,) = Path(cache).rglob("findings.jsonl")
    assert "unused helper number 1" in cached.read_text()

    reused = driver.Plan(reused={"domain-drift": str(cached.parent)})
    driver.collect(run, repo, reused, base=cache, matches=matches)
    assert log.read_text() == ""


@pytest.mark.parametrize(
    "ignore",
    [
        "### x\n```\n- match: dead-code unused\n```\n",
        "### x\n~~~\n- match: dead-code unused\n",  # never closed
    ],
)
def test_a_match_line_inside_a_code_fence_is_reported_and_drops_nothing(
    tmp_path, ignore
):
    _, env = _sweep_with_ignore(str(tmp_path), ignore, [_finding(1)])
    body = _bodies(env)
    assert "unused helper number 1" in body
    assert "line 3: `- match: dead-code unused` (inside a code fence)" in body, body


def test_a_heading_inside_a_fence_does_not_rename_the_entry(tmp_path):
    Path(tmp_path, ".audit-ignore.md").write_text(
        "### real\n```\n# not a heading\n```\n- match: dead-code unused\n"
    )
    (match,) = ignore_match.load(str(tmp_path), driver.AUDIT_NAMES).matches
    assert match.entry == "real"


@pytest.mark.parametrize(
    "audit,bucket",
    [
        ("comment-audit", "load-bearing"),
        ("mechanism-audit", "carried"),
        ("dead-code", "dynamic"),
        ("error-handling", "justified"),
        ("docstring-coverage", "skip"),
        ("orphan-files", "reached"),
        ("duplication", "keep"),
        ("audit-instructions", "KEEP"),
    ],
)
def test_a_bucket_an_audit_keeps_is_never_dropped(tmp_path, audit, bucket):
    log = Path(tmp_path, audit, "findings.jsonl")
    log.parent.mkdir()
    rows = [_finding(1, bucket=bucket), _finding(2, bucket="unsure")]
    _findings_file(str(log.parent), rows)
    match = ignore_match.Match(audit, "unused", None, "x")
    assert ignore_match.apply(str(tmp_path), audit, [match]) == 1
    assert [json.loads(line) for line in log.read_text().splitlines()] == rows[:1]


def test_a_failed_audits_drops_are_not_counted_beside_findings_it_left_out(tmp_path):
    r = _sweep_with_ignore(
        str(tmp_path),
        "### x\n- match: dead-code unused\n",
        [_finding(1)],
        expect=1,
        FAKE_CLAUDE_EXIT_DEAD_CODE="1",
    )
    body = _bodies(r[1])
    assert "dead-code failed" in body
    assert "Dropped by" not in body, body


def test_a_dropped_crap_row_is_not_in_the_record_numbers(tmp_path):
    tmp = str(tmp_path)
    rows = [
        _finding(
            n,
            bucket="hotspot",
            category=category,
            summary=f"fn{n} scores CRAP 40",
            extra={"crap": 40},
        )
        for n, category in ((1, "low-coverage"), (2, "high-complexity"))
    ]
    ignore = "### x\n- match: crap-audit low-coverage\n"
    _, env = _sweep_with_ignore(tmp, ignore, rows, only="crap-audit")
    body = _bodies(env)
    assert "fn2" in body and "fn1" not in body, body


def test_record_carries_the_synthesis_as_is_and_a_malformed_finding_line_is_kept(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a], env, **_record_env(tmp, [_finding(1), "{not json"], AUDITS_NO_SYNTH="0")
    )
    assert r.returncode == 0, r.stdout + r.stderr
    body = _bodies(env)
    assert "## Synthesis" in body and "ceiling=" in body.split("## Synthesis", 1)[1]
    assert (
        "line 2: {not json" in body
    )  # the corrupt line is named by its number, not skipped


def _stored(tmp, repo_name, sweep, issue):
    d = str(Path(tmp, "data", "all-audits", repo_name, sweep))
    Path(d, "collection").mkdir(parents=True)
    Path(d, "audit-record.json").write_text(
        json.dumps(
            {
                "issue": issue,
                "url": f"https://github.com/caneff/{repo_name}/issues/{issue}",
                "repo": repo_name,
            }
        )
    )
    os.utime(d, (0, 0))  # far older than 3 days: age must not decide
    return d


def _single(repo, env, **extra):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "sweep",
            repo,
            "--only",
            "dead-code",
        ],
        capture_output=True,
        text=True,
        env={**env, **extra},
    )


def test_closed_record_sweep_is_deleted_open_and_unreadable_are_kept_on_a_multi_sweep(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    closed, opened, broken = (
        _stored(tmp, "beta", "20200101-000000", 1),
        _stored(tmp, "beta", "20200102-000000", 2),
        _stored(tmp, "gamma", "20200103-000000", 3),
    )
    r = _multi([a], env, FAKE_GH_ISSUE_STATES="1=CLOSED,2=OPEN,3=FAIL")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(closed).exists()
    assert Path(opened).is_dir() and Path(broken).is_dir()
    assert (
        "#3" in r.stdout + r.stderr
        and "fake gh: issue view 3 failed" in r.stdout + r.stderr
    )


def test_closed_record_sweep_is_deleted_at_the_start_of_a_single_repo_sweep(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    closed, opened = (
        _stored(tmp, "beta", "20200101-000000", 1),
        _stored(tmp, "beta", "20200102-000000", 2),
    )
    r = _single(a, env, FAKE_GH_ISSUE_STATES="1=CLOSED,2=OPEN")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(closed).exists() and Path(opened).is_dir()


def test_unanswerable_state_keeps_the_stored_sweep(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    d = _stored(tmp, "beta", "20200101-000000", 1)
    _single(a, env, FAKE_GH_ISSUE_STATE="BOGUS")
    assert Path(d).is_dir()


# --- a stored sweep outlives its record until its specs close (#1851) -----------


def _prune_with_specs(tmp, monkeypatch, record_state, open_issues=None, **extra):
    """Set up one stored sweep (record #1 of `beta`, in `record_state`) and the
    fake `gh` environment, `issue list` answering `open_issues`. Returns the
    sweep dir; the caller runs `prune_closed_sweeps`."""
    (_a,), env = _multi_fixture(tmp, ["alpha"])
    d = _stored(tmp, "beta", "20200101-000000", 1)
    for k, v in {**env, "FAKE_GH_ISSUE_STATES": f"1={record_state}", **extra}.items():
        monkeypatch.setenv(k, v)
    if open_issues is not None:
        monkeypatch.setenv("FAKE_GH_OPEN_ISSUES", json.dumps(open_issues))
    return d


def _gh_log_text(tmp):
    path = str(Path(tmp, "gh.log"))
    return Path(path).read_text() if Path(path).exists() else ""


def _spec(number, sweep_dir, line="Sweep run: {}/collection"):
    return {"number": number, "body": "## Spec\n\n" + line.format(sweep_dir) + "\n"}


SWEEP = "/x/all-audits/beta/20200101-000000"


@pytest.mark.parametrize("spec_open, kept", [(True, True), (False, False)])
def test_a_closed_record_keeps_its_sweep_exactly_while_a_spec_filed_from_it_is_open(
    tmp_path, monkeypatch, capsys, spec_open, kept
):
    """The same closed record: its linked spec listed open keeps the sweep,
    absent from the open listing (closed) deletes it."""
    tmp = str(tmp_path)
    d = _prune_with_specs(
        tmp, monkeypatch, "CLOSED", [_spec(77, SWEEP)] if spec_open else []
    )
    driver.prune_closed_sweeps(3)
    assert Path(d).is_dir() == kept
    assert ("#77" in capsys.readouterr().err) == kept
    # the lookup lists the record's own repo, not the current directory's
    assert "issue list --repo caneff/beta" in _gh_log_text(tmp)


@pytest.mark.parametrize(
    "line",
    [
        "Sweep run: {}/collection",
        "**Sweep run:** {}/collection",
        "- Sweep run: {}",
        "> Sweep run: {}/",
    ],
)
def test_a_spec_line_in_any_markdown_dress_keeps_the_sweep(tmp_path, monkeypatch, line):
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "CLOSED", [_spec(77, SWEEP, line)])
    driver.prune_closed_sweeps(3)
    assert Path(d).is_dir()


def test_a_closed_record_deletes_its_sweep_when_no_open_spec_names_it(
    tmp_path, monkeypatch
):
    tmp = str(tmp_path)
    # open issues that do not name this sweep: another sweep id, a longer id,
    # another repo, a mention outside a `Sweep run:` line, and one mid-line
    d = _prune_with_specs(
        tmp,
        monkeypatch,
        "CLOSED",
        [
            _spec(78, "/x/all-audits/beta/20200102-000000"),
            _spec(79, "/x/all-audits/beta/20200101-0000009"),
            _spec(80, "/x/all-audits/gamma/20200101-000000"),
            {"number": 81, "body": "see beta/20200101-000000 for context"},
            {"number": 82, "body": f"also note Sweep run: {SWEEP}/collection"},
        ],
    )
    driver.prune_closed_sweeps(3)
    assert not Path(d).exists()


def test_a_failed_spec_lookup_keeps_the_sweep_and_says_so(
    tmp_path, monkeypatch, capsys
):
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "CLOSED", FAKE_GH_ISSUE_LIST_EXIT="1")
    driver.prune_closed_sweeps(3)
    assert Path(d).is_dir()
    assert "fake gh: issue list failed" in capsys.readouterr().err


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        '{"a": 1}',
        '[{"number": 1}]',
        json.dumps([{"number": i, "body": ""} for i in range(1000)]),
    ],
)
def test_an_unreadable_or_full_spec_listing_keeps_the_sweep(
    tmp_path, monkeypatch, capsys, reply
):
    """A reply that is not a list of bodies, or fills the `--limit` and so may
    hide an open spec, is not 'none open'."""
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "CLOSED", FAKE_GH_OPEN_ISSUES=reply)
    driver.prune_closed_sweeps(3)
    assert Path(d).is_dir()
    assert "kept" in capsys.readouterr().err


def test_an_open_record_does_not_look_up_specs(tmp_path, monkeypatch):
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "OPEN", FAKE_GH_ISSUE_LIST_EXIT="1")
    driver.prune_closed_sweeps(3)
    assert Path(d).is_dir()
    assert "issue view 1" in _gh_log_text(tmp) and "issue list" not in _gh_log_text(tmp)


def test_single_repo_run_folders_past_three_days_are_still_pruned(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    old = str(Path(tmp, "cache", "all-audits", "run-20200101-000000"))
    Path(old).mkdir(parents=True)
    os.utime(old, (0, 0))
    r = _single(a, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(old).exists()


def _suggest_fixture(tmp, clones):
    """`clones` maps a directory name under <tmp>/src to the origin URL it
    carries; returns (roots dir, env with the fake gh on PATH)."""
    here = str(Path(__file__).absolute().parent)
    bindir, roots = str(Path(tmp, "bin")), str(Path(tmp, "src"))
    Path(bindir).mkdir(parents=True)
    Path(roots).mkdir(parents=True)
    Path(bindir, "gh").symlink_to(str(Path(here, "fake_gh_fixture.sh")))
    genv = driver.scrubbed_env()
    for dirname, url in clones.items():
        path = str(Path(roots, dirname))
        Path(path).mkdir()
        subprocess.run(["git", "init", "-q", path], check=True, env=genv)
        subprocess.run(
            ["git", "-C", path, "remote", "add", "origin", url], check=True, env=genv
        )
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "FAKE_GH_LOG": str(Path(tmp, "gh.log")),
    }
    return roots, env


def _prs(*names):
    return json.dumps([{"repository": {"nameWithOwner": n}} for n in names])


def _suggest(roots, env, **extra_env):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "suggest",
            "--roots",
            roots,
        ],
        capture_output=True,
        text=True,
        env={**env, **extra_env},
    )


def _suggested(r):
    return sorted(
        l.split(": ", 1)[1] for l in r.stdout.splitlines() if l.startswith("suggest: ")
    )


def test_suggest_lists_exactly_the_owned_repos_with_a_recent_pr_and_a_local_checkout(
    tmp_path,
):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(
        tmp,
        {
            "alpha": "https://github.com/caneff/alpha.git",
            "beta": "git@github.com:caneff/beta.git",
            "idle": "https://github.com/caneff/idle.git",
            "theirs": "https://github.com/other/theirs.git",
        },
    )
    r = _suggest(
        roots,
        env,
        FAKE_GH_PRS=_prs("caneff/alpha", "caneff/beta", "caneff/alpha", "other/theirs"),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _suggested(r) == [str(Path(roots, "alpha")), str(Path(roots, "beta"))]
    assert "search prs" in Path(env["FAKE_GH_LOG"]).read_text()


def test_suggest_lists_a_repo_with_two_checkouts_once(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(
        tmp,
        {
            "alpha": "https://github.com/caneff/alpha.git",
            "alpha-wt-9": "https://github.com/caneff/alpha",
        },
    )
    r = _suggest(roots, env, FAKE_GH_PRS=_prs("caneff/alpha"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _suggested(r) == [str(Path(roots, "alpha"))]


def test_suggest_names_a_repo_with_no_local_checkout_as_skipped(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS=_prs("caneff/alpha", "caneff/ghost"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _suggested(r) == [str(Path(roots, "alpha"))]
    assert "skipped: caneff/ghost (no local checkout)" in r.stdout.splitlines()


def test_a_checkout_whose_origin_git_cannot_read_is_skipped_and_named(tmp_path, capsys):
    """#1730 S1: a checkout `origin_slug` raises on is left out of the map,
    and the skip names it on stderr, so a failed read is never a silent "no origin"."""
    tmp = str(tmp_path)
    roots, _ = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    broken = str(Path(roots, "broken"))
    Path(broken).mkdir()
    Path(broken, ".git").write_text("gitdir: /nonexistent/repo\n")
    assert driver.local_checkouts([roots]) == {
        "caneff/alpha": str(Path(roots, "alpha"))
    }
    assert f"skipped checkout {broken}:" in capsys.readouterr().err


def test_aborted_model_with_no_logs_dir_names_only_the_reason(tmp_path, monkeypatch):
    """`logs == ""` means no logs directory. `Path("")` is the current
    directory, so without the `logs and` guard its files would be read as
    logs and their tails glued onto the failure."""
    (tmp_path / "stray.log").write_text("not a sweep log\n")
    monkeypatch.chdir(tmp_path)
    model = driver.aborted_model("sid", "sha", True, "/stored", "boom", "")
    assert model.failed == {"the sweep": "boom"}, model.failed


@pytest.fixture
def _unreadable_dir(tmp_path):
    """A directory chmod 000: `Path.exists()` and `is_dir()` on anything inside
    it raise PermissionError, where `os.path` answered False."""
    if os.geteuid() == 0:
        pytest.skip("root ignores chmod 000")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        yield locked
    finally:
        locked.chmod(0o700)


def test_load_record_in_an_unreadable_directory_is_no_cached_run(_unreadable_dir):
    assert driver.load_record(str(_unreadable_dir / "record.json")) == {}


def test_local_checkouts_skips_unreadable_directories(tmp_path, _unreadable_dir):
    """A root under an unreadable directory, and a checkout directory that
    cannot be read, are both left out: neither crashes the sweep."""
    roots = tmp_path / "roots"
    (roots / "sealed").mkdir(parents=True)
    (roots / "sealed").chmod(0)
    try:
        assert driver.local_checkouts([str(_unreadable_dir / "roots")]) == {}
        assert driver.local_checkouts([str(roots)]) == {}
    finally:
        (roots / "sealed").chmod(0o700)


def test_suggest_with_a_failed_gh_search_exits_nonzero_with_the_error_never_an_empty_list(
    tmp_path,
):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(
        roots, env, FAKE_GH_EXIT="4", FAKE_GH_STDERR="HTTP 401: bad credentials"
    )
    assert r.returncode != 0
    assert "HTTP 401: bad credentials" in r.stderr
    assert "suggest:" not in r.stdout


def test_suggest_with_an_unreadable_gh_reply_exits_nonzero(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS="not json")
    assert r.returncode != 0
    assert "suggest:" not in r.stdout
    assert "JSONDecodeError" in r.stderr and "not json" in r.stderr, r.stderr


def test_suggest_names_the_missing_field_of_a_reply_with_the_wrong_shape(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS='[{"repo": 1}]')
    assert r.returncode != 0
    assert "KeyError" in r.stderr and "repository" in r.stderr, r.stderr


def test_suggest_with_no_recent_prs_says_so_and_exits_zero(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS="[]")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no owned repo has a PR in the last 14 days" in r.stdout


def _swept_with_record(tmp, url="https://github.com/caneff/alpha/issues/42"):
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_URL=url))
    assert r.returncode == 0, r.stdout + r.stderr
    return env


def _load(env, *args):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "load",
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def test_load_rebuilds_a_working_index_from_the_issue_number_alone(tmp_path):
    tmp = str(tmp_path)
    env = _swept_with_record(tmp)
    stored_dir = str(Path(tmp, "data", "all-audits", "alpha"))
    stored = str(Path(stored_dir, next(p.name for p in Path(stored_dir).iterdir())))
    index = str(Path(stored, "collection", "index.html"))
    Path(index).unlink()  # prove the verb rebuilds it, not that --multi left one
    r = _load(env, "42")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"index: {index}" in r.stdout, r.stdout
    page = Path(index).read_text(encoding="utf-8")
    assert "dead-code" in page, page[:500]


def test_load_missing_stored_sweep_exits_nonzero_naming_the_issue_and_the_path(
    tmp_path,
):
    tmp = str(tmp_path)
    env = _swept_with_record(tmp)
    r = _load(env, "7")
    assert r.returncode != 0
    assert "#7" in r.stderr and str(Path(tmp, "data", "all-audits")) in r.stderr, (
        r.stderr
    )
    assert "audit-record.json" in r.stderr, r.stderr


def test_load_with_the_record_but_no_collection_exits_nonzero_naming_the_path(tmp_path):
    tmp = str(tmp_path)
    env = _swept_with_record(tmp)
    stored_dir = str(Path(tmp, "data", "all-audits", "alpha"))
    stored = str(Path(stored_dir, next(p.name for p in Path(stored_dir).iterdir())))
    shutil.rmtree(str(Path(stored, "collection")))
    r = _load(env, "42")
    assert r.returncode != 0
    assert "#42" in r.stderr and str(Path(stored, "collection")) in r.stderr, r.stderr


def test_load_two_repos_sharing_an_issue_number_needs_the_repo_name(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    for repo, name in ((a, "alpha"), (b, "beta")):
        r = _multi(
            [repo],
            env,
            **_record_env(
                tmp,
                [_finding(1)],
                FAKE_GH_ISSUE_URL=f"https://github.com/caneff/{name}/issues/42",
            ),
        )
        assert r.returncode == 0, r.stdout + r.stderr
    r = _load(env, "42")
    assert r.returncode != 0 and "alpha" in r.stderr and "beta" in r.stderr, r.stderr
    r = _load(env, "42", "beta")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "beta/" in r.stdout


def _stored_sweeps(tmp, name):
    root = str(Path(tmp, "data", "all-audits", name))
    return sorted(str(p) for p in Path(root).iterdir()) if Path(root).is_dir() else []


def test_stored_sweeps_are_keyed_on_the_github_name_and_pruned_in_that_repo(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["skills"])
    named = {"FAKE_GH_NAME_FOR": "skills=agent-skills"}
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], **named))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "agent-skills: swept" in r.stdout, r.stdout
    assert _stored_sweeps(tmp, "skills") == []
    (first,) = _stored_sweeps(tmp, "agent-skills")
    rec = json.loads(Path(first, "audit-record.json").read_text())
    assert rec["repo"] == "caneff/agent-skills" and rec["checkout"] == a, rec
    time.sleep(1.1)  # the sweep id is a second-resolution timestamp
    r = _multi(
        [a],
        env,
        **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="CLOSED", **named),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    views = _gh_calls(env, "issue view")
    assert views and all("--repo caneff/agent-skills" in v for v in views), views
    assert first not in _stored_sweeps(tmp, "agent-skills")


def test_two_checkouts_of_one_repo_share_its_stored_sweeps(tmp_path):
    tmp = str(tmp_path)
    (a, a2), env = _multi_fixture(tmp, ["alpha", "alpha-wt"])
    named = {"FAKE_GH_NAME_FOR": "alpha-wt=alpha"}
    r = _multi([a, a2], env, **_record_env(tmp, [_finding(1)], **named))
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        f"alpha: skipped ({a2} is caneff/alpha again, already swept from {a})"
        in r.stdout
    ), r.stdout
    assert len(_gh_calls(env, "issue create")) == 1
    r = _multi([a2], env, **_record_env(tmp, [_finding(1)], **named))
    assert (
        "alpha: triage pending (https://github.com/caneff/fake/issues/1)" in r.stdout
    ), r.stdout


def test_multi_reuses_the_staleness_cache_across_sweeps_with_no_out(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    only = ("--only", "domain-drift")
    assert _multi([a], env, *only, **_record_env(tmp, [_finding(1)])).returncode == 0
    time.sleep(1.1)
    Path(tmp, "bodies.log").write_text("")
    second = _multi(
        [a], env, *only, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="CLOSED")
    )
    assert second.returncode == 0, second.stdout + second.stderr
    starts = Path(env["FAKE_CLAUDE_STARTS"]).read_text().splitlines()
    assert len(starts) == 1, starts
    assert "[domain-drift] skipped (unchanged since" in second.stdout, second.stdout
    assert "alpha: swept -> " in second.stdout and "no audit record" in second.stdout, (
        second.stdout
    )


def test_a_sweep_stopped_by_the_guard_still_files_a_failure_record(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [], FAKE_CLAUDE_GUARD="1"))
    assert (
        r.returncode == 1
        and "alpha: failed (sweep stopped before collecting: exit 1)" in r.stdout
    ), r.stdout
    assert len(_gh_calls(env, "issue create")) == 1, r.stdout + r.stderr
    failed = _bodies(env).split("## Failed audits", 1)[1]
    assert "the sweep failed" in failed and "disable-model-invocation" in failed, (
        failed[:600]
    )


def test_a_failed_continuation_comment_keeps_every_chunk_and_names_the_unposted_ones(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    rows = [_finding(n, summary=f"S{n:03d}-" + "x" * 900) for n in range(150)]
    r = _multi([a], env, **_record_env(tmp, rows, FAKE_GH_COMMENT_EXIT="1"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "is missing continuation comments audit-record-1.md" in r.stdout, r.stdout
    (stored,) = _stored_sweeps(tmp, "alpha")
    rec = json.loads(Path(stored, "audit-record.json").read_text())
    chunks = sorted(
        f
        for f in (p.name for p in Path(stored).iterdir())
        if re.fullmatch(r"audit-record-\d+\.md", f)
    )
    assert rec["issue"] == 1 and rec["unposted"] == chunks[1:] and len(chunks) >= 2, (
        rec,
        chunks,
    )
    joined = "".join(Path(stored, c).read_text() for c in chunks)
    assert all(joined.count(f"S{n:03d}-") == 1 for n in range(150))


def test_load_keeps_the_sweeps_failure_notes_and_its_synthesis_and_runs_no_claude(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a],
        env,
        "--only",
        "dead-code,duplication",
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/42",
        ),
    )
    assert r.returncode == 1 and "issues/42" in r.stdout, r.stdout + r.stderr
    (stored,) = _stored_sweeps(tmp, "alpha")
    Path(stored, "collection", driver.SYNTHESIS_FILE).write_text("the stored synthesis")
    Path(env["FAKE_CLAUDE_STARTS"]).unlink()
    load_env = {k: v for k, v in env.items() if k != "AUDITS_NO_SYNTH"}
    r = _load(load_env, "42")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists(), "load started a claude"
    page = Path(stored, "collection", "index.html").read_text(encoding="utf-8")
    assert "FAILED: " in page and "the stored synthesis" in page, page[:800]
    assert f"checkout: {a}" in r.stdout and "repo: caneff/alpha" in r.stdout, r.stdout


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


def test_suggest_looks_under_dot_agents_by_default(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"x": "git@github.com:caneff/x.git"})
    skills = str(Path(tmp, ".agents", "skills"))
    Path(skills).mkdir(parents=True)
    subprocess.run(["git", "init", "-q", skills], check=True, env=driver.scrubbed_env())
    subprocess.run(
        [
            "git",
            "-C",
            skills,
            "remote",
            "add",
            "origin",
            "https://github.com/caneff/agent-skills.git",
        ],
        check=True,
        env=driver.scrubbed_env(),
    )
    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "suggest",
        ],
        capture_output=True,
        text=True,
        env={
            **env,
            "HOME": tmp,
            "FAKE_GH_PRS": _prs("caneff/agent-skills", "caneff/x"),
        },
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _suggested(r) == sorted([skills, str(Path(roots, "x"))]), r.stdout


def test_suggest_refuses_a_search_cut_off_at_its_limit(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {})
    r = _suggest(roots, env, FAKE_GH_PRS=_prs(*["caneff/x"] * driver.SEARCH_LIMIT))
    assert r.returncode != 0 and "cut off" in r.stderr, r.stdout + r.stderr


def test_end_to_end_multi_sweep_record_load_and_prune(tmp_path):
    """The spec's path at the subprocess seam: an owned repo is swept from
    origin/main and files its audit record, one not owned is refused before
    any audit, the record loads back by issue number, and closing it frees the
    stored sweep at the next sweep's start.

    Blind to: the live `/all-audits multi` ask and its job-run launch, the
    triage grill and `/triage`'s routing (SKILL.md prose a model follows), and
    real GitHub: every `gh` reply here is the fake's."""
    tmp = str(tmp_path)
    (a, c), env = _multi_fixture(tmp, ["alpha", "gamma"])
    url = "https://github.com/caneff/alpha/issues/42"
    r = _multi(
        [a, c],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_URL=url,
            FAKE_GH_OWNER_FOR="gamma=someoneelse",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "gamma: refused (owner is someoneelse, not caneff)" in r.stdout, r.stdout
    assert "alpha: swept -> " in r.stdout and f"audit record: {url}" in r.stdout, (
        r.stdout
    )
    assert len(_gh_calls(env, "issue create")) == 1
    assert "unused helper number 1" in _bodies(env)
    assert "gamma" not in Path(env["FAKE_CLAUDE_STARTS"]).read_text()
    loaded = _load(env, "42", "alpha")
    assert loaded.returncode == 0 and "index: " in loaded.stdout, (
        loaded.stdout + loaded.stderr
    )
    time.sleep(1.1)
    r = _multi(
        [a],
        env,
        **_record_env(
            tmp, [_finding(1)], FAKE_GH_ISSUE_URL=url, FAKE_GH_ISSUE_STATE="CLOSED"
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(_stored_sweeps(tmp, "alpha")) == 1, _stored_sweeps(tmp, "alpha")


def test_the_next_sweep_posts_the_comments_a_record_was_missing_first(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    rows = [_finding(n, summary=f"S{n:03d}-" + "x" * 900) for n in range(150)]
    assert (
        _multi([a], env, **_record_env(tmp, rows, FAKE_GH_COMMENT_EXIT="1")).returncode
        == 1
    )
    Path(tmp, "bodies.log").write_text("")
    r = _multi([a], env, **_record_env(tmp, rows))
    assert (
        "alpha: posted the missing comments of https://github.com/caneff/fake/issues/1"
        in r.stdout
    ), r.stdout
    assert "alpha: triage pending" in r.stdout, r.stdout
    (stored,) = _stored_sweeps(tmp, "alpha")
    assert json.loads(Path(stored, "audit-record.json").read_text())["unposted"] == []
    posted = _bodies(env)
    first = Path(stored, "audit-record-0.md").read_text()
    assert all((first + posted).count(f"S{n:03d}-") == 1 for n in range(150))


def test_multi_fetches_so_a_stale_clone_still_sweeps_the_newest_origin_main(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    other = str(Path(tmp, "other"))
    genv = driver.scrubbed_env()
    subprocess.run(
        ["git", "clone", "-q", str(Path(tmp, "bare-alpha")), other],
        check=True,
        env=genv,
    )
    Path(other, "new.py").write_text("n = 1\n")
    for argv in (
        ["add", "new.py"],
        [*fixture_identity.c_args(), "commit", "-q", "-m", "n"],
        ["push", "-q", "origin", "HEAD:main"],
    ):
        subprocess.run(["git", "-C", other, *argv], check=True, env=genv)
    newest = _git_out(other, "rev-parse", "HEAD")
    assert (
        _git_out(a, "rev-parse", "origin/main") != newest
    )  # the clone has not fetched it
    r = _multi([a], env, FAKE_GH_BODIES=str(Path(tmp, "bodies.log")))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"Audited commit: {newest}" in _bodies(env), _bodies(env)[:400]


# --- the multi-repo index (#1721) -- ------------------------------------------


def _multi_page_dirs(tmp):
    base = str(Path(tmp, "data", "all-audits", "multi"))
    return (
        [str(Path(base, d)) for d in sorted(p.name for p in Path(base).iterdir())]
        if Path(base).is_dir()
        else []
    )


def _page_rows(page_html):
    """{repo: (status, row html)} from the page's `<tr data-repo=..>` rows, in order."""
    rows = re.findall(
        r'<tr data-repo="([^"]+)" data-status="([^"]+)">(.*?)</tr>', page_html, re.S
    )
    return {repo: (status, body) for repo, status, body in rows}


def test_multi_page_after_repo_one_of_two_shows_it_swept_and_the_other_not_yet_run(
    tmp_path,
):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    snaps = str(Path(tmp, "snaps"))
    r = _multi(
        [a, b],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_CLAUDE_SNAPSHOT=snaps,
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/7",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    # start-1 is alpha's audit, start-2 beta's: the page as beta began.
    rows = _page_rows(Path(snaps, "start-2.html").read_text())
    assert list(rows) == ["alpha", "beta"], rows
    assert rows["alpha"][0] == "swept" and rows["beta"][0] == "not yet run", rows
    (stored,) = [
        str(Path(tmp, "data", "all-audits", "alpha", d))
        for d in (p.name for p in Path(tmp, "data", "all-audits", "alpha").iterdir())
    ]
    (page_dir,) = _multi_page_dirs(tmp)
    hrefs = re.findall(r'href="([^"]+)"', rows["alpha"][1])
    resolved = [
        os.path.normpath(str(Path(page_dir, h)))
        for h in hrefs
        if not h.startswith("http")
    ]
    assert str(Path(stored, "collection", "index.html")) in resolved, hrefs
    assert str(Path(stored, "collection", "dead-code", "report.html")) in resolved, (
        hrefs
    )
    assert "https://github.com/caneff/alpha/issues/7" in hrefs, hrefs


def test_multi_page_marks_a_failed_audit_beside_the_report_of_one_that_ran(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a], env, "--only", "dead-code,duplication", **_record_env(tmp, [_finding(1)])
    )
    assert r.returncode == 1, r.stdout + r.stderr  # duplication writes no manifest
    (page_dir,) = _multi_page_dirs(tmp)
    status, row = _page_rows(Path(page_dir, "index.html").read_text())["alpha"]
    assert status == "failed", row
    items = dict(re.findall(r"<li>(?:<a [^>]*>)?([\w-]+)(.*?)</li>", row))
    assert "FAILED: no manifest" in items["duplication"], items
    assert "FAILED" not in items["dead-code"], items


def test_multi_opens_only_its_own_page_once_at_the_end(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    opened, opener_env = _fake_openers(str(Path(tmp, "bin")))
    r = _multi([a, b], env, **_record_env(tmp, [_finding(1)], **opener_env))
    assert r.returncode == 0, r.stdout + r.stderr
    (page_dir,) = _multi_page_dirs(tmp)
    page = str(Path(page_dir, "index.html"))
    assert _pages_opened(opened) == [page]
    assert r.stdout.rstrip().splitlines()[-1] == f"index: {page}", r.stdout[-400:]


def test_a_single_repo_sweep_still_opens_its_own_index(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    opened, opener_env = _fake_openers(str(Path(tmp, "bin")))
    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "sweep",
            a,
            "--only",
            "dead-code",
            "--out",
            str(Path(tmp, "out")),
        ],
        capture_output=True,
        text=True,
        env={**env, **opener_env},
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _pages_opened(opened) == [str(Path(tmp, "out", "collection", "index.html"))]


def _multi_index(env, *args):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "multi-index",
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def test_multi_index_rebuilds_the_page_byte_identically_and_runs_no_claude(tmp_path):
    tmp = str(tmp_path)
    (a, b, c), env = _multi_fixture(tmp, ["alpha", "beta", "gamma"])
    r = _multi(
        [a, b, c],
        env,
        "--only",
        "dead-code,duplication",
        **_record_env(tmp, [_finding(1)], FAKE_GH_OWNER_FOR="beta=someoneelse"),
    )
    (page_dir,) = _multi_page_dirs(tmp)
    page = str(Path(page_dir, "index.html"))
    before = Path(page).read_bytes()
    assert list(_page_rows(before.decode())) == ["alpha", "beta", "gamma"], r.stdout
    Path(page).unlink()
    starts = Path(env["FAKE_CLAUDE_STARTS"]).read_text()
    rebuilt = _multi_index(env, Path(page_dir).name)
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr
    assert f"index: {page}" in rebuilt.stdout
    assert Path(page).read_bytes() == before
    assert Path(env["FAKE_CLAUDE_STARTS"]).read_text() == starts


def test_multi_index_without_a_state_file_rebuilds_from_the_stored_sweeps(tmp_path):
    """A pass started before state.json existed (sweep 20261113-082113)."""
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    _multi(
        [a, b],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_OWNER_FOR="alpha=someoneelse",
            FAKE_GH_ISSUE_URL="https://github.com/caneff/beta/issues/9",
        ),
    )
    (page_dir,) = _multi_page_dirs(tmp)
    shutil.rmtree(page_dir)
    r = _multi_index(env, Path(page_dir).name)
    assert r.returncode == 0, r.stdout + r.stderr
    rows = _page_rows(Path(page_dir, "index.html").read_text())
    assert list(rows) == ["beta"], rows  # the refused repo left no stored sweep
    assert (
        rows["beta"][0] == "swept"
        and "https://github.com/caneff/beta/issues/9" in rows["beta"][1]
    )


def test_multi_index_with_nothing_stored_or_a_bad_id_exits_nonzero(tmp_path):
    tmp = str(tmp_path)
    _, env = _multi_fixture(tmp, [])
    r = _multi_index(env, "20990101-000000")
    assert (
        r.returncode == 1 and "20990101-000000" in r.stderr and "state.json" in r.stderr
    ), r.stderr
    r = _multi_index(env, "../alpha")
    assert r.returncode == 1 and "not a sweep id" in r.stderr, r.stderr


def _old_multi_page(tmp, sweep_id):
    d = str(Path(tmp, "data", "all-audits", "multi", sweep_id))
    Path(d).mkdir(parents=True)
    Path(d, "index.html").write_text("<html></html>")
    os.utime(d, (0, 0))
    return d


def test_an_old_multi_page_is_kept_while_a_stored_sweep_it_links_lives_and_deleted_after(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    linked = _old_multi_page(tmp, "20200102-000000")
    _stored(tmp, "beta", "20200102-000000", 2)  # open record: the stored sweep stays
    orphan = _old_multi_page(tmp, "20200101-000000")
    r = _single(a, env, FAKE_GH_ISSUE_STATES="2=OPEN")
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(linked).is_dir() and not Path(orphan).exists(), r.stderr


def test_a_multi_page_folder_is_never_read_as_a_stored_sweep(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    d = _old_multi_page(tmp, "20200102-000000")
    _stored(tmp, "beta", "20200102-000000", 2)
    # A record file under multi/ would be pruned as a closed sweep if it were read as one.
    Path(d, "audit-record.json").write_text(
        json.dumps({"issue": 1, "url": "https://github.com/caneff/multi/issues/1"})
    )
    r = _single(a, env, FAKE_GH_ISSUE_STATES="1=CLOSED,2=OPEN")
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(d).is_dir()
    assert "issue view 1 " not in Path(env["FAKE_GH_LOG"]).read_text()


def test_a_repo_named_multi_is_refused_before_any_claude_starts(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["multi"])
    r = _multi([a], env)
    assert "multi: refused (a repo named `multi` collides" in r.stdout, (
        r.stdout + r.stderr
    )
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()


def test_multi_page_marks_an_audit_reused_as_unchanged_with_its_sha(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    only = ("--only", "domain-drift", "--out", str(Path(tmp, "out")))
    assert _multi([a], env, *only, **_record_env(tmp, [_finding(1)])).returncode == 0
    time.sleep(1.1)  # the sweep id is a second-resolution timestamp
    r = _multi(
        [a], env, *only, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="CLOSED")
    )
    assert r.returncode == 0, r.stdout + r.stderr
    _, second = _multi_page_dirs(tmp)
    _, row = _page_rows(Path(second, "index.html").read_text())["alpha"]
    sha = _git_out(a, "rev-parse", "origin/main")[:8]
    assert re.search(
        rf'>domain-drift</a> <em class="mark-unchanged">unchanged since {sha}</em>', row
    ), row


def _rebuild_without_state(tmp, env):
    """Drop the pass's page folder, state.json with it, and rebuild: the rows
    of a pass that recorded none."""
    (page_dir,) = _multi_page_dirs(tmp)
    shutil.rmtree(page_dir)
    r = _multi_index(env, Path(page_dir).name)
    page = str(Path(page_dir, "index.html"))
    return r, _page_rows(Path(page).read_text()) if Path(page).is_file() else {}


def test_multi_index_refuses_a_corrupt_state_file_never_renders_it_as_no_repos(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _multi([a], env, **_record_env(tmp, [_finding(1)]))
    (page_dir,) = _multi_page_dirs(tmp)
    state = str(Path(page_dir, "state.json"))
    for broken in (
        '{"sweep_id": "x", "repos": [',
        '{"repos": [{"label": "alpha", "bogus": 1}]}',
    ):
        Path(state).write_text(broken)
        r = _multi_index(env, Path(page_dir).name)
        assert r.returncode == 1 and state in r.stderr, r.stdout + r.stderr
        assert "index:" not in r.stdout and "Traceback" not in r.stderr, (
            r.stdout + r.stderr
        )


def test_fallback_row_of_a_sweep_with_a_failed_audit_is_failed_naming_it(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _multi(
        [a], env, "--only", "dead-code,duplication", **_record_env(tmp, [_finding(1)])
    )
    r, rows = _rebuild_without_state(tmp, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        rows["alpha"][0] == "failed"
        and "1 audit(s) failed: duplication" in rows["alpha"][1]
    ), rows


def test_fallback_row_of_a_corrupt_sweep_state_is_failed_and_its_marks_unknown(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _multi([a], env, **_record_env(tmp, [_finding(1)]))
    (stored,) = _stored_sweeps(tmp, "alpha")
    Path(stored, "sweep-state.json").write_text("{not json")
    r, rows = _rebuild_without_state(tmp, env)
    assert r.returncode == 0, r.stdout + r.stderr
    status, row = rows["alpha"]
    assert status == "failed" and "sweep-state.json unreadable" in row, row
    assert "marks unknown" in row, row


def test_fallback_row_of_a_sweep_whose_record_misses_comments_is_failed(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    rows = [_finding(n, summary=f"S{n:03d}-" + "x" * 400) for n in range(150)]
    _multi([a], env, **_record_env(tmp, rows, FAKE_GH_COMMENT_EXIT="1"))
    r, page_rows = _rebuild_without_state(tmp, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        page_rows["alpha"][0] == "failed" and "misses comments" in page_rows["alpha"][1]
    ), page_rows


def test_a_page_that_cannot_be_written_is_named_and_every_repo_is_still_swept(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    Path(tmp, "data", "all-audits").mkdir(parents=True)
    # a file where the folder goes
    Path(tmp, "data", "all-audits", "multi").write_text("")
    r = _multi([a, b], env, **_record_env(tmp, [_finding(1)]))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "alpha: swept" in r.stdout and "beta: swept" in r.stdout, r.stdout + r.stderr
    assert "multi-repo index not written" in r.stderr, r.stderr


def test_a_multi_pass_prints_exactly_one_index_line_and_it_is_the_page(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    r = _multi([a, b], env, **_record_env(tmp, [_finding(1)]))
    (page_dir,) = _multi_page_dirs(tmp)
    lines = [l for l in r.stdout.splitlines() if l.startswith("index: ")]
    assert lines == [f"index: {Path(page_dir, 'index.html')!s}"], r.stdout


def _git_init_tracking(path, *files):
    """`git init` `path` and track `files` (created empty), uncommitted."""
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", path, "init", "-q"], check=True, env=env)
    for f in files:
        Path(path, f).write_text("")
    if files:
        subprocess.run(["git", "-C", path, "add", *files], check=True, env=env)


def _js_repo_sweep(tmp_path, only, **extra_env):
    """A sweep of a repo whose only tracked source is `app.js`. A stray
    untracked `stray.py` sits beside it: untracked files are no evidence of
    the repo's language (#1751), so it must not make the audits applicable."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    _git_init_tracking(tmp, "app.js")
    (tmp_path / "tmp" / "stray.py").write_text("")
    starts = str(tmp_path / "starts")
    Path(starts).write_text("")
    r = _sweep_with_fake_claude(
        tmp, cache_dir, bin_dir, only, FAKE_CLAUDE_STARTS=starts, **extra_env
    )
    return tmp, r, Path(starts).read_text()


def test_an_audit_of_none_of_a_repos_languages_is_not_applicable(tmp_path):
    """#1751: docstring-coverage reads only Python (dead-code and type-tightness
    read JavaScript too, #2074, #2075). On a repo of `.js` files the sweep never
    starts it: it gets a manifest saying "not applicable: JavaScript", and the
    index shows that apart from a clean pass. The fake `claude` writes nothing
    for it, so a run that did start it would fail with "no manifest"."""
    tmp, r, started = _js_repo_sweep(tmp_path, "docstring-coverage,duplication")
    assert "[docstring-coverage] FAILED" not in r.stdout, r.stdout
    assert "/duplication" in started
    assert "/docstring-coverage" not in started, started
    manifest = json.loads(
        Path(tmp, "out", "manifests", "docstring-coverage", "manifest.json").read_text()
    )
    assert manifest["not_applicable"] == "JavaScript" and manifest["count"] == 0, (
        manifest
    )
    assert manifest["headline"] == "not applicable: JavaScript"
    index = Path(tmp, "out", "collection", "index.html").read_text()
    assert index.count("NOT APPLICABLE: JavaScript") == 1, index


def test_the_smoke_audit_is_the_first_that_starts_claude(tmp_path):
    """The smoke test proves the `-p` guard lets an audit through, so it must
    be an audit that starts `claude`: docstring-coverage comes first but is not
    applicable here, so duplication is the smoke audit."""
    _, r, _ = _js_repo_sweep(
        tmp_path, "docstring-coverage,duplication"
    )  # the fake duplication fails: no manifest
    assert "== smoke test: duplication ==" in r.stdout, r.stdout


def test_a_sweep_where_no_audit_starts_claude_claims_no_smoke_test(tmp_path):
    """Nothing started, so nothing proved the guard: no "smoke test passed"."""
    _, r, started = _js_repo_sweep(tmp_path, "docstring-coverage")
    assert r.returncode == 0, r.stdout + r.stderr
    assert started == "", started
    assert "smoke test passed" not in r.stdout and "== smoke test:" not in r.stdout, (
        r.stdout
    )
    assert "no smoke test: no planned audit starts claude" in r.stdout, r.stdout


def test_not_applicable_survives_an_index_rebuild_and_its_report_finds_its_assets(
    tmp_path,
):
    """The status lives in the collection, so `index --out` (and `load`, which
    collects the same way) still shows it rather than an empty Status that
    reads as a clean pass; the collected report links the collection's assets."""
    tmp, r, _ = _js_repo_sweep(tmp_path, "docstring-coverage")
    assert r.returncode == 0, r.stdout + r.stderr
    out = str(Path(tmp, "out"))
    rebuilt = _run_driver("index", tmp, "--out", out)
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr
    index = Path(out, "collection", "index.html").read_text()
    assert (
        "<td>docstring-coverage</td>" in index and "NOT APPLICABLE: JavaScript" in index
    ), index
    report_dir = str(Path(out, "collection", "docstring-coverage"))
    hrefs = re.findall(
        r'(?:href|src)="([^"]+)"',
        Path(report_dir, "report.html").read_text(),
    )
    assert hrefs and all(Path(report_dir, h).is_file() for h in hrefs), hrefs


def test_a_failed_no_tests_probe_with_given_modules_keeps_its_cause(
    tmp_path, monkeypatch, capsys
):
    """With `--modules` the run goes on when planning fails, but the cause is
    printed and recorded, never reduced to a bare "probe failed"."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py"])
    monkeypatch.setenv("XDG_CACHE_HOME", tmp)

    def boom(*args, **kwargs):
        raise RuntimeError("boom-cause")

    monkeypatch.setattr(driver.mutation_run, "run", boom)
    monkeypatch.setattr(
        driver, "_guarded_mutation_module", lambda repo, module, run: None
    )
    out = str(Path(tmp, "out"))
    driver.mutation_mode(repo, ["m.py"], out)
    assert "boom-cause" in capsys.readouterr().err
    data = json.loads(Path(out, "collection", "mutation-no-tests.json").read_text())
    assert "boom-cause" in data["error"], data


def test_a_corrupt_mutation_log_is_not_counted_as_measured_on_the_main_index(tmp_path):
    """The sub-index shows the module CORRUPT; the main index must agree: not
    measured, and its tally's survivors not added."""
    tmp = str(tmp_path)
    for module, text in (("solver.py", "{not json\n"), ("oracle.py", "")):
        d = str(Path(tmp, "collection", module))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text("<html>x</html>")
        row = {
            "extra": {"killed_count": 8, "survived_count": 2, "no_coverage_count": 1}
        }
        Path(d, "findings.jsonl").write_text(text + json.dumps(row) + "\n")
    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    index = Path(tmp, "collection", "index.html").read_text()
    assert "1 modules measured, 3 total survivors, 1 CORRUPT" in index, index


def test_git_state_of_a_non_repo_is_dirty_never_clean(tmp_path):
    """#1778: a `git status` that failed is no answer; it must force a run, not read as clean."""
    assert driver.git_state(str(tmp_path), None) == {"dirty": True, "changed_files": []}


def _load_module(name, path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mechanism_audit_is_in_the_default_sweep_and_not_the_short_one(tmp_path):
    """A default sweep plans mechanism-audit ungated and unconditionally, on
    a repo with no Python too; `--short` leaves it out (#1364)."""
    from audits_data import AUDITS, SHORT_SET

    entry = next(a for a in AUDITS if a["name"] == "mechanism-audit")
    assert (entry["gated"], entry["short"], entry["languages"]) == (False, False, [])
    assert not any("python_only" in a for a in AUDITS)
    assert "mechanism-audit" not in SHORT_SET

    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    env = driver.scrubbed_env()
    subprocess.run(["git", "-C", repo, "init", "-q"], check=True, env=env)
    Path(repo, "app.js").write_text("export const a = 1;\n")
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    plan = driver.plan_sweep(
        repo, list(driver.AUDIT_NAMES), force=False, base=cache_dir
    )
    assert "docstring-coverage" in plan.not_applicable, "setup: this repo has no Python"
    assert not {"dead-code", "type-tightness", "error-handling"} & set(
        plan.not_applicable
    ), "all three read JavaScript (#2074, #2075, #2161)"
    assert {"mechanism-audit", "error-handling"} <= set(plan.to_run)

    (py_repo,) = _mkdirs(tmp_path, "py_repo")
    subprocess.run(["git", "init", "-q", py_repo], check=True, env=env)
    Path(py_repo, "app.py").write_text("A = 1\n")
    subprocess.run(["git", "-C", py_repo, "add", "."], check=True, env=env)
    py_plan = driver.plan_sweep(
        py_repo, list(driver.AUDIT_NAMES), force=True, base=cache_dir
    )
    assert set(py_plan.not_applicable) <= {"polish-audit", "ci-downloads"}, (
        "a Python repo is in every listed audit's languages; polish-audit is "
        "ruled by repo name (#2082) and ci-downloads by its .github/ folder "
        "(#2053), and this fixture has neither an origin nor that folder"
    )
    assert {"dead-code", "type-tightness", "docstring-coverage"} <= set(py_plan.to_run)
    assert "mechanism-audit" not in plan.not_applicable


def test_a_sweep_runs_mechanism_audit_over_the_seeded_fixture_and_its_findings_validate(
    tmp_path,
):
    """The three seeded rules go through the real driver with the fake
    `claude`: the audit starts, its log lands in the collection, and every
    row parses under mechanism-audit's own validation."""
    here = str(Path(__file__).absolute().parent)
    mech = str(Path(here, "..", "mechanism-audit"))
    audit = _load_module("mechanism_audit_audit", str(Path(mech, "audit.py")))
    findings_log = audit.findings_log

    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    repo = str(Path(tmp, "repo"))
    shutil.copytree(str(Path(mech, "fixtures", "sample")), repo)
    seeded = str(Path(mech, "fixtures", "findings.jsonl"))
    starts = str(Path(tmp, "starts.log"))
    r = _sweep_with_fake_claude(
        repo,
        cache_dir,
        bin_dir,
        "mechanism-audit",
        FAKE_CLAUDE_FINDINGS_FILE=seeded,
        FAKE_CLAUDE_STARTS=starts,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[mechanism-audit] done" in r.stdout, r.stdout
    assert Path(starts).read_text().startswith("/mechanism-audit "), Path(
        starts
    ).read_text()

    logs = [
        str(Path(d, f))
        for d, _, fs in os.walk(str(Path(repo, "out", "collection")))
        for f in fs
        if f == "findings.jsonl"
    ]
    assert len(logs) == 1, logs
    log = findings_log.read(logs[0])
    assert log.corrupt == [] and len(log.rows) == 3
    assert audit.validate(log.rows) == []
    assert sorted(r["category"] for r in log.rows) == [
        "has-mechanism",
        "never-reached",
        "no-mechanism",
    ]


# --- sweep numbers (#2081) -----------------------------------------------------


def _push_file(repo, name, text):
    Path(repo, name).write_text(text)
    _git_out(repo, "add", ".")
    _git_out(repo, *fixture_identity.c_args(), "commit", "-q", "-m", f"add {name}")
    _git_out(repo, "push", "-q", "origin", "main")


def _numbers_sweep(a, env, tmp, clone, returncode=0):
    """One sweep of `a` with the fake duplication and crap-audit; returns
    its stored collection."""
    crap = _findings_file(
        tmp,
        [
            {
                "file": "m.py",
                "line": 1,
                "summary": "fn scores CRAP 31.0",
                "extra": {"crap": 31.0},
            }
        ],
        "crap.jsonl",
    )
    extra = {"SWEEP_NO_SEAM": "1", "FAKE_CLAUDE_FINDINGS_FILE": crap}
    if clone is not None:
        extra["FAKE_CLAUDE_CLONE_PERCENT"] = clone
    r = _multi(
        [a], env, "--only", "duplication,crap-audit", "--force", **extra
    )  # the first sweep filed a record, still open
    assert r.returncode == returncode, r.stdout + r.stderr
    base = str(Path(tmp, "data", "all-audits", "alpha"))
    return str(
        Path(base, sorted(p.name for p in Path(base).iterdir())[-1], "collection")
    )


def test_two_sweeps_the_second_index_shows_each_change_and_the_first_shows_none(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _push_file(a, "mod.py", "x = 1\n")
    first = Path(_numbers_sweep(a, env, tmp, "4"), "index.html").read_text()
    assert "Sweep numbers" in first and "Tracked lines, Python" in first
    assert "Change since the last sweep" not in first
    time.sleep(1.1)  # the sweep id is the second it started in
    _push_file(a, "more.py", "y = 2\nz = 3\n")
    second = Path(_numbers_sweep(a, env, tmp, "6"), "index.html").read_text()
    assert "Change since the last sweep" in second
    row = lambda label: re.search(
        rf"<tr><td>{re.escape(label)}</td><td>[^<]*</td><td>([^<]*)</td>", second
    ).group(1)
    assert row("Tracked lines, Python") == "+2"
    assert row("Clone percentage") == "+2%"
    assert row("Ten worst CRAP scores") == "worst score no change"
    assert row("Full-seam seconds").startswith("not comparable")


def test_a_number_whose_audit_did_not_run_is_shown_missing_not_zero(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    collection = _numbers_sweep(
        a, env, tmp, None, returncode=1
    )  # duplication writes no manifest: a failed audit
    page = Path(collection, "index.html").read_text()
    assert re.search(
        r"<td>Clone percentage</td><td>missing: duplication did not run this sweep</td>",
        page,
    ), page
    assert "<td>Clone percentage</td><td>0" not in page
    assert json.loads(Path(collection, "sweep-numbers.json").read_text())["numbers"][
        "clone_percent"
    ]["missing"]


STORED_NUMBERS = {
    "numbers": {
        "lines": {"Python": 12345},
        "tests": 777,
        "seam_seconds": 9.5,
        "seam_load": 1.5,
        "clone_percent": 3.0,
        "worst_crap": [],
    },
    "previous": None,
}


def _store_numbers(collection):
    path = str(Path(collection, "sweep-numbers.json"))
    Path(path).write_text(json.dumps(STORED_NUMBERS))
    return path


def _shows_the_stored_numbers(page):
    return (
        "<td>Tests</td><td>777</td>" in page
        and "<td>Tracked lines, Python</td><td>12345</td>" in page
    )


def test_load_shows_the_stored_numbers_and_recomputes_none(tmp_path):
    """C11: `load` reads the stored sweep's `sweep-numbers.json`; a recompute
    would read the record's `owner/name`, no checkout, and show missing."""
    tmp = str(tmp_path)
    env = _swept_with_record(tmp)
    stored_dir = str(Path(tmp, "data", "all-audits", "alpha"))
    collection = str(
        Path(stored_dir, next(p.name for p in Path(stored_dir).iterdir()), "collection")
    )
    path = _store_numbers(collection)
    r = _load(env, "42")
    assert r.returncode == 0, r.stdout + r.stderr
    page = Path(collection, "index.html").read_text(encoding="utf-8")
    assert _shows_the_stored_numbers(page), page
    assert json.loads(Path(path).read_text()) == STORED_NUMBERS


def test_index_shows_the_stored_numbers_and_runs_no_seam(tmp_path):
    """C12: `index` over a fixture repo whose seam would leave a mark and
    whose files would count differently: the stored numbers are shown as
    they were, unchanged on disk, and the seam never runs."""
    out = str(tmp_path / "out")
    Path(out, "collection").mkdir(parents=True)
    path = _store_numbers(str(Path(out, "collection")))
    repo = _index_repo(out)
    Path(repo, "AGENTS.md").write_text(
        "## End-to-end seam\n\n- **Seam**: `touch seam-ran`\n"
    )
    Path(repo, "a_test.py").write_text("def test_a():\n    pass\n")
    subprocess.run(["git", "init", "-q", repo], check=True, env=driver.scrubbed_env())
    subprocess.run(
        ["git", "-C", repo, "add", "."], check=True, env=driver.scrubbed_env()
    )
    r = _run_index(out)
    assert r.returncode == 0, r.stdout + r.stderr
    page = Path(out, "collection", "index.html").read_text(encoding="utf-8")
    assert _shows_the_stored_numbers(page), page
    assert json.loads(Path(path).read_text()) == STORED_NUMBERS
    assert not Path(repo, "seam-ran").exists()


def test_an_only_sweep_never_times_the_seam(tmp_path):
    """S7: the full seam is timed only on a default sweep; `--only` shows it
    missing with that reason, and the declared seam never starts."""
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    mark = str(Path(tmp, "seam-ran"))
    _push_file(a, "AGENTS.md", f"## End-to-end seam\n\n- **Seam**: `touch {mark}`\n")
    r = _multi([a], env, "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    base = str(Path(tmp, "data", "all-audits", "alpha"))
    collection = str(
        Path(base, sorted(p.name for p in Path(base).iterdir())[-1], "collection")
    )
    seam = json.loads(Path(collection, "sweep-numbers.json").read_text())["numbers"][
        "seam_seconds"
    ]
    assert isinstance(seam, dict) and "--only or --short" in seam["missing"], seam
    assert not Path(mark).exists()


def test_the_audit_record_carries_the_numbers_with_the_change(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _numbers_sweep(a, env, tmp, "4")
    time.sleep(1.1)
    _push_file(a, "more.py", "y = 2\n")
    rows = [_finding(1)]
    r = _multi(
        [a],
        env,
        "--only",
        "dead-code,duplication",
        "--force",
        **_record_env(tmp, rows, SWEEP_NO_SEAM="1", FAKE_CLAUDE_CLONE_PERCENT="4"),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    body = _bodies(env)
    section = body.split("## Sweep numbers", 1)[1].split("\n## ", 1)[0]
    assert "| Number | This sweep | Change since the last sweep |" in section
    assert "| Tracked lines, Python | " in section and "| +1 |" in section
    assert "Clone percentage | 4% | no change |" in section


def test_ci_downloads_is_planned_only_for_a_repo_with_a_github_folder(tmp_path):
    """A repo with no `.github/` has no CI step to read, so ci-downloads is
    reported not applicable there, never run to a clean "nothing" (#2053)."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    subprocess.run(
        ["git", "-C", repo, "init", "-q"], check=True, env=driver.scrubbed_env()
    )
    plan = driver.plan_sweep(repo, ["ci-downloads"], force=False, base=cache_dir)
    assert plan.to_run == ["ci-downloads"]
    assert plan.not_applicable == {"ci-downloads": "no .github/"}

    Path(repo, ".github").mkdir()
    plan = driver.plan_sweep(repo, ["ci-downloads"], force=False, base=cache_dir)
    assert plan.not_applicable == {}


def test_the_skill_states_the_size_of_the_audits_data_and_performance_is_long():
    """all-audits/SKILL.md names the set's size in words, in its description
    and its `## The set` heading; adding an audit to the data without that
    count leaves the skill describing a smaller set. `performance` runs suites
    and repeated timings, so it stays out of the short set (#2012)."""
    from audits_data import AUDITS, SHORT_SET

    words = {
        15: "fifteen",
        16: "sixteen",
        17: "seventeen",
        18: "eighteen",
        19: "nineteen",
        20: "twenty",
    }
    word = words[len(AUDITS)]
    skill = Path(Path(__file__).absolute().parent, "SKILL.md").read_text()
    assert f"## The set — {word} skills" in skill
    assert f"{word} audit skills in parallel" in skill
    assert "performance" not in SHORT_SET
    perf = next(a for a in AUDITS if a["name"] == "performance")
    assert perf["languages"] == [], "performance reads any language (#2012 P1a)"


def test_the_skills_sweep_launch_line_runs_with_no_time_limit():
    """#2339: all-audits/SKILL.md § Run gives the in-session launch whole.
    It starts with `job-run`, so the background-job hook does not wrap it a
    second time under the 3600 s default; it lifts that limit, raises the
    memory cap its parallel audits share (#2367); and `driver.py` accepts the
    arguments it names."""
    skill = Path(Path(__file__).absolute().parent, "SKILL.md").read_text()
    run = skill.split("\n## Run\n")[1].split("\n## ")[0]
    spans = [" ".join(s.split()) for s in re.findall(r"`([^`]+)`", run)]
    [line] = [s for s in spans if s.startswith("job-run --name all-audits-<repo> ")]
    wrapper, command = line.split(" -- ")
    assert wrapper.split()[3:] == ["--timeout", "0", "--memory", "12G"]
    env, jobs, python, script, *args = command.split()
    assert (env, jobs, python) == ("env", "SWEEP_JOBS=<k>", "python3")
    assert script == "~/.agents/skills/all-audits/driver.py"
    assert args == ["sweep", "[--short]", "<repo>"]
    parsed = driver._parser().parse_args(["sweep", "--short", "/some/repo"])
    assert (parsed.short, parsed.repo) == (True, "/some/repo")


def test_a_sweep_writes_the_audits_it_starts_for_an_audit_that_waits(tmp_path):
    """performance waits on crap-audit's suite run only when the sweep starts
    crap-audit: `<run>/plan.json` names the audits started (#2012)."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    r = _sweep_with_fake_claude(tmp, cache_dir, bin_dir, "duplication,performance")
    plan = json.loads(Path(tmp, "out", driver.PLAN_FILE).read_text())
    assert sorted(plan["spawned"]) == ["duplication", "performance"], (plan, r.stdout)


POLISH_REPOS = [
    "sudokupad-scripts",
    "penpa-edit",
    "twitch-rules-scroller",
    "sudokumaker-custom-constraints",
]


def _origin_repo(tmp_path, dirname, remote_name):
    """A repo at `dirname` tracking `app.js`, its origin `caneff/<remote_name>`."""
    (path,) = _mkdirs(tmp_path, dirname)
    _git_init_tracking(path, "app.js")
    subprocess.run(
        [
            "git",
            "-C",
            path,
            "remote",
            "add",
            "origin",
            f"https://github.com/caneff/{remote_name}.git",
        ],
        check=True,
        env=driver.scrubbed_env(),
    )
    return path


def test_polish_audit_is_planned_on_a_named_repo_and_not_applicable_elsewhere(tmp_path):
    """#2082: a repo whose origin is one of `polish-audit`'s `repos` plans it;
    any other reports it not applicable with the repo's name, and a checkout
    with no origin is never planned on a guess, and says git could not read
    one rather than naming a cause nobody checked. The checkout's own
    directory name is not what matches (a sweep runs in a scratch worktree)."""
    (cache_dir,) = _mkdirs(tmp_path, "cache_dir")
    for name in POLISH_REPOS:
        repo = _origin_repo(tmp_path, f"wt-{name}", name)
        plan = driver.plan_sweep(repo, ["polish-audit"], force=True, base=cache_dir)
        assert plan.to_run == ["polish-audit"] and plan.not_applicable == {}, name
    other = _origin_repo(tmp_path, "penpa-edit-copy", "agent-skills")
    plan = driver.plan_sweep(other, ["polish-audit"], force=True, base=cache_dir)
    assert "agent-skills" in plan.not_applicable["polish-audit"], plan
    (bare,) = _mkdirs(tmp_path, "penpa-edit")
    _git_init_tracking(bare, "app.js")
    plan = driver.plan_sweep(bare, ["polish-audit"], force=True, base=cache_dir)
    assert "could not read" in plan.not_applicable["polish-audit"], plan


def test_a_sweep_starts_polish_audit_on_a_named_repo_only(tmp_path):
    """#2082 through the driver and the fake `claude`: the named repo starts
    `/polish-audit`; the other gets a not-applicable manifest and no start."""
    (cache_dir, bin_dir) = _mkdirs(tmp_path, "cache_dir", "bin_dir")
    for dirname, remote, starts_polish in (
        ("named", "penpa-edit", True),
        ("other", "agent-skills", False),
    ):
        repo = _origin_repo(tmp_path, dirname, remote)
        starts = str(tmp_path / f"starts-{dirname}")
        Path(starts).write_text("")
        r = _sweep_with_fake_claude(
            repo, cache_dir, bin_dir, "polish-audit", FAKE_CLAUDE_STARTS=starts
        )
        assert ("/polish-audit" in Path(starts).read_text()) is starts_polish, r.stdout
        if not starts_polish:
            assert "[polish-audit] not applicable" in r.stdout, r.stdout
            manifest = json.loads(
                Path(
                    repo, "out", "manifests", "polish-audit", "manifest.json"
                ).read_text()
            )
            assert manifest["not_applicable"].startswith("repo agent-skills"), manifest


def test_a_default_sweep_never_invokes_an_opt_in_lens(tmp_path):
    """#2082: polish-audit is in the default sweep (not the short set), and its
    sweep prompt names the read-only lenses only, with no `driven` or `designer`
    (#2230) argument the skill would take as the opt-in."""
    from audits_data import SHORT_SET

    assert "polish-audit" in driver.AUDIT_NAMES and "polish-audit" not in SHORT_SET
    (cache_dir, bin_dir) = _mkdirs(tmp_path, "cache_dir", "bin_dir")
    repo = _origin_repo(tmp_path, "named", "penpa-edit")
    prompts = str(tmp_path / "prompts")
    Path(prompts).write_text("")
    _sweep_with_fake_claude(
        repo, cache_dir, bin_dir, "polish-audit", FAKE_CLAUDE_PROMPTS=prompts
    )
    prompt = Path(prompts).read_text()
    assert prompt.startswith(f"/polish-audit {repo}\n"), prompt
    assert (
        "The driven and designer lenses are opt-in by name and neither ever runs "
        "in a sweep: do not run them."
    ) in prompt, prompt


def test_the_repo_check_cli_answers_by_exit_code(tmp_path):
    """The skill's step 1: `auditlib.py --repo-applicable` exits 0 on a named
    repo, 3 on another, and 1 for an audit that lists no repos."""
    script = str(Path(Path(__file__).absolute().parent, "harness", "auditlib.py"))
    named = _origin_repo(tmp_path, "named", "penpa-edit")
    other = _origin_repo(tmp_path, "other", "agent-skills")

    def run(audit, repo):
        return subprocess.run(
            [sys.executable, script, "--repo-applicable", audit, repo],
            capture_output=True,
            text=True,
        )

    r = run("polish-audit", named)
    assert (r.returncode, r.stdout) == (0, "applicable\n"), r
    r = run("polish-audit", other)
    assert r.returncode == 3 and r.stdout.startswith(
        "not applicable: repo agent-skills"
    ), r
    r = run("dead-code", named)
    assert r.returncode == 1 and "dead-code lists no repos" in r.stderr, r
