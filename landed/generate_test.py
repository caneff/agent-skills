import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import fixture_identity
import generate
import pytest

_GIT_ENV_LEAKS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _git(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_LEAKS}
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)


def _init_repo(repo):
    Path(repo).mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    fixture_identity.configure(repo, tempfile.gettempdir())
    return repo


@pytest.fixture
def repo(tmp_path):
    repo = _init_repo(str(tmp_path / "myrepo"))
    with (Path(repo) / "a.txt").open("w") as f:
        f.write("hello\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "first commit")
    with (Path(repo) / "a.txt").open("a") as f:
        f.write("world\n")
    _git(repo, "add", "a.txt")
    _git(
        repo, "commit", "-q", "-m", "second commit\n\nCloses #5\nCo-Authored-By: Claude"
    )
    # A dotted GitHub slug, and an origin/HEAD that records the default branch.
    _git(repo, "remote", "add", "origin", "https://github.com/o/my.repo.git")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    return repo


def _page(repo, tmp_path, rng="100"):
    out = str(tmp_path / "landed.html")
    generate.main(["--roots", repo, "--out", out, rng])
    return Path(out).read_text(encoding="utf-8")


def test_a_linked_worktree_under_src_gets_no_tab(repo, tmp_path):
    # The plain CLI with no --roots, so the default root list is what is under test.
    home = tmp_path / "home"
    main_repo = home / "src" / "mainrepo"
    main_repo.parent.mkdir(parents=True)
    Path(repo).rename(main_repo)
    _git(str(main_repo), "worktree", "add", "-q", str(home / "src" / "mainrepo-wt"))
    out = tmp_path / "landed.html"
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_LEAKS}
    subprocess.run(
        [sys.executable, generate.__file__, "--out", str(out), "100"],
        check=True,
        env={**env, "HOME": str(home)},
    )
    page = out.read_text(encoding="utf-8")
    # "skills" is the fixed extra root, absent from this home, so it shows as unlisted.
    assert re.findall(r'data-pane="([^"]+)"', page) == ["mainrepo", "skills"]
    assert '<span class="tn">2</span>' in page


def test_page_contains_commit_subjects_and_hashes(repo, tmp_path):
    out = str(tmp_path / "landed.html")
    rc = generate.main(["--roots", repo, "--out", out, "100"])
    assert rc == 0
    page = Path(out).read_text(encoding="utf-8")
    assert "first commit" in page
    assert "second commit" in page
    short_hash = subprocess.run(
        ["git", "-C", repo, "log", "-1", "--format=%h"],
        capture_output=True,
        text=True,
        check=True,
        env={k: v for k, v in os.environ.items() if k not in _GIT_ENV_LEAKS},
    ).stdout.strip()
    assert short_hash in page


def test_page_has_one_h2_per_day(tmp_path, monkeypatch):
    # Author dates are pinned, so a run across local midnight cannot move a commit
    # onto another day.
    repo = _init_repo(str(tmp_path / "dated"))
    for i, when in enumerate(
        [
            "2026-03-10T10:00:00+0000",
            "2026-03-10T14:00:00+0000",
            "2026-03-11T10:00:00+0000",
        ]
    ):
        with (Path(repo) / "a.txt").open("a") as f:
            f.write(f"{i}\n")
        _git(repo, "add", "a.txt")
        monkeypatch.setenv("GIT_AUTHOR_DATE", when)
        monkeypatch.setenv("GIT_COMMITTER_DATE", when)
        _git(repo, "commit", "-q", "-m", f"commit {i}")
    # landed reads only origin/HEAD's branch and never guesses one.
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    out = str(tmp_path / "landed.html")
    generate.main(["--roots", repo, "--out", out, "100"])
    page = Path(out).read_text(encoding="utf-8")
    assert page.count('<h2 class="day"') == 2


def test_page_links_the_shell_assets_and_writes_them_beside_it(repo, tmp_path):
    out = str(tmp_path / "landed.html")
    generate.main(["--roots", repo, "--out", out, "100"])
    page = Path(out).read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="assets/base/base.css">' in page
    assert (tmp_path / "assets" / "base" / "base.css").is_file()
    assert (tmp_path / "assets" / "components" / "callout" / "callout.css").is_file()


def test_no_commits_in_range_writes_nothing_and_returns_1(repo, tmp_path):
    out = str(tmp_path / "landed.html")
    rc = generate.main(["--roots", repo, "--out", out, "HEAD..HEAD"])
    assert rc == 1
    assert not Path(out).exists()


