"""Tests for `drain`: a `claude` and an `agy` drain work one repo side by side, and each leaves
the tickets the other's live drain owns alone (#3362). The sandbox: `drain/drain_sandbox.py`; a
held mark under `~/.cache/drain/alive` stands in for the other drain.
"""

import contextlib
import fcntl
import os
from pathlib import Path
from types import SimpleNamespace

import run_hold
from drain_work_handoff_test import _seed_mixed_clump, add_worktree, push_open_pr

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


def test_a_note_naming_no_backend_belongs_to_any_live_drain(sb):
    sb.write_state({1: {}, 2: {}}, comments=[anchor(1, "")])
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout


def test_a_second_drain_of_the_same_backend_exits_naming_the_live_one_before_anything_else(
    sb, monkeypatch
):
    sb.write_state({1: {}}, comments=[anchor(1, "claude")])
    hand_dispatch(sb, 1)
    before = sb.raw_state()
    monkeypatch.setenv("HOME", str(sb.home))
    with run_hold.drain_slot(REPO, "claude") as holder:
        assert holder is None
        r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stderr == (
        f"drain.py: a drain of --backend claude is already live on {REPO} "
        f"(pid {os.getpid()})\n"
    )
    assert sb.raw_state() == before and sb.dispatch_runs() == []


def test_the_slot_of_a_backend_is_taken_once_whatever_the_pids_and_goes_with_its_holder(
    sb, monkeypatch
):
    monkeypatch.setenv("HOME", str(sb.home))
    with run_hold.drain_slot(REPO, "claude") as first:
        with run_hold.drain_slot(REPO, "claude") as second:
            assert (first, second) == (None, str(os.getpid()))
        with run_hold.drain_slot(REPO, "agy") as other:
            assert other is None, "the other backend has its own"
        with run_hold.drain_slot("me/else", "claude") as elsewhere:
            assert elsewhere is None, "so has another repo"
    with run_hold.drain_slot(REPO, "claude") as again:
        assert again is None


def test_a_live_drain_whose_mark_records_no_backend_is_yielded_to(sb):
    sb.write_state({1: {}})
    with other_drain(sb, None, pid=4242):
        r = sb.drain("--once")
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stderr.startswith(
        "drain.py: a live drain (pid 4242) on me/repo records no backend"
    )
    assert sb.dispatch_runs() == []


def test_a_drain_of_the_other_backend_is_no_reason_to_refuse(sb):
    sb.write_state({1: {}})
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_the_agy_backend_is_refused_beside_another_agy_drain(sb, monkeypatch):
    sb.write_state({1: {}})
    monkeypatch.setenv("HOME", str(sb.home))
    with run_hold.drain_slot(REPO, "agy"):
        r = sb.drain("--once", "--backend", "agy")
    assert r.returncode == 1
    assert r.stderr.startswith("drain.py: a drain of --backend agy is already live")


def test_a_drains_own_mark_records_its_repo_and_backend_and_an_old_one_records_no_backend(
    sb, monkeypatch
):
    monkeypatch.setenv("HOME", str(sb.home))
    with (
        run_hold.drain_mark(pid=5, repo=REPO, backend="agy"),
        other_drain(sb, None, pid=2),
        other_drain(sb, "agy", pid=3, repo="me/else"),
    ):
        assert run_hold.live_marks() == {
            "5": (REPO, "agy"),
            "2": (REPO, ""),
            "3": ("me/else", "agy"),
        }
        assert set(run_hold.live_on(REPO, "claude")) == {"2"}
        assert set(run_hold.live_on(REPO, "agy")) == {"5", "2"}
        assert set(run_hold.live_on(REPO, "agy", exclude=5)) == {"2"}
        assert set(run_hold.live_on(REPO, None)) == {"5", "2"}
        assert run_hold.live_drains() == {"5": REPO, "2": REPO, "3": "me/else"}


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


