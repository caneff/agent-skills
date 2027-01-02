"""Tests for `drain`: a `claude` and an `agy` drain work one repo side by side, and each leaves
the tickets the other's live drain owns alone (#3362). The sandbox: `drain/drain_sandbox.py`; a
held mark under `~/.cache/drain/alive` stands in for the other drain.
"""

import contextlib
import fcntl
import os
from pathlib import Path
from types import SimpleNamespace

import drain_hold
import pytest
import run_hold
from drain_work_handoff_test import add_worktree, push_open_pr

REPO = "me/repo"


@contextlib.contextmanager
def other_drain(sb, backend, pid=111, repo=REPO):
    """A live drain of `backend` on `repo`; `backend` None is a mark written before this change."""
    mark = Path(sb.home, ".cache", "drain", "alive", f"{pid}.lock")
    mark.parent.mkdir(parents=True, exist_ok=True)
    with mark.open("w") as file:
        file.write(repo if backend is None else f"{repo}\n{backend}")
        file.flush()
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def anchor(n, backend="agy"):
    suffix = f" (backend {backend})" if backend else ""
    return [str(n), f"drain anchor: implement-{n}{suffix}"]


def handed(n, backend="agy"):
    return [anchor(n, backend), [str(n), "drain could not land this ticket (x)"]]


def hand_dispatch(sb, n):
    st = sb.state()
    st["issues"][str(n)]["labels"] = ["in-progress"]
    st["issues"][str(n)]["assignees"] = ["me"]
    sb.save(st)


def test_a_live_agy_drain_keeps_its_anchored_ticket_with_no_clump_yet_and_the_claude_drain_takes_the_next(
    sb,
):
    sb.write_state({1: {}, 2: {}}, comments=[anchor(1)])
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout
    assert sb.labels(1) == ["ready-for-agent"]


def test_with_the_agy_drain_dead_its_anchored_ticket_is_taken_as_before(sb):
    sb.write_state({1: {}, 2: {}}, comments=[anchor(1)])
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], r.stdout


def test_a_live_drain_of_the_same_backend_does_not_hide_a_ticket_anchored_by_this_one(
    sb,
):
    """A note naming the drain's own backend is its own to resume, whoever else is live."""
    sb.write_state({1: {}}, comments=[anchor(1, "claude")])
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], r.stdout + r.stderr


def test_a_live_agy_drain_keeps_a_claimed_ticket_whose_anchor_note_has_no_clump_yet(sb):
    sb.write_state({1: {}}, comments=[anchor(1)])
    hand_dispatch(sb, 1)
    with other_drain(sb, "agy"):
        r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == [] and sb.handed_comment(1) == [], r.stdout
    assert sb.labels(1) == ["in-progress"]
    assert "kept: #1 is another backend's" in r.stdout


def test_with_the_agy_drain_dead_a_claimed_anchored_ticket_is_resumed_as_before(sb):
    sb.write_state({1: {}}, comments=[anchor(1)])
    hand_dispatch(sb, 1)
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.handed_comment(1), "resumed, its worker gone, handed to Chris"


def test_a_live_agy_drain_keeps_a_claimed_ticket_with_an_open_pr(sb):
    sb.write_state({1: {}}, comments=[anchor(1)])
    hand_dispatch(sb, 1)
    push_open_pr(sb, 1)
    with other_drain(sb, "agy"):
        r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert not sb.state().get("merged"), r.stdout
    assert sb.handed_comment(1) == [] and sb.prompts() == []


def test_a_live_agy_drain_keeps_a_handed_over_readied_pr_and_a_dead_one_is_landed(sb):
    sb.write_state({1: {}}, comments=handed(1))
    push_open_pr(sb, 1)
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert not sb.state().get("merged"), r.stdout
    assert "landing:" not in r.stdout and "another backend's" in r.stdout
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_a_live_agy_drain_keeps_a_readied_ticket_s_workspace_where_it_is(sb):
    sb.write_state({1: {}}, comments=handed(1))
    add_worktree(sb)
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert Path(sb.worktree(1)).is_dir(), r.stdout
    assert "moved aside" not in r.stdout
    assert "another backend's" in r.stdout


