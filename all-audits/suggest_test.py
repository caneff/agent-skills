import json
import os
import subprocess
import sys
from pathlib import Path

import owners
import procs
import pytest
import suggest
from driver_testlib import DRIVER, _unreadable_dir  # noqa: F401


def _suggest_fixture(tmp, clones):
    here = str(Path(__file__).absolute().parent)
    bindir, roots = str(Path(tmp, "bin")), str(Path(tmp, "src"))
    Path(bindir).mkdir(parents=True)
    Path(roots).mkdir(parents=True)
    Path(bindir, "gh").symlink_to(str(Path(here, "fake_gh_fixture.sh")))
    genv = procs.scrubbed_env()
    for dirname, url in clones.items():
        path = str(Path(roots, dirname))
        Path(path).mkdir()
        subprocess.run(["git", "init", "-q", path], check=True, env=genv)
        subprocess.run(
            ["git", "-C", path, "remote", "add", "origin", url], check=True, env=genv
        )
    repos = Path(tmp, "REPOS.md")
    repos.write_text("# Repos\n\n- alpha: `~/src/alpha`.\n\n## Not active\n\n")
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "FAKE_GH_LOG": str(Path(tmp, "gh.log")),
        "DRAIN_BOARD_REPOS": str(repos),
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


def test_suggest_leaves_out_a_repo_listed_as_not_active(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(
        tmp,
        {
            "alpha": "https://github.com/caneff/alpha.git",
            "career-ops": "https://github.com/caneff/career-ops.git",
        },
    )
    Path(env["DRAIN_BOARD_REPOS"]).write_text(
        "# Repos\n\n- alpha: `~/src/alpha`. x\n\n## Not active\n\n"
        "- career-ops: `~/src/career-ops`. Job search.\n  more prose\n\n## Archived\n\n"
    )
    r = _suggest(roots, env, FAKE_GH_PRS=_prs("caneff/alpha", "caneff/career-ops"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _suggested(r) == [str(Path(roots, "alpha"))]
    assert "career-ops" not in r.stdout


def test_suggest_with_an_unreadable_repos_list_exits_nonzero_never_excludes_nothing(
    tmp_path,
):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    env["DRAIN_BOARD_REPOS"] = str(Path(tmp, "missing-REPOS.md"))
    r = _suggest(roots, env, FAKE_GH_PRS=_prs("caneff/alpha"))
    assert r.returncode != 0
    assert "Traceback" not in r.stderr, r.stderr
    assert "not-active repo list unreadable" in r.stderr
    assert "suggest:" not in r.stdout


def test_suggest_with_no_not_active_heading_exits_nonzero_never_excludes_nothing(
    tmp_path,
):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    Path(env["DRAIN_BOARD_REPOS"]).write_text("# Repos\n\n- alpha: `~/src/alpha`.\n")
    r = _suggest(roots, env, FAKE_GH_PRS=_prs("caneff/alpha"))
    assert r.returncode != 0
    assert "Traceback" not in r.stderr, r.stderr
    assert "no `## Not active` heading" in r.stderr
    assert "suggest:" not in r.stdout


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
    tmp = str(tmp_path)
    roots, _ = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    broken = str(Path(roots, "broken"))
    Path(broken).mkdir()
    Path(broken, ".git").write_text("gitdir: /nonexistent/repo\n")
    assert suggest.local_checkouts([roots]) == {
        "caneff/alpha": str(Path(roots, "alpha"))
    }
    assert f"skipped checkout {broken}:" in capsys.readouterr().err


def test_local_checkouts_skips_unreadable_directories(tmp_path, _unreadable_dir):  # noqa: F811
    roots = tmp_path / "roots"
    (roots / "sealed").mkdir(parents=True)
    (roots / "sealed").chmod(0)
    try:
        assert suggest.local_checkouts([str(_unreadable_dir / "roots")]) == {}
        assert suggest.local_checkouts([str(roots)]) == {}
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
    assert "Traceback" not in r.stderr, r.stderr
    assert "HTTP 401: bad credentials" in r.stderr
    assert "suggest:" not in r.stdout


def test_suggest_with_an_unreadable_gh_reply_exits_nonzero(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS="not json")
    assert r.returncode != 0
    assert "Traceback" not in r.stderr, r.stderr
    assert "suggest:" not in r.stdout
    assert "JSONDecodeError" in r.stderr and "not json" in r.stderr, r.stderr


def test_suggest_names_the_missing_field_of_a_reply_with_the_wrong_shape(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS='[{"repo": 1}]')
    assert r.returncode != 0
    assert "Traceback" not in r.stderr, r.stderr
    assert "KeyError" in r.stderr and "repository" in r.stderr, r.stderr


def test_suggest_with_no_recent_prs_says_so_and_exits_zero(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"alpha": "https://github.com/caneff/alpha.git"})
    r = _suggest(roots, env, FAKE_GH_PRS="[]")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no owned repo has a PR in the last 14 days" in r.stdout


def test_suggest_looks_under_dot_agents_by_default(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(tmp, {"x": "git@github.com:caneff/x.git"})
    skills = str(Path(tmp, ".agents", "skills"))
    Path(skills).mkdir(parents=True)
    subprocess.run(["git", "init", "-q", skills], check=True, env=procs.scrubbed_env())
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
        env=procs.scrubbed_env(),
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
    r = _suggest(roots, env, FAKE_GH_PRS=_prs(*["caneff/x"] * suggest.SEARCH_LIMIT))
    assert r.returncode != 0 and "cut off" in r.stderr, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_suggest_lists_repos_of_every_owner_on_the_list(tmp_path):
    tmp = str(tmp_path)
    roots, env = _suggest_fixture(
        tmp,
        {
            "alpha": "https://github.com/caneff/alpha.git",
            "beta": "https://github.com/chinstrap45/beta.git",
            "theirs": "https://github.com/other/theirs.git",
        },
    )
    r = _suggest(
        roots,
        env,
        FAKE_GH_PRS=_prs("caneff/alpha", "chinstrap45/beta", "other/theirs"),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _suggested(r) == [str(Path(roots, "alpha")), str(Path(roots, "beta"))]


def test_recent_pr_repos_raises_when_the_owner_list_is_unreadable(
    monkeypatch, tmp_path
):
    class T:
        def search_prs(self, since, limit):
            return [{"repository": {"nameWithOwner": "caneff/alpha"}}]

    monkeypatch.setattr(suggest.tracker, "GhTracker", T)
    monkeypatch.setattr(owners, "OWNERS_FILE", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="owner list unreadable"):
        suggest.recent_pr_repos()
