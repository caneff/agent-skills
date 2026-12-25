"""The summary line, idle folding, default rank and Needs-you cards `board_state.build` sends,
and the memory figure `board_memory` reads from job-run."""

import board_memory
import board_sources
import board_state
from board_rows_test import NOW, RUNNING, at, job

COUNTS = {"ready": 0, "human": 0, "triage": {"total": 0}}


def build(entries, jobs=(), queue=(), memory=None, cores=None):
    """`entries` is `[(name, counts)]`; each repo is `/r/<name>`."""
    repos = [(n, f"/r/{n}") for n, _ in entries]
    counts = {f"/r/{n}": c for n, c in entries}
    return board_state.build(repos, list(jobs), counts, NOW, queue, memory, cores=cores)


def drain_of(name, lines, status="alive", exit_info=None):
    j = job(lines, status, exit_info, repo=f"/r/{name}")
    j["name"] = f"drain-{name}"
    return j


def row(state, name):
    return next(r for r in state["rows"] if r["name"] == name)


def test_summary_counts_match_the_row_states():
    stalled = [
        (600, "bundle started: #5 Fix  host session a-host"),
        (300, f"step: seam x  until {at(100)} (wall clock)"),
    ]
    state = build(
        [(n, COUNTS) for n in "abcdef"],
        [
            drain_of("a", RUNNING),
            drain_of("b", RUNNING),
            drain_of("c", stalled),
            drain_of("d", [], status="unknown"),
        ],
        queue=["/r/e"],
    )
    got = state["summary"]
    assert (got["running"], got["queued"], got["stalled"], got["unknown"]) == (
        2,
        1,
        1,
        1,
    )
    by = [r["view"]["status"] for r in state["rows"]]
    assert by.count("running") == 2 and by.count("stalled") == 1


def test_merged_today_counts_bundles_by_the_local_day_of_their_ended_stamp():
    done = [
        (600, "bundle started: #1 One  host session a-host"),
        (500, "bundle ended: #1  merged PR https://github.com/o/r/pull/9"),
        (400, "bundle started: #2 Two  host session a-host"),
        (300, "bundle ended: #2  merged PR https://github.com/o/r/pull/10"),
        (200, "bundle started: #3 Three  host session a-host"),
        (100, "bundle ended: #3  deferred: x"),
    ]
    old = [
        (3 * 86400, "bundle started: #4 Old  host session b-host"),
        (3 * 86400 - 5, "bundle ended: #4  merged PR https://github.com/o/r/pull/1"),
    ]
    state = build(
        [("a", COUNTS), ("b", COUNTS)],
        [
            drain_of("a", done, "finished", {"rc": "0", "ended": at(50)}),
            drain_of("b", old, "finished", {"rc": "0", "ended": at(3 * 86400 - 5)}),
        ],
    )
    assert state["summary"]["merged_today"] == 2


def test_the_memory_figure_is_carried_and_none_stays_none_never_zero():
    assert build([("a", COUNTS)], memory={"used": 4096, "total": 16384})["summary"][
        "memory"
    ] == {"used": 4096, "total": 16384}
    assert build([("a", COUNTS)])["summary"]["memory"] is None


def test_only_a_repo_with_no_drain_nothing_for_chris_and_counts_read_is_idle():
    busy = {"ready": 2, "human": 0, "triage": {"total": 0}}
    mine = {"ready": 0, "human": 1, "triage": {"total": 0}}
    sort = {"ready": 0, "human": 0, "triage": {"total": 3}}
    state = build(
        [
            ("quiet", COUNTS),
            ("busy", busy),
            ("mine", mine),
            ("sort", sort),
            ("unread", None),
            ("live", COUNTS),
        ],
        [drain_of("live", RUNNING)],
    )
    idle = {r["name"] for r in state["rows"] if r["view"]["idle"]}
    assert idle == {"quiet"}


def test_a_repo_with_a_needs_you_card_is_not_idle_and_ranks_first():
    handed = [(60, "bundle ended: #5  handed to Chris: no PR, done with no PR")]
    state = build(
        [
            ("a", COUNTS),
            ("b", {"ready": 3, "human": 0, "triage": {"total": 0}}),
            ("c", COUNTS),
        ],
        [
            drain_of("a", handed, "finished", {"rc": "0", "ended": at(60)}),
            drain_of("c", RUNNING),
        ],
    )
    a = row(state, "a")["view"]
    assert a["idle"] is False and a["needs_you"] is True and a["rank"] == 0
    assert row(state, "c")["view"]["rank"] == 1 and row(state, "b")["view"]["rank"] == 3


