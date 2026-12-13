"""Tests for the sweep driver: multi load."""

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "common"))
import fixture_identity
import index
import procs
from driver_testlib import (  # noqa: F401
    _bodies,
    _finding,
    _gh_calls,
    _git_out,
    _load,
    _multi,
    _multi_fixture,
    _record_env,
    _sandboxed_home,
    _stored_sweeps,
    _swept_with_record,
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
    Path(stored, "collection", index.SYNTHESIS_FILE).write_text("the stored synthesis")
    Path(env["FAKE_CLAUDE_STARTS"]).unlink()
    load_env = {k: v for k, v in env.items() if k != "AUDITS_NO_SYNTH"}
    r = _load(load_env, "42")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists(), "load started a claude"
    page = Path(stored, "collection", "index.html").read_text(encoding="utf-8")
    assert "FAILED: " in page and "the stored synthesis" in page, page[:800]
    assert f"checkout: {a}" in r.stdout and "repo: caneff/alpha" in r.stdout, r.stdout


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
    genv = procs.scrubbed_env()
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
