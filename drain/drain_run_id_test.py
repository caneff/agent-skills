"""Run IDs are scoped by repo (#3093): two repos draining one ticket number never share a run file."""

import copy
import subprocess

import drain_claims
import drain_dispatch
import drain_errors
import pytest
import runfile


@pytest.fixture
def two_repos(ctx, tmp_path, monkeypatch):
    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    other = tmp_path / "other-repo"
    mine = tmp_path / "this-repo"
    for r in (other, mine):
        subprocess.run(["git", "init", "-q", str(r)], check=True)
    ctx.root = str(mine)
    return ctx, cache, str(other)


def test_run_id_carries_the_repo_slug(two_repos):
    ctx, _, _ = two_repos
    assert drain_dispatch.run_id(ctx, 7) == f"drain-{ctx.repo.replace('/', '__')}-7"


def test_a_legacy_run_of_this_repo_is_still_used(two_repos):
    ctx, cache, _ = two_repos
    runfile.start("drain-7", root=str(cache), repo=ctx.root)
    assert drain_dispatch.run_id(ctx, 7) == "drain-7"


def test_a_legacy_run_of_another_repo_is_neither_read_nor_reused(two_repos):
    ctx, cache, other = two_repos
    runfile.start("drain-7", root=str(cache), repo=other)
    runfile.clump(
        "drain-7", [7], "/ws/.claude/worktrees/agent-a1", "a1", root=str(cache)
    )
    assert drain_dispatch.run_id(ctx, 7) != "drain-7"
    assert drain_claims.subagent_clump(ctx, "implement-7") is None
    assert drain_claims.other_backend_clump(ctx, "implement-7") is None


def test_subagent_clump_ignores_a_run_file_of_another_repo(two_repos):
    ctx, cache, other = two_repos
    name = drain_dispatch.run_id(ctx, 7)
    runfile.start(name, root=str(cache), repo=other)
    runfile.clump(name, [7], "/ws/.claude/worktrees/agent-a1", "a1", root=str(cache))
    assert drain_claims.subagent_clump(ctx, "implement-7") is None


def test_dispatch_refuses_a_run_file_of_another_repo(two_repos, monkeypatch):
    ctx, cache, other = two_repos
    name = drain_dispatch.run_id(ctx, 7)
    runfile.start(name, root=str(cache), repo=other)
    monkeypatch.setattr(drain_dispatch, "ensure_host", lambda c: "host")
    with pytest.raises(drain_errors.DrainStop, match="belongs to repo"):
        drain_dispatch.dispatch(ctx, [7])


def test_two_repos_draining_one_ticket_each_keep_their_own_clump(two_repos):
    ctx, cache, other = two_repos
    theirs = copy.copy(ctx)
    theirs.root, theirs.repo = other, "x/other"
    for c, agent in ((ctx, "a1"), (theirs, "a2")):
        name = drain_dispatch.run_id(c, 7)
        runfile.start(name, root=str(cache), repo=c.root)
        runfile.clump(
            name, [7], f"/ws/.claude/worktrees/agent-{agent}", agent, root=str(cache)
        )
    assert drain_dispatch.run_id(ctx, 7) != drain_dispatch.run_id(theirs, 7)
    assert drain_claims.subagent_clump(ctx, "implement-7")[1]["agent"] == "a1"
    assert drain_claims.subagent_clump(theirs, "implement-7")[1]["agent"] == "a2"


def test_an_unreadable_legacy_run_file_is_an_error_not_an_absent_one(two_repos):
    ctx, cache, _ = two_repos
    cache.mkdir()
    (cache / "drain-7.json").write_text("not json")
    with pytest.raises(runfile.RunFileError):
        drain_dispatch.run_id(ctx, 7)


def test_a_restart_text_says_an_unreadable_legacy_run_file_instead_of_raising(
    two_repos,
):
    import drain_host

    ctx, cache, _ = two_repos
    cache.mkdir()
    (cache / "drain-7.json").write_text("not json")
    text = drain_host.restart_text(ctx, 7)
    assert "run file cannot be read" in text
