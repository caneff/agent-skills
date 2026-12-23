"""Tests for the sweep driver: records."""

import json
import subprocess
from pathlib import Path

import fixture_identity
import mutation_run
import procs
import pytest
import records
from driver_testlib import (  # noqa: F401
    _init_git_repo,
    _leaked_git_env,
    _mkdirs,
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


def test_head_sha_ignores_leaked_git_dir(tmp_path):
    """The driver's own git calls must read the repo they were handed:
    under a leaked GIT_DIR, head_sha() returned the other repo's SHA."""
    victim, repo = _mkdirs(tmp_path, "victim", "repo")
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

    with _leaked_git_env(victim):
        leaked_sha = records.head_sha(repo)

    assert leaked_sha == sha, (
        "head_sha must read the repo it was handed, not the leaked GIT_DIR"
    )


def test_a_corrupt_record_file_loads_as_empty_never_crashes(tmp_path):
    """A truncated record file (an interrupted mutation-mode write) must read
    as "no record", never crash the run."""
    path = str(Path(tmp_path, "record.json"))
    Path(path).write_text('{"mutation_modules": {"a.py": {"s')
    assert records.load_record(path) == {}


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


def test_record_mutation_keeps_the_other_entries_of_the_record_file(tmp_path):
    repo, cache = _mkdirs(tmp_path, "repo", "cache")
    _init_git_repo(repo)
    records.save_record(records._record_file(repo, cache), {"other": {"x": 1}})
    records.record_mutation(repo, "a.py", base=cache)
    rec = records.load_record(records._record_file(repo, cache))
    assert rec["other"] == {"x": 1}
    assert rec[mutation_run.MUTATION_KEY]["a.py"]["sha"] == records.head_sha(repo)
    assert rec[mutation_run.MUTATION_KEY]["a.py"]["date"]


def test_load_record_in_an_unreadable_directory_is_no_cached_run(_unreadable_dir):  # noqa: F811
    assert records.load_record(str(_unreadable_dir / "record.json")) == {}