def test_unset_origin_head_is_shown_as_such_not_guessed(repo, tmp_path):
    _git(repo, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    page = _page(repo, tmp_path)
    assert "origin/HEAD" in page
    assert "git remote set-head origin -a" in page
    assert "first commit" not in page  # no other branch's commits read as what landed


def test_dotted_slug_links_the_whole_name(repo, tmp_path):
    assert "https://github.com/o/my.repo/commit/" in _page(repo, tmp_path)


def test_no_author_reaches_the_page(repo, tmp_path):
    with (Path(repo) / "b.txt").open("w") as f:
        f.write("x\n")
    _git(repo, "add", "b.txt")
    _git(
        repo,
        "commit",
        "-q",
        "--author",
        "Author Probe <probe@example.invalid>",
        "-m",
        "third commit",
    )
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    page = _page(repo, tmp_path)
    assert "third commit" in page
    assert "Author Probe" not in page and "probe@example.invalid" not in page


def _commit(**kw):
    base = {
        "full_hash": "f" * 40,
        "short_hash": "fffffff",
        "date": "2026-11-13 10:00",
        "subject": "a <subject>",
        "body": "",
        "closes": [],
        "agent": False,
        "files": [("x.py", 3, 1)],
        "add": 3,
        "rem": 1,
        "diff": "+new\n-old\n",
    }
    base.update(kw)
    return generate.Commit(**base)


def test_render_commit_links_hash_and_issues_when_github_is_known():
    html = generate.render_commit(_commit(closes=["7"]), "https://github.com/o/r", 4)
    assert 'href="https://github.com/o/r/commit/' + "f" * 40 + '"' in html
    assert 'href="https://github.com/o/r/issues/7"' in html
    assert "a &lt;subject&gt;" in html


def test_render_commit_without_github_has_no_links():
    html = generate.render_commit(_commit(closes=["7"]), None, 4)
    assert "href=" not in html
    assert "fffffff" not in html.split('class="meta"')[0]  # hash is not a link


def test_render_commit_marks_agent_built_and_no_description():
    html = generate.render_commit(_commit(agent=True), None, 4)
    assert "agent-built" in html
    assert "(no description)" in html
    assert "agent-built" not in generate.render_commit(_commit(), None, 4)


def test_render_commit_body_paragraphs_and_preview():
    html = generate.render_commit(_commit(body="one\n\ntwo"), None, 4)
    assert '<span class="preview">one' in html
    assert "<p class=cbody>two" in html


def test_render_commit_oversize_diff_is_skipped_with_github_link():
    c = _commit(diff=None, add=500, rem=0)
    html = generate.render_commit(c, "https://github.com/o/r", 500)
    assert "Diff skipped for size (500 changed lines)" in html
    assert "read it on GitHub" in html
    assert "dwrap" not in html


def test_render_commit_oversize_diff_without_github_has_no_link():
    html = generate.render_commit(_commit(diff=None, add=500, rem=0), None, 500)
    assert "Diff skipped for size" in html
    assert "read it on GitHub" not in html


def test_render_commit_zero_change_commit_does_not_divide_by_zero():
    html = generate.render_commit(_commit(add=0, rem=0, files=[], diff=""), None, 1)
    assert "+0 −0" in html


def test_render_commit_marks_about_one_in_ten_by_hash():
    pages = [
        generate.render_commit(
            _commit(full_hash=hashlib.sha1(str(i).encode()).hexdigest()), None, 4
        )
        for i in range(2000)
    ]
    assert 150 <= sum("read this one" in p for p in pages) <= 250
    for p in pages:  # the border class and the label go together
        assert ('class="commit marked"' in p) == ("read this one" in p)


def test_render_commit_mark_ignores_diff_size_and_holds_across_runs():
    for i in range(50):
        h = hashlib.sha1(str(i).encode()).hexdigest()
        small = generate.render_commit(_commit(full_hash=h), None, 5000)
        big = generate.render_commit(
            _commit(full_hash=h, add=5000, rem=0, diff=None), None, 5000
        )
        assert ("read this one" in small) == ("read this one" in big)


def test_the_mark_comes_from_the_hash_alone_so_a_rebuild_marks_the_same_commits():
    # 0x...a is 10 and 0x...b is 11: the mark is hash % 10, with no per-process salt.
    marked = generate.render_commit(_commit(full_hash="0" * 39 + "a"), None, 4)
    plain = generate.render_commit(_commit(full_hash="0" * 39 + "b"), None, 4)
    assert "read this one" in marked and "read this one" not in plain
