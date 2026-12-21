"""Tests for `drain`: the bundle chooser and the dispatch. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from pathlib import Path

import drain_config
import drain_dispatch
import drain_shell
import drain_work
import pytest
from drain_sandbox import SPEC, read
from drain_testlib import mem_issue


def test_once_builds_checks_merges_and_cleans_up(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    st = sb.state()
    assert [m[0] for m in st["merged"]] == [[1]]
    assert sb.labels(2) == ["ready-for-agent"]
    assert "implement-1" in read(sb.cleanup_log)
    assert (
        "merged:\n  #1  https://example.test/pull/101  m" + st["merged"][0][1]
        in r.stdout
    )


def test_the_chooser_is_run_in_auto_permission_mode(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once")
    assert sb.chooser_runs()[0]["argv"][2:] == ["--permission-mode", "auto"]


def test_a_plain_bundle_is_prepared_as_a_subagent_and_handed_to_the_host_session(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once")
    assert sb.dispatch_runs()[0]["argv"] == [
        "--repo",
        sb.repo,
        "--subagent",
        "--run",
        "drain-me__repo-1",
        "1",
    ]
    assert ["agent", "get", "repo-host"] in sb.herdr_calls()
    assert not any(c[:2] == ["agent", "start"] for c in sb.herdr_calls()), (
        "a host session already there is reused, not started"
    )
    (hand,) = sb.hands()
    assert hand[2] == "repo-host"
    assert (
        "/implement 1 --tier heavy --controller subagent --run drain-me__repo-1"
        in hand[3]
    )
    assert 'isolation "worktree"' in hand[3]
    assert "runfile.py clump drain-me__repo-1 --tickets 1 " in hand[3]
    assert (Path(sb.env["SPEC_RUN_CACHE_DIR"]) / "drain-me__repo-1.json").exists()


def test_a_spec_parent_is_handed_to_the_host_session_as_a_spec_run(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}})
    r = sb.drain("--once", env={"SPEC_SLICES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    (brief,) = [
        c
        for c in sb.herdr_calls()
        if c[:2] == ["agent", "prompt"] and "/implement-spec" in c[3]
    ]
    assert brief[2] == "repo-host"
    assert brief[3] == '/implement-spec 1 --slots 5 --controller "drain"'
    assert sb.hands() == []
    assert "--controller" not in sb.dispatch_runs()[0]["argv"], "no pane of its own"
    assert not [
        c
        for c in sb.herdr_calls()
        if c[:2] == ["agent", "start"] and c[2] != "repo-host"
    ]
    assert Path(sb.repo, ".claude", "worktrees", "spec-1").is_dir()
    assert "host session repo-host" in r.stdout


def test_a_missing_host_session_is_started_in_the_repos_workspace(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"HERDR_GONE": "1"})
    calls = sb.herdr_calls()
    assert [
        "tab",
        "create",
        "--workspace",
        "w1",
        "--cwd",
        sb.repo,
        "--label",
        "host",
        "--no-focus",
    ] in calls
    (start,) = [c for c in calls if c[:2] == ["agent", "start"]]
    assert start[2:6] == ["repo-host", "--kind", "claude", "--pane"]
    assert start[6] == "w9:p1"
    assert len(sb.hands()) == 1


def test_the_agents_bundle_is_one_pr_and_the_rest_stay_ready(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    r = sb.drain("--once", env={"TAKE": "2 3"})
    assert r.returncode == 0, r.stderr
    st = sb.state()
    assert st["merged"][0][0] == [1, 2, 3]
    assert [i["state"] for i in st["issues"].values()] == ["closed"] * 3 + ["open"]
    assert sb.labels(4) == ["ready-for-agent"]
    assert sb.dispatch_runs()[0]["argv"][-4:] == ["--clump", "1", "2", "3"]
    assert ["1", "drain bundle: 1 2 3 (of 3 candidates)"] in sb.state()["comments"][-1:]
    assert "#1 #2 #3" in r.stdout


def test_the_chooser_prompt_carries_each_candidates_body_and_comments_capped(sb):
    long_body = "needle " + "x" * 2000 + " TAILMARK\n## Blocked by\n\n- None\n"
    sb.write_state(
        {
            1: {},
            2: {"body": "Fix the parser\nin   two lines\n## Blocked by\n\n- None\n"},
            3: {"body": long_body},
        },
        comments=[["2", "later: also handle tabs"]],
    )
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    prompt = sb.chooser_runs()[0]["prompt"]
    assert (
        "- #2 ticket 2: Fix the parser in two lines ## Blocked by - None later: also handle tabs"
        in prompt
    )
    assert "needle" in prompt
    assert "TAILMARK" not in prompt
    assert len(prompt) < 1500


def test_the_choose_log_holds_the_prompt_the_chooser_judged_from_even_when_it_fails(sb):
    sb.write_state(
        {1: {}, 2: {"body": "distinctive-excerpt\n## Blocked by\n\n- None\n"}}
    )
    sb.drain("--once", env={"CHOOSER_FAIL": "1"})
    log = read(Path(sb.tmp, "logs", "me__repo-implement-1-choose.log"))
    assert "- #2 ticket 2: distinctive-excerpt" in log


def test_the_chooser_prompt_calls_a_drain_a_drain_not_a_run(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    prompt = sb.chooser_runs()[0]["prompt"]
    assert prompt.startswith("Bundle choice for an unattended drain. ")


def test_the_nudge_calls_a_drain_a_drain_not_a_run(sb):
    for pr_up, kind in (
        (True, drain_config.TICKET),
        (False, drain_config.TICKET),
        (False, drain_config.SPEC),
    ):
        assert drain_work.nudge_text("why.", pr_up, kind).startswith(
            "Unattended drain, no controller: "
        )


def test_the_nudge_and_the_resume_prompt_say_a_step_the_ticket_asks_for_means_no_pr_2227(
    monkeypatch,
):
    sent = []
    monkeypatch.setattr(
        drain_work, "prompt_agent", lambda ctx, agent, text: sent.append(text)
    )
    monkeypatch.setattr(drain_shell, "say", lambda *a, **k: None)
    for kind in (drain_config.TICKET, drain_config.SPEC):
        sent.clear()
        drain_work.resume(None, "agent", 1 if kind == drain_config.SPEC else None)
        texts = [drain_work.nudge_text("why.", False, kind), *sent]
        assert len(texts) == 2, kind
        for text in texts:
            assert drain_work.NO_PR_STEP in text, (kind, text)
            assert text.count("put no PR up") == 1, (kind, text)
    assert "no PR up: commit what you have" in drain_work.NO_PR_STEP


def test_a_candidate_with_no_body_and_no_comments_is_listed_as_empty_not_blank(sb):
    # A ticket unblocked by native dependencies alone can have an empty body; the
    # fake gh's frontier needs a `Blocked by` body to offer one, so call excerpt directly.

    import tracker_memory

    ctx = type(
        "Ctx",
        (),
        {
            "repo": "o/r",
            "tracker": tracker_memory.MemoryTracker(
                [mem_issue(2, ["ready-for-agent"])]
            ),
        },
    )()
    assert drain_dispatch.excerpt(ctx, 2) == "(empty body, no comments)"


def test_a_candidate_whose_body_cannot_be_read_is_listed_as_unread(sb):
    sb.write_state(
        {1: {}, 2: {}, 3: {"body": "readable body\n## Blocked by\n\n- None\n"}}
    )
    r = sb.drain("--once", env={"FAIL_VIEW": "2"})
    assert r.returncode == 0, r.stderr
    prompt = sb.chooser_runs()[0]["prompt"]
    assert "- #2 ticket 2: (body not read:" in prompt
    assert "- #3 ticket 3: readable body ## Blocked by - None" in prompt


def test_a_chooser_that_fails_or_says_nothing_usable_bundles_the_anchor_alone(sb):
    for env in (
        {"CHOOSER_FAIL": "1", "TAKE": "2"},
        {"CHOOSER_SAY": "no idea", "TAKE": "2"},
    ):
        sb.write_state({1: {}, 2: {}})
        sb.drain("--once", env=env)
        assert sb.dispatch_runs()[-1]["tickets"] == ["1"], env
        assert sb.labels(2) == ["ready-for-agent"], env
        Path(sb.dispatch_log).unlink()
        sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
        sb.git(sb.repo, "branch", "-D", "implement-1")


def test_a_chooser_pick_that_was_not_offered_or_is_below_the_anchor_is_dropped(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--anchor", "2", "--once", env={"CHOOSER_SAY": "drain bundle: 2 1 9 3 3"})
    assert sb.dispatch_runs()[0]["tickets"] == ["2", "3"]
    assert sb.labels(1) == ["ready-for-agent"]


def test_a_chooser_that_fails_leaves_a_comment_saying_so(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"CHOOSER_FAIL": "1", "TAKE": "2"})
    notes = [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]
    assert len(notes) == 1
    assert "the chooser exited 1" in notes[0]
    assert [b for i, b in sb.state()["comments"] if b.startswith("drain bundle:")] == [
        "drain bundle: 1 (of 1 candidates)"
    ], "the chooser note's digits must never read as bundle members"


def test_the_choosers_bundle_is_cut_to_bundle_max(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--once", "--bundle-max", "2", env={"TAKE": "2 3"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1", "2"]
    assert "at most 1 of them" in sb.chooser_runs()[0]["prompt"]
    assert sb.labels(3) == ["ready-for-agent"]


def test_a_pr_over_bundle_max_is_a_failed_build(sb):
    # The bundle comments name three tickets, one more than the cap, and the PR closes all three.
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain(
        "--once",
        "--bundle-max",
        "2",
        env={"TAKE": "2", "EXTRA_CLOSE": "3", "NOTE_EXTRA": "drain bundle: 1 3"},
    )
    assert "merged" not in sb.state()
    assert "over --bundle-max 2" in sb.handed_comment(1)[0]


def test_a_ticket_the_agent_claimed_but_the_pr_did_not_close_goes_back_to_ready(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once", env={"TAKE": "2", "UNCLOSED": "1"})
    st = sb.state()
    assert st["merged"][0][0] == [1]
    assert sb.labels(2) == ["ready-for-agent"]
    assert st["issues"]["2"]["assignees"] == []
    assert "stopped" not in r.stdout


def test_a_punctuated_chooser_answer_is_parsed_into_every_ticket(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain(
        "--once",
        env={"CHOOSER_SAY": "drain bundle: 1, 2,\nand 3.\ndrain bundle: 1, 2, 3."},
    )
    assert sb.dispatch_runs()[0]["tickets"] == ["1", "2", "3"]


def test_a_single_ticket_bundle_records_the_candidates_the_chooser_saw(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    sb.drain("--once", env={"TAKE": ""})
    assert ["1", "drain bundle: 1 (of 3 candidates)"] in sb.state()["comments"]


def test_a_chooser_that_echoes_the_count_does_not_pick_it_as_a_ticket(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    sb.drain("--once", env={"CHOOSER_SAY": "drain bundle: 1 (of 3 candidates)"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]


def test_a_bundle_with_no_candidates_says_zero(sb):
    sb.write_state({1: {}})
    sb.drain("--once")
    assert ["1", "drain bundle: 1 (of 0 candidates)"] in sb.state()["comments"]


def test_a_candidate_count_is_never_read_as_a_ticket(sb):
    # The count 3 equals ticket 3, another worker's live ticket: a failed
    # build of 1 must not hand it to Chris as part of 1's bundle.
    sb.write_state({1: {}, 2: {}, 3: {"labels": ["in-progress"]}, 4: {}, 5: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "TAKE": ""})
    assert ["1", "drain bundle: 1 (of 3 candidates)"] in sb.state()["comments"]
    assert sb.labels(3) == ["in-progress"]
    assert sb.handed_comment(3) == []


def test_a_bundle_comment_left_by_an_earlier_drain_touches_nothing(sb):
    # Ticket 5 is another worker's live ticket; the old note naming it
    # predates this drain's claim of ticket 1, so a failed bundle leaves it be.
    sb.write_state(
        {1: {}, 5: {"labels": ["in-progress"]}}, comments=[["1", "drain bundle: 5"]]
    )
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert "ready-for-human" in sb.labels(1)
    assert sb.labels(5) == ["in-progress"]
    assert sb.handed_comment(5) == []


def test_a_chooser_line_with_prose_beside_its_numbers_bundles_the_anchor_alone_and_says_why_2303(
    sb,
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--once", env={"CHOOSER_SAY": "drain bundle: 1 (not #2 or #3)"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    notes = [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]
    assert len(notes) == 1 and "not bare ticket numbers" in notes[0], notes


@pytest.mark.parametrize(
    "say", ["drain bundle: none", "drain bundle: 2 3", "drain bundle: 9"]
)
def test_a_chooser_line_with_no_anchor_first_bundles_the_anchor_alone_and_says_why_2303(
    sb, say
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--once", env={"CHOOSER_SAY": say})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ], say


def test_backend_agy_runs_bundle_chooser_via_agy_with_zero_claude(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain("--backend", "agy", "--once", env={"TAKE": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sb.dispatch_runs()[0]["tickets"] == ["1", "2"]
    assert not sb.claude_calls()
    (call,) = sb.agy_calls()
    assert call[call.index("--model") + 1] == "gemini-4-hydrogen-high"
    assert call[call.index("--mode") + 1] == "accept-edits"
    assert call[call.index("--output-format") + 1] == "json"
    assert "-p" in call


@pytest.mark.parametrize(
    "argv, antigravity_agent, expect_agy",
    [
        (["--once"], "1", True),
        (["--once"], "", False),
        (["--backend", "claude", "--once"], "1", False),
    ],
)
def test_antigravity_agent_selects_agy_unless_overridden(
    sb, argv, antigravity_agent, expect_agy
):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(*argv, env={"ANTIGRAVITY_AGENT": antigravity_agent})
    assert r.returncode == 0, r.stdout + r.stderr
    assert bool(sb.agy_calls()) is expect_agy
    assert bool(sb.claude_calls()) is (not expect_agy)
    if not expect_agy:
        assert sb.dispatch_runs()[0]["antigravity_agent"] is None


def test_backend_agy_scrubs_herdr_and_merges_user_permissions(sb):
    settings = Path(sb.home, ".gemini", "antigravity-cli", "settings.json")
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(
        '{"permissions": {"allow": ["command(gh)"], "deny": ["mcp(x)"], "ask": ["command(rm)"]}}'
    )
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(
        "--backend",
        "agy",
        "--once",
        env={"HERDR_PANE_ID": "w1:p1", "HERDR_SOCKET_PATH": "/tmp/h.sock"},
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert read(Path(sb.home, "agy-herdr")) == "[]"
    (call,) = sb.agy_calls()
    import json

    perms = json.loads(call[call.index("--settings") + 1])["permissions"]
    assert "command(gh)" in perms["allow"]
    assert "command(*)" in perms["allow"]
    assert perms["deny"] == ["mcp(x)"]
    assert perms["ask"] == ["command(rm)"]


def test_backend_agy_missing_login_stops_drain_without_starting_agy_or_claude(sb):
    from gemini_usage_fixtures import token_path

    token_path(sb.home).unlink()
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 1
    assert "stopped: agy not logged in" in r.stdout
    assert not sb.agy_calls()
    assert not sb.claude_calls()
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]
    assert sb.handed_comment(1) == []
    assert any("drain anchor withdrawn:" in b for _, b in sb.state()["comments"])


def test_backend_agy_quota_in_chooser_stops_drain_without_retry_or_claude(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--backend", "agy", "--once", env={"FAKE_MODE": "quota"})
    assert r.returncode == 1
    assert "stopped: agy quota reached" in r.stdout
    assert len(sb.agy_calls()) == 1
    assert not sb.claude_calls()
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]
    assert sb.handed_comment(1) == []
    assert any("drain anchor withdrawn:" in b for _, b in sb.state()["comments"])


def test_backend_agy_chooser_non_quota_failure_still_bundles_anchor_alone(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--backend", "agy", "--once", env={"CHOOSER_FAIL": "1", "TAKE": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert not sb.claude_calls()
    notes = [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]
    assert len(notes) == 1 and "the chooser exited 1" in notes[0]