def test_a_mark_with_no_backend_is_any_drains_owner(sb):
    sb.write_state({1: {}, 2: {}}, comments=[anchor(1)])
    with other_drain(sb, None):
        r = sb.drain("--once")
    assert r.returncode == 1 and "already live" in r.stderr, r.stdout


def test_a_note_naming_no_backend_belongs_to_any_live_drain(sb):
    sb.write_state({1: {}, 2: {}}, comments=[anchor(1, "")])
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout


@pytest.mark.parametrize("theirs", ["claude", None], ids=["recorded", "unrecorded"])
def test_a_second_drain_of_the_same_backend_exits_naming_the_live_one_before_anything_else(
    sb, theirs
):
    sb.write_state({1: {}}, comments=[anchor(1, "claude")])
    hand_dispatch(sb, 1)
    before = sb.raw_state()
    with other_drain(sb, theirs, pid=4242):
        r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert (
        f"drain.py: a drain of --backend claude is already live on {REPO} (pid 4242)"
        in r.stderr
    )
    assert sb.raw_state() == before and sb.dispatch_runs() == []


def test_a_drain_of_the_other_backend_is_no_reason_to_refuse(sb):
    sb.write_state({1: {}})
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_the_agy_backend_is_refused_beside_another_agy_drain(sb):
    sb.write_state({1: {}})
    with other_drain(sb, "agy", pid=4242):
        r = sb.drain("--once", "--backend", "agy")
    assert r.returncode == 1 and "--backend agy is already live" in r.stderr


def test_of_two_started_together_the_lower_pid_stays(sb, monkeypatch):
    monkeypatch.setenv("HOME", str(sb.home))
    me = os.getpid()
    with other_drain(sb, "claude", pid=me + 1):
        assert drain_hold.twin(REPO, "claude") is None, "the higher pid yields to us"
    with other_drain(sb, "claude", pid=me - 1):
        assert f"(pid {me - 1})" in drain_hold.twin(REPO, "claude")
    with other_drain(sb, "claude", pid=me + 1, repo="me/else"):
        assert drain_hold.twin(REPO, "claude") is None, "another repo's"


def test_a_mark_records_its_repo_and_backend_and_an_old_one_records_no_backend(
    sb, monkeypatch
):
    monkeypatch.setenv("HOME", str(sb.home))
    with other_drain(sb, "agy", pid=1), other_drain(sb, None, pid=2):
        assert run_hold.live_marks() == {"1": (REPO, "agy"), "2": (REPO, "")}
        assert set(run_hold.live_on(REPO, "claude")) == {"2"}
        assert set(run_hold.live_on(REPO, "agy")) == {"1", "2"}
        assert run_hold.live_drains() == {"1": REPO, "2": REPO}


def test_an_anchor_the_other_backends_live_drain_noted_first_is_not_noted_again(
    sb, monkeypatch
):
    """The race `anchors` cannot close: both read the queue, the other noted, this one's turn."""
    import drain_claims
    import drain_config

    monkeypatch.setenv("HOME", str(sb.home))
    posted = []
    ticket = {"state": "OPEN", "labels": [{"name": "ready-for-agent"}]}
    monkeypatch.setattr(
        drain_claims.drain_shell,
        "issue_view",
        lambda ctx, n, fields: {**ticket, "comments": [{"body": anchor(1)[1]}]},
    )
    monkeypatch.setattr(
        drain_claims.drain_shell, "asked", lambda fn, *args: posted.append(args)
    )
    ctx = type(
        "Ctx",
        (),
        {
            "repo": REPO,
            "backend": drain_config.CLAUDE,
            "tracker": SimpleNamespace(comment=None),
        },
    )()
    with other_drain(sb, "agy"):
        assert drain_claims.note_anchor(ctx, 1, drain_config.TICKET) is False
    assert posted == []
    assert drain_claims.note_anchor(ctx, 1, drain_config.TICKET) is True
    assert "(backend claude)" in posted[0][1]