def clump_case(sb, owner, *, pr, note=None):
    """In-progress #1 of `owner`, its clump unsettled, with or without an open PR."""
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}}, comments=[note or anchor(1, owner)]
    )
    _seed_mixed_clump(sb, 1, owner)
    if pr:
        push_open_pr(sb, 1)


def test_a_live_agy_drain_keeps_its_clump_with_no_pr_and_the_claude_drain_takes_the_next(
    sb,
):
    clump_case(sb, "agy", pr=False)
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert "in-progress under" not in r.stdout
    assert "kept: #1 is another backend's" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[2]], r.stdout


def test_a_live_agy_drain_keeps_its_clump_with_an_open_pr_and_runs_the_seam_for_the_next_only(
    sb,
):
    clump_case(sb, "agy", pr=True)
    sb.set_seam(f"echo ran >> {sb.seam_log}")
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert sb.seam_runs() == ["ran"], "#2's run, and none for #1's PR"
    assert [m[0] for m in sb.state()["merged"]] == [[2]], r.stdout


def test_a_live_agy_drain_keeps_its_pr_the_seam_deferred(sb):
    clump_case(sb, "agy", pr=True)
    sb.set_seam("echo not now; exit 75")
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert "kept: #1 is another backend's" in r.stdout
    assert not [b for pr, b in sb.raw_state().get("pr_comments", []) if pr == "101"], (
        "no deferred note on the PR of #1"
    )


def test_with_the_agy_drain_dead_the_clump_with_an_open_pr_is_merged_as_before(sb):
    clump_case(sb, "agy", pr=True)
    r = sb.drain("--once", env={"HERDR_STATUS": "working"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout


def test_a_claude_drains_own_clump_under_a_note_naming_no_backend_is_still_resumed(sb):
    clump_case(sb, "claude", pr=True, note=anchor(1, ""))
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout


def test_a_clump_of_the_other_backend_under_a_note_naming_none_is_its_drains(sb):
    clump_case(sb, "agy", pr=True, note=anchor(1, ""))
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[2]], r.stdout


def test_resuming_a_dead_agy_drains_pr_posts_a_takeover_note(
    sb,
):
    clump_case(sb, "agy", pr=True)
    r = sb.drain("--once", env={"HERDR_STATUS": "working"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    notes = [b for n, b in sb.state()["comments"] if n == "1"]
    assert "drain anchor: implement-1 (backend claude) taken over" in notes


def test_a_restarted_agy_drain_leaves_a_ticket_the_claude_drain_took_over(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[
            anchor(1),
            ["1", "drain anchor: implement-1 (backend claude) taken over"],
        ],
    )
    _seed_mixed_clump(sb, 1, "agy")
    push_open_pr(sb, 1)
    with other_drain(sb, "claude"):
        r = sb.drain("--once", "--backend", "agy", env={"HERDR_STATUS": "working"})
    assert not sb.state().get("merged"), r.stdout
    assert "kept: #1 is another backend's" in r.stdout


def test_a_takeover_note_starts_no_bundle_and_does_not_undo_a_hand_over(monkeypatch):
    import drain_claims

    took = "drain anchor: implement-1 (backend claude) taken over"
    comments = [
        {"body": "drain anchor: implement-1 (backend agy)"},
        {"body": "drain bundle: 1 2 (of 1 candidates)"},
        {"body": "drain could not land this ticket (x)"},
        {"body": took},
    ]
    monkeypatch.setattr(
        drain_claims.drain_shell, "issue_view", lambda ctx, n, f: {"comments": comments}
    )
    assert drain_claims.noted(None, 1) == {2}
    assert drain_claims.handed_over(None, 1) is True
    assert drain_claims.anchor_kind(took, 1) == "ticket"
    assert drain_claims.anchor_backend(took) == "claude"


def test_an_anchor_its_dispatch_withdrew_is_nobodys_and_the_next_drain_takes_the_ticket(
    sb,
):
    withdrawn = ["1", "drain anchor withdrawn: its dispatch claimed nothing"]
    sb.write_state({1: {}}, comments=[anchor(1), withdrawn])
    with other_drain(sb, "agy"):
        r = sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], r.stdout
