import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fixture_identity
import pytest
import shellcmd


def sh(*cmd, cwd=None):
    subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, env=shellcmd.scrubbed_env()
    )


@pytest.fixture(autouse=True)
def own_git_config(tmp_path, monkeypatch):
    """No global or system gitconfig: an `insteadOf` there would rewrite what `get-url` answers."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def repo(tmp_path):
    origin, work = str(tmp_path / "origin.git"), str(tmp_path / "work")
    sh("git", "init", "-q", "--bare", "-b", "main", origin)
    sh("git", "clone", "-q", origin, work)
    sh(
        "git",
        *fixture_identity.c_args(),
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "c",
        cwd=work,
    )
    sh("git", "push", "-q", "origin", "HEAD:main", cwd=work)
    return work


def test_git_ok_contract(repo):
    missing = shellcmd.git(
        ["rev-parse", "--verify", "--quiet", "nope"], ok=(0, 1), cwd=repo
    )
    assert missing.returncode == 1 and missing.stderr == "", missing.stderr
    with pytest.raises(shellcmd.CmdError, match="rev-parse"):
        shellcmd.git(["rev-parse", "--verify", "--quiet", "nope"], cwd=repo)


def test_git_missing_binary_and_timeout(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(shellcmd.CmdError):
        shellcmd.git(["status"])
    (tmp_path / "git").write_text("#!/bin/sh\nexec /bin/sleep 5\n")
    (tmp_path / "git").chmod(0o755)
    with pytest.raises(shellcmd.CmdError, match="timed out"):
        shellcmd.git(["status"], timeout=0.2)


def test_leaked_git_dir_is_scrubbed(repo, tmp_path, monkeypatch):
    other = str(tmp_path / "other")
    sh("git", "init", "-q", other)
    monkeypatch.setenv("GIT_DIR", str(Path(other) / ".git"))
    assert "GIT_DIR" not in shellcmd.scrubbed_env()
    top = shellcmd.git(["-C", repo, "rev-parse", "--show-toplevel"]).stdout.strip()
    assert os.path.realpath(top) == os.path.realpath(repo)


def test_scratch_worktree_removed_on_exception(repo, tmp_path):
    wt = str(tmp_path / "wt")
    with (
        pytest.raises(RuntimeError),
        shellcmd.scratch_worktree(repo, "origin/main", wt) as p,
    ):
        assert Path(p).is_dir()
        raise RuntimeError("boom")
    assert not Path(wt).exists()
    assert wt not in shellcmd.git(["-C", repo, "worktree", "list"]).stdout


def test_scratch_worktree_bad_rev_raises(repo, tmp_path):
    with (
        pytest.raises(shellcmd.CmdError),
        shellcmd.scratch_worktree(repo, "origin/nope", str(tmp_path / "wt")),
    ):
        pass


def test_scratch_worktree_reports_a_tree_it_could_not_remove(repo, tmp_path):
    # A worktree locked twice survives `remove --force` with exit 128, as an already-gone one exits.
    wt = str(tmp_path / "wt")
    with (
        pytest.raises(shellcmd.CmdError, match=r"remove .* by hand"),
        shellcmd.scratch_worktree(repo, "origin/main", wt),
    ):
        sh("git", "-C", repo, "worktree", "lock", wt)
    assert Path(wt).is_dir()


def test_scratch_worktree_already_gone_is_quiet(repo, tmp_path):
    wt = str(tmp_path / "wt")
    with shellcmd.scratch_worktree(repo, "origin/main", wt):
        sh("git", "-C", repo, "worktree", "remove", "--force", wt)
    assert not Path(wt).exists()


def test_scratch_worktree_leftover_does_not_hide_the_body_error(repo, tmp_path, capsys):
    wt = str(tmp_path / "wt")
    with (
        pytest.raises(RuntimeError, match="boom"),
        shellcmd.scratch_worktree(repo, "origin/main", wt),
    ):
        sh("git", "-C", repo, "worktree", "lock", wt)
        raise RuntimeError("boom")
    assert "by hand" in capsys.readouterr().err


def test_default_branch_refuses_when_unset_then_reads(repo):
    sh("git", "remote", "set-head", "origin", "-d", cwd=repo)
    with pytest.raises(shellcmd.CmdError, match="git remote set-head"):
        shellcmd.default_branch(repo)
    sh("git", "remote", "set-head", "origin", "main", cwd=repo)
    assert shellcmd.default_branch(repo) == "origin/main"


def test_default_branch_names_no_remedy_for_another_failure(tmp_path):
    with pytest.raises(shellcmd.CmdError) as e:
        shellcmd.default_branch(str(tmp_path))  # not a repo: `set-head` would not help
    assert "set-head" not in str(e.value) and "not a git repository" in str(e.value)


@pytest.mark.parametrize(
    "url,slug",
    [
        ("https://github.com/caneff/agent-skills.git", "caneff/agent-skills"),
        ("git@github.com:caneff/a.b.git", "caneff/a.b"),
        ("https://github.com/caneff/a.b", "caneff/a.b"),
        ("https://example.com/x/y.git", None),
    ],
)
def test_origin_slug(repo, url, slug):
    sh("git", "remote", "set-url", "origin", url, cwd=repo)
    assert shellcmd.origin_slug(repo) == slug


def test_origin_slug_without_origin_raises(repo):
    sh("git", "remote", "remove", "origin", cwd=repo)
    with pytest.raises(shellcmd.CmdError, match="origin"):
        shellcmd.origin_slug(repo)


def fake_herdr(tmp_path, monkeypatch, script):
    (tmp_path / "herdr").write_text("#!/bin/sh\n" + script)
    (tmp_path / "herdr").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")


def test_herdr_agent(tmp_path, monkeypatch):
    fake_herdr(
        tmp_path, monkeypatch, """echo '{"result":{"agent":{"agent_status":"idle"}}}'"""
    )
    assert shellcmd.herdr_agent("w") == {"agent_status": "idle"}
    fake_herdr(
        tmp_path,
        monkeypatch,
        """echo '{"result":{"agent":"claude","agent_status":"working"}}'""",
    )
    assert shellcmd.herdr_agent("w") == {"agent": "claude", "agent_status": "working"}
    fake_herdr(
        tmp_path,
        monkeypatch,
        """echo '{"error":{"code":"agent_not_found"}}' >&2; exit 1""",
    )
    assert shellcmd.herdr_agent("w") is None
    fake_herdr(tmp_path, monkeypatch, "echo down >&2; exit 1")
    with pytest.raises(shellcmd.CmdError, match="down"):
        shellcmd.herdr_agent("w")
    fake_herdr(tmp_path, monkeypatch, "exec /bin/sleep 5")
    with pytest.raises(shellcmd.CmdError, match="timed out"):
        shellcmd.herdr_agent("w", timeout=0.2)


def test_herdr_runs_a_public_call_with_an_exit_contract_and_timeout(
    tmp_path, monkeypatch
):
    fake_herdr(tmp_path, monkeypatch, 'echo "$@"')
    assert shellcmd.herdr(["pane", "close", "p1"]).stdout.strip() == "pane close p1"
    fake_herdr(tmp_path, monkeypatch, "echo down >&2; exit 3")
    with pytest.raises(shellcmd.CmdError, match="down"):
        shellcmd.herdr(["pane", "close", "p1"])
    assert shellcmd.herdr(["pane", "close", "p1"], ok=(0, 3)).returncode == 3
    fake_herdr(tmp_path, monkeypatch, "exec /bin/sleep 5")
    with pytest.raises(shellcmd.CmdError, match="timed out"):
        shellcmd.herdr(["pane", "close", "p1"], timeout=0.2)


def test_ensure_ignored_keeps_every_line_when_worktrees_add_theirs_at_once(repo):
    """`info/exclude` is one file for every worktree of the repo (#3155)."""
    exclude = Path(repo, ".git/info/exclude")
    exclude.write_text("/mine")  # no newline at its end
    names = [f"d{n}" for n in range(12)]
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(lambda n: shellcmd.ensure_ignored(repo, n, n), names + names))
    first, *rest = exclude.read_text().splitlines()
    assert (first, sorted(rest)) == ("/mine", sorted(names))
