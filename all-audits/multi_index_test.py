"""Tests for the sweep driver: multi index."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from driver_testlib import (
    DRIVER,
    _fake_openers,
    _finding,
    _git_out,
    _multi,
    _multi_fixture,
    _multi_page_dirs,
    _page_rows,
    _pages_opened,
    _record_env,
    _single,
    _stored,
    _stored_sweeps,
)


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
    assert r.stderr == "", r.stderr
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
    assert "Traceback" not in r.stderr, r.stderr
    r = _multi_index(env, "../alpha")
    assert r.returncode == 1 and "not a sweep id" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr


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