def test_stalled_unknown_and_failed_rank_with_needs_you_and_queued_after_running():
    stalled = [
        (600, "bundle started: #5 Fix  host session a-host"),
        (300, f"step: seam x  until {at(100)} (wall clock)"),
    ]
    state = build(
        [(n, COUNTS) for n in ("s", "u", "f", "q", "r")],
        [
            drain_of("s", stalled),
            drain_of("u", [], "unknown"),
            drain_of(
                "f",
                [(60, "stopped: 3 failures")],
                "finished",
                {"rc": "1", "ended": at(60)},
            ),
            drain_of("r", RUNNING),
        ],
        queue=["/r/q"],
    )
    ranks = {r["name"]: r["view"]["rank"] for r in state["rows"]}
    assert ranks == {"s": 0, "u": 0, "f": 0, "r": 1, "q": 2}
    assert not any(r["view"]["idle"] for r in state["rows"])


def test_a_handed_card_carries_its_pr_and_age_and_one_with_no_pr_has_none():
    with_pr = "seam ok: `! gh pr merge 9 --repo o/r --squash` then `! merge-cleanup --repo /r x`"
    state = build(
        [("a", COUNTS), ("b", COUNTS)],
        [
            drain_of(
                "a",
                [(3600, f"bundle ended: #5 #6  handed to Chris: {with_pr}")],
                "finished",
                {"rc": "0", "ended": at(3600)},
            ),
            drain_of(
                "b",
                [(60, "bundle ended: #7  handed to Chris: done with no PR")],
                "finished",
                {"rc": "0", "ended": at(60)},
            ),
        ],
    )
    a = next(c for c in state["needs_you"] if c["repo"] == "/r/a")
    assert a["pr"] == {"number": 9, "url": "https://github.com/o/r/pull/9"}
    assert a["at"] == NOW - 3600 and a["merge"].startswith("! gh pr merge 9")
    b = next(c for c in state["needs_you"] if c["repo"] == "/r/b")
    assert b["pr"] is None and b["at"] == NOW - 60


def test_a_failed_drains_card_has_no_pr_but_keeps_the_handed_lines_and_an_age():
    lines = [
        (
            120,
            "bundle ended: #5  handed to Chris: `! gh pr merge 9 --repo o/r --squash`",
        ),
        (60, "stopped: 3 failures in a row"),
    ]
    state = build(
        [("a", COUNTS)],
        [drain_of("a", lines, "finished", {"rc": "1", "ended": at(60)})],
    )
    failed = next(c for c in state["needs_you"] if c["kind"] == "failed")
    assert failed["pr"] is None and failed["at"] == NOW - 60
    assert failed["merge"].startswith("! gh pr merge 9")


def test_the_memory_figure_is_job_runs_own_and_an_unread_one_is_none(
    tmp_path, monkeypatch
):
    fake = tmp_path / "job-run"
    fake.write_text(
        '#!/bin/sh\n[ "$1" = --memory-status ] || exit 2\necho "used=4096M total=16384M claimable=12288M"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert board_memory.read_memory() == {"used": 4096, "total": 16384}
    fake.write_text("#!/bin/sh\necho 'job-run: cannot read MemAvailable' >&2\nexit 1\n")
    assert board_memory.read_memory() is None
    fake.write_text("#!/bin/sh\necho used=1M total=2M claimable=1M\nexit 1\n")
    assert (
        board_memory.read_memory() is None
    )  # a failing job-run's figure is not trusted
    fake.write_text("#!/bin/sh\necho 'something else'\n")
    assert board_memory.read_memory() is None
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert board_memory.read_memory() is None


def test_a_state_read_never_waits_on_job_run_for_the_memory_figure(
    tmp_path, monkeypatch
):
    import threading
    import time

    gate = threading.Event()
    monkeypatch.setattr(
        board_memory, "read_memory", lambda: gate.wait(5) and {"used": 1, "total": 2}
    )
    monkeypatch.setitem(board_memory.MEMORY, "at", 0.0)
    monkeypatch.setitem(board_memory.MEMORY, "value", None)
    monkeypatch.setitem(board_memory.MEMORY, "inflight", False)
    started = time.monotonic()
    assert board_memory.memory_figure() is None  # the first read is still out
    assert time.monotonic() - started < 1
    gate.set()
    for _ in range(100):
        if board_memory.memory_figure() == {"used": 1, "total": 2}:
            return
        time.sleep(0.02)
    raise AssertionError("the background read never landed")


def test_the_github_name_comes_from_the_origin_remote(tmp_path, monkeypatch):
    import subprocess

    for scope in ("GLOBAL", "SYSTEM"):  # a machine's `insteadOf` must not reach this
        monkeypatch.setenv(f"GIT_CONFIG_{scope}", "/dev/null")
    for url, want in (
        ("git@github.com:o/r.git", "o/r"),
        ("https://github.com/o/r2", "o/r2"),
        ("https://example.com/x/y.git", None),
    ):
        repo = tmp_path / url.replace("/", "_").replace(":", "_")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "remote", "add", "origin", url], check=True
        )
        assert board_sources.github_slug(str(repo)) == want


