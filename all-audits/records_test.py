"""Tests for the sweep driver: records."""

import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "common"))
import fixture_identity
import mutation_run
import procs
import records
import staleness
from driver_testlib import (  # noqa: F401
    _init_git_repo,
    _leaked_git_env,
    _mkdirs,
    _sandboxed_home,
    _unreadable_dir,
)


def test_init_git_repo_ignores_leaked_git_dir(tmp_path):
    """_init_git_repo must write only inside its own temp dir even when
    the caller's shell leaked GIT_DIR/GIT_WORK_TREE pointing at a real
    repo — regression witness for the 2026-09-07 incident, where a leaked
    GIT_DIR made `git init` on a /tmp path silently reinitialize that other
    repo instead and rewrite its .git/config."""
    victim, target = _mkdirs(tmp_path, "victim", "target")
    clean_env = procs.scrubbed_env()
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
    clean_env = procs.scrubbed_env()
    subprocess.run(
        ["git", "-C", victim, "commit", "-q", "--allow-empty", "-m", "second"],
        check=True,
        env=clean_env,
    )
    Path(victim, "untracked.py").write_text("x = 2\n")  # victim reads dirty
    _init_git_repo(repo)
    sha = records.head_sha(repo)
    report_dir = str(Path(cache_dir, "report"))
    Path(report_dir).mkdir(parents=True)
    records.update_cache(repo, "domain-drift", report_dir, base=cache_dir)

    with _leaked_git_env(victim):
        leaked_sha = records.head_sha(repo)
        d = records.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)

    assert leaked_sha == sha, (
        "head_sha must read the repo it was handed, not the leaked GIT_DIR"
    )
    assert d.run is False, d
    assert d.report_dir == report_dir, d


def test_cache_decision_bad_sha_forces_run(tmp_path):
    """AC: a bad/unknown last-run SHA on a real temp git repo must yield
    RUN — `git diff` against a SHA that doesn't exist can't prove the repo
    is unchanged, so it must never read as SKIP. The timestamp here is
    fresh (regression witness: an old timestamp would trip the backstop
    and pass even if the bad-SHA path itself silently read as unchanged —
    that's exactly the bug this test caught)."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    record_path = records._record_file(repo, cache_dir)
    records.save_record(
        record_path,
        {
            "domain-drift": {
                "last_sha": "0" * 40,  # a SHA that was never a real commit
                "timestamp": _dt.datetime.now(_dt.UTC).isoformat(),
                "report_dir": str(Path(cache_dir, "nope")),
            }
        },
    )
    d = records.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is True, d


def test_cache_decision_clean_recent_repo_skips(tmp_path):
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    report_dir = str(Path(cache_dir, "report"))
    Path(report_dir).mkdir(parents=True)
    records.update_cache(repo, "domain-drift", report_dir, base=cache_dir)
    d = records.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is False, d
    assert d.report_dir == report_dir


def test_corrupt_cache_record_forces_run(tmp_path):
    """A truncated/corrupt record file must read as "no cached run", never
    crash the sweep — matches the old bash cache.py, whose crashing
    subprocess printed nothing, failed the `= "SKIP"` check, and let the
    audit run."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    record_path = records._record_file(repo, cache_dir)
    Path(record_path).parent.mkdir(parents=True, exist_ok=True)
    with Path(record_path).open("w") as f:
        f.write('{"domain-drift": {"last_s')  # truncated mid-write
    d = records.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is True, d


def test_legacy_cache_entry_missing_report_dir_forces_run(tmp_path):
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    _init_git_repo(repo)
    sha = records.head_sha(repo)
    records.save_record(
        records._record_file(repo, cache_dir),
        {
            "domain-drift": {
                "last_sha": sha,
                "timestamp": _dt.datetime.now(_dt.UTC).isoformat(),
                # no "report_dir" — a legacy/incomplete entry
            }
        },
    )
    d = records.decide(repo, "domain-drift", ["GLOSSARY.md"], base=cache_dir)
    assert d.run is True, d


def test_save_record_is_atomic_a_failed_write_keeps_the_prior_record(
    tmp_path, monkeypatch
):
    path = str(Path(tmp_path, "sub", "record.json"))
    records.save_record(path, {"a": 1})
    assert json.loads(Path(path).read_text()) == {"a": 1}

    def boom(*args, **kwargs):
        raise RuntimeError("interrupted mid-write")

    monkeypatch.setattr(json, "dump", boom)
    with pytest.raises(RuntimeError):
        records.save_record(path, {"a": 2})
    assert json.loads(Path(path).read_text()) == {"a": 1}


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
            {"age_days": staleness.DEFAULT_BACKSTOP_DAYS + 1},
            {"dirty": False, "changed_files": []},
            True,
            f"last run older than backstop ({staleness.DEFAULT_BACKSTOP_DAYS + 1}d > {staleness.DEFAULT_BACKSTOP_DAYS}d)",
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
                "changed_files": [str(i) for i in range(staleness.DEFAULT_THRESHOLD)],
            },
            True,
            f"{staleness.DEFAULT_THRESHOLD} files changed >= threshold {staleness.DEFAULT_THRESHOLD}",
        ),
    ],
)
def test_should_run(audit, record, state, run, reason):
    """#1729: the staleness rule, in its order: no record, a dirty tree, a
    ground-truth path (a prefix only at a `/`), the backstop, the threshold."""
    assert staleness.should_run(audit, record, state) == (run, reason)


def test_record_mutation_sits_beside_audit_records(tmp_path):
    repo, cache = _mkdirs(tmp_path, "repo", "cache")
    _init_git_repo(repo)
    records.update_cache(repo, "dead-code", "/r", base=cache)
    records.record_mutation(repo, "a.py", base=cache)
    rec = records.load_record(records._record_file(repo, cache))
    assert rec["dead-code"]["report_dir"] == "/r"
    assert rec[mutation_run.MUTATION_KEY]["a.py"]["sha"] == records.head_sha(repo)
    assert rec[mutation_run.MUTATION_KEY]["a.py"]["date"]


def test_load_record_in_an_unreadable_directory_is_no_cached_run(_unreadable_dir):  # noqa: F811
    assert records.load_record(str(_unreadable_dir / "record.json")) == {}


def test_git_state_of_a_non_repo_is_dirty_never_clean(tmp_path):
    """#1778: a `git status` that failed is no answer; it must force a run, not read as clean."""
    assert records.git_state(str(tmp_path), None) == {
        "dirty": True,
        "changed_files": [],
    }
