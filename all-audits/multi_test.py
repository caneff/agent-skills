"""Tests for the sweep driver: multi."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import fixture_identity
import index
import procs
from driver_testlib import (
    DRIVER,
    _bodies,
    _finding,
    _gh_calls,
    _git_out,
    _load,
    _multi,
    _multi_fixture,
    _record_env,
    _stored_sweeps,
    _sweep_with_fake_claude,
    _swept_with_record,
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
    assert (
        "beta: refused (owner is someoneelse, not on the owned-owners list)" in r.stdout
    ), r.stdout
    assert "alpha: swept" in r.stdout
    assert not Path(tmp, "data", "all-audits", "beta").exists()
    starts = Path(env["FAKE_CLAUDE_STARTS"]).read_text()
    assert "beta" not in starts and "alpha" in starts


def test_multi_accepts_a_repo_of_the_second_listed_owner(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    r = _multi([a, b], env, FAKE_GH_OWNER_FOR="beta=chinstrap45")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "beta: swept" in r.stdout and "alpha: swept" in r.stdout, r.stdout
    assert "refused" not in r.stdout, r.stdout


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


# The `load` mode.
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
    assert "Traceback" not in r.stderr, r.stderr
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
    assert "Traceback" not in r.stderr, r.stderr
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
    assert "Traceback" not in r.stderr, r.stderr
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


def test_multi_reruns_every_audit_at_an_unchanged_commit(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    only = ("--only", "domain-drift")
    assert _multi([a], env, *only, **_record_env(tmp, [_finding(1)])).returncode == 0
    time.sleep(1.1)
    Path(tmp, "bodies.log").write_text("")
    Path(env["FAKE_CLAUDE_STARTS"]).write_text("")
    second = _multi(
        [a], env, *only, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="CLOSED")
    )
    assert second.returncode == 0, second.stdout + second.stderr
    starts = Path(env["FAKE_CLAUDE_STARTS"]).read_text().splitlines()
    assert len(starts) == 1, starts
    assert "unchanged since" not in second.stdout, second.stdout
    assert "alpha: swept -> " in second.stdout, second.stdout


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
    assert (
        "gamma: refused (owner is someoneelse, not on the owned-owners list)"
        in r.stdout
    ), r.stdout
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
    lost = _multi([a], env, **_record_env(tmp, rows, FAKE_GH_COMMENT_EXIT="1"))
    assert lost.returncode == 1 and lost.stderr == "", lost.stderr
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