def test_a_git_that_failed_once_is_asked_again_not_kept_as_no_github(monkeypatch):
    answers = [board_sources.shellcmd.CmdError("git: timed out"), "o/r"]

    def slug(_path):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(board_sources.shellcmd, "origin_slug", slug)
    monkeypatch.setattr(board_sources, "SLUGS", {})
    assert board_sources.github_slug("/r/a") is None
    assert board_sources.github_slug("/r/a") is None and len(answers) == 1
    name, retry_at = board_sources.SLUGS["/r/a"]
    board_sources.SLUGS["/r/a"] = (
        name,
        retry_at - board_sources.SLUG_RETRY_SECONDS - 1,
    )
    assert board_sources.github_slug("/r/a") == "o/r"
    assert board_sources.github_slug("/r/a") == "o/r"  # kept: no third answer exists


def test_an_old_memory_reading_is_not_shown_as_the_current_one(monkeypatch):
    import time

    figure = {"used": 1, "total": 2}
    reading = {"value": figure, "inflight": True, "at": time.time() - 15}
    monkeypatch.setattr(board_memory, "MEMORY", reading)
    assert board_memory.memory_figure() == figure
    reading["at"] = time.time() - 6 * 3600
    assert board_memory.memory_figure() is None


def test_every_module_the_page_imports_is_served(get):
    import re
    from pathlib import Path

    here = Path(board_state.__file__).parent
    seen, todo = set(), ["/"]
    while todo:
        route = todo.pop()
        if route in seen:
            continue
        seen.add(route)
        body = get(
            route
        ).decode()  # a route the server does not serve raises here: a blank page
        source = (
            (here / route.lstrip("/")).read_text()
            if route != "/"
            else (here / "page.html").read_text()
        )
        todo.extend(
            "/" + Path(t).name
            for t in re.findall(
                r"""(?:from|import)\s*\(?\s*["'](\.?/[\w./-]+\.mjs)["']""", source
            )
        )
        assert body
    assert {"/page.mjs", "/render.mjs"} <= seen


def test_the_cores_figure_is_carried_and_none_stays_none_never_zero():
    figure = {"used": 13.7, "total": 32}
    assert build([("a", COUNTS)], cores=figure)["summary"]["cores"] == figure
    assert build([("a", COUNTS)])["summary"]["cores"] is None


def test_the_cores_figure_is_the_one_minute_load_over_the_core_count_to_one_decimal(
    monkeypatch,
):
    monkeypatch.setattr(board_memory.os, "getloadavg", lambda: (13.7449, 9.0, 4.0))
    monkeypatch.setattr(board_memory.os, "cpu_count", lambda: 32)
    assert board_memory.cores_figure() == {"used": 13.7, "total": 32}


def test_an_unread_load_or_core_count_is_none_never_zero(monkeypatch):
    def refuse():
        raise OSError("no load average here")

    monkeypatch.setattr(board_memory.os, "cpu_count", lambda: 32)
    monkeypatch.setattr(board_memory.os, "getloadavg", refuse)
    assert board_memory.cores_figure() is None
    monkeypatch.setattr(board_memory.os, "getloadavg", lambda: (1.0, 1.0, 1.0))
    monkeypatch.setattr(board_memory.os, "cpu_count", lambda: None)
    assert board_memory.cores_figure() is None
