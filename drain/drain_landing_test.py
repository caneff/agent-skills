"""Tests for `drain`: the open PR of a handed-over ticket that Chris relabelled
`ready-for-agent` is landed, not rebuilt over (#2632). The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from pathlib import Path
from types import SimpleNamespace

from drain_work_handoff_test import HANDED, push_open_pr


def landing(sb, issues=None, comments=None):
    sb.write_state(issues or {1: {}}, comments=comments or HANDED)
    push_open_pr(sb, 1)


def test_a_readied_ticket_with_a_passing_open_pr_is_merged_and_cleaned_up(sb):
    landing(sb)
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "landing: #1" in r.stdout
    assert "bundle ended: #1  merged" in r.stdout
    assert "kept:" not in r.stdout
    assert sb.dispatch_runs() == [] and sb.prompts() == [] and sb.hands() == []
    assert "implement-1" in Path(sb.cleanup_log).read_text()


def test_a_failing_per_change_command_hands_the_ticket_back_once_and_keeps_the_pr(sb):
    landing(sb)
    sb.set_seam("false")
    r = sb.drain("--once")
    assert "handed to Chris" in r.stdout
    assert "ready-for-human" in sb.labels(1) and "ready-for-agent" not in sb.labels(1)
    assert len(sb.handed_comment(1)) == 2, "the earlier hand-over and one new"
    assert not sb.state().get("merged")
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")
    assert Path(sb.worktree(1)).is_dir()
    assert sb.dispatch_runs() == [] and sb.prompts() == []


def test_a_draft_pr_is_handed_back_and_not_merged(sb):
    landing(sb)
    st = sb.state()
    st["prs"]["implement-1"]["draft"] = True
    sb.save(st)
    r = sb.drain("--once")
    assert "handed to Chris" in r.stdout
    assert not sb.state().get("merged")
    assert "ready-for-human" in sb.labels(1)


def test_a_pr_that_does_not_close_the_anchor_is_handed_back_and_not_merged(sb):
    landing(sb, {1: {}, 2: {}})
    st = sb.state()
    st["prs"]["implement-1"]["closes"] = [2]
    sb.save(st)
    r = sb.drain("--once")
    assert "does not close the anchor #1" in r.stdout
    assert not sb.state().get("merged")


def test_every_ticket_the_pr_closes_goes_back_to_chris_when_it_fails(sb):
    landing(
        sb,
        {1: {}, 2: {}},
        [*HANDED[:1], ["1", "drain bundle: 1 2 (of 2 candidates)"], HANDED[1]],
    )
    st = sb.state()
    st["prs"]["implement-1"]["closes"] = [1, 2]
    sb.save(st)
    sb.set_seam("false")
    sb.drain("--once")
    assert "ready-for-human" in sb.labels(1) and "ready-for-human" in sb.labels(2)
    assert "ready-for-agent" not in sb.labels(2)


def test_a_pr_that_also_closes_a_human_held_ticket_is_kept_and_names_it(sb):
    landing(sb, {1: {}, 2: {"labels": ["ready-for-human"]}})
    st = sb.state()
    st["prs"]["implement-1"]["closes"] = [1, 2]
    sb.save(st)
    r = sb.drain("--once")
    assert "kept: #1 implement-1 has an open PR" in r.stdout
    assert "#2" in r.stdout.split("kept: #1", 1)[1].splitlines()[0]
    assert not sb.state().get("merged")
    assert "ready-for-agent" in sb.labels(1)
    assert sb.dispatch_runs() == []
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


def test_an_open_pr_that_cannot_be_read_neither_merges_nor_moves_the_branch(sb):
    landing(sb)
    r = sb.drain("--once", env={"FAIL_PR_LIST": "1"})
    assert "kept: #1 implement-1" in r.stdout + r.stderr
    assert "could not be checked" in r.stdout + r.stderr
    assert (r.stdout + r.stderr).count("kept: #1") == 1
    assert not sb.state().get("merged")
    assert "moved aside" not in r.stdout
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")
    assert sb.dispatch_runs() == []


def test_door_held_landings_hand_chris_his_lines_and_do_not_stop_the_loop(sb):
    sb.write_state(
        {1: {}, 2: {}},
        comments=[*HANDED, ["2", "drain anchor: implement-2"], ["2", HANDED[1][1]]],
    )
    push_open_pr(sb, 1)
    push_open_pr(sb, 2)
    st = sb.state()
    for pr in st["prs"].values():
        pr["body"] = pr["body"].replace(
            "two-way: nothing", "one-way: a version published"
        )
    sb.save(st)
    r = sb.drain()
    assert "bundles in a row" not in r.stdout, r.stdout
    assert r.stdout.count("handed to Chris: https://") == 2, r.stdout
    assert not sb.state().get("merged")
    assert any("! gh pr merge 101 --repo " in c for c in sb.handed_comment(1))


def test_a_ticket_whose_workspace_is_gone_but_whose_branch_and_pr_remain_is_landed(sb):
    landing(sb)
    sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.dispatch_runs() == [], r.stdout


def test_a_ticket_another_claim_holds_is_not_handed_back_with_the_landing(sb):
    landing(
        sb,
        {1: {}, 2: {"labels": ["ready-for-agent", "in-progress"]}},
        [*HANDED[:1], ["1", "drain bundle: 1 2 (of 2 candidates)"], HANDED[1]],
    )
    st = sb.state()
    st["prs"]["implement-1"]["closes"] = [1, 2]
    sb.save(st)
    sb.set_seam("false")
    sb.drain("--once")
    assert "ready-for-human" in sb.labels(1)
    assert "ready-for-human" not in sb.labels(2)
    assert not any("no worker ran" not in c for c in sb.handed_comment(1)[1:])


def test_anchor_names_the_ticket_to_work_and_no_other_is_landed_first(sb):
    landing(sb, {1: {}, 2: {}})
    r = sb.drain("--once", "--anchor", "2")
    assert [m[0] for m in sb.state()["merged"]] == [[2]]
    assert "landing:" not in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]


def test_a_deferred_landing_is_reported_once_and_not_tried_in_a_loop(sb):
    landing(sb)
    sb.set_seam("exit 75")
    r = sb.drain()
    assert "deferred" in r.stdout
    assert r.stdout.count("bundle ended: #1") == 1, r.stdout
    assert not sb.state().get("merged")
    assert "ready-for-agent" in sb.labels(1)


def test_a_failed_landing_leaves_an_already_closed_ticket_of_the_pr_alone(sb):
    landing(
        sb,
        {1: {}, 2: {"state": "closed"}},
        [*HANDED[:1], ["1", "drain bundle: 1 2 (of 2 candidates)"], HANDED[1]],
    )
    st = sb.state()
    st["prs"]["implement-1"]["closes"] = [1, 2]
    sb.save(st)
    sb.set_seam("false")
    sb.drain("--once")
    assert "ready-for-human" in sb.labels(1)
    assert "ready-for-human" not in sb.labels(2)


def test_a_slices_open_pr_is_still_kept_and_said(sb):
    sb.spec_state(slices=(2,))
    st = sb.state()
    st["comments"] = [["2", c] for c in ("drain anchor: implement-2", HANDED[1][1])]
    sb.save(st)
    push_open_pr(sb, 2)
    r = sb.drain("--once")
    assert "kept: #2 implement-2 has an open PR" in r.stdout, r.stdout
    assert "landing:" not in r.stdout


def test_find_says_and_keeps_a_pr_whose_closing_tickets_cannot_be_read(
    monkeypatch, capsys
):
    import drain_claims
    import drain_config
    import drain_errors
    import drain_landing
    import drain_shell

    def unread(*_):
        raise drain_errors.DrainError("gh down")

    monkeypatch.setattr(drain_claims, "kept_workspace", lambda *_: "/ws")
    monkeypatch.setattr(drain_claims, "handed_over", lambda *_: True)
    monkeypatch.setattr(drain_claims, "_KEPT_SAID", set())
    monkeypatch.setattr(drain_shell, "git", lambda *a, **k: "sha")
    monkeypatch.setattr(drain_shell, "open_pr", lambda *_: {"number": 5, "url": "u"})
    monkeypatch.setattr(drain_shell, "asked", unread)
    queue = [(1, "t", drain_config.TICKET)]
    assert (
        drain_landing.find(
            SimpleNamespace(tracker=SimpleNamespace(pr_view=None), root="."),
            queue,
            set(),
            None,
        )
        is None
    )
    assert "kept: #1 implement-1 (its open PR could not be checked: gh down)" in (
        capsys.readouterr().out
    )
