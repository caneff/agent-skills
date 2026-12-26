import re
import signal
import subprocess
from pathlib import Path

import drain_config
import drain_seam
import pytest
from drain_sandbox import SPEC
from drain_seam_extra_test import extra_env, extra_judge_runs, set_extra
from drain_testlib import AT_HEAD, handed, pr_comments


def order(result, *marks):
    return [m for x in result.stdout.splitlines() for m in marks if x.startswith(m)]


def merged_into(sb):
    return sb.state().get("merged_into", [])


def on_origin(sb, ref):
    sb.git(sb.repo, "fetch", "-q", "origin")
    return sb.git(sb.repo, "ls-tree", "--name-only", f"origin/{ref}").splitlines()


def finishes(sb):
    return [c[3] for c in sb.hands() if "references/finish.md" in c[3]]


def agent_tree(sb, n=1):
    return Path(sb.repo, ".claude", "worktrees", f"agent-a{n}")


def spec_prompts(sb):
    return [c for c in sb.herdr_calls() if "/implement-spec " in " ".join(c)]


def test_a_two_slice_spec_is_built_and_merged_into_its_branch_one_slice_after_the_other(
    sb,
):
    sb.spec_state()
    r = sb.drain("--anchor", "1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]
    marks = (
        "bundle started: #2",
        "bundle ended: #2  merged",
        "bundle started: #3",
        "bundle ended: #3  merged",
        "bundle started: #1",
        "bundle ended: #1 #2 #3  merged",
    )
    assert order(r, *marks) == list(marks), r.stdout
    assert "work-2.txt" in on_origin(sb, "implement-3"), "built on the first slice"
    assert [i["state"] for i in sb.state()["issues"].values()] == ["closed"] * 3
    assert [m[0] for m in sb.state()["merged"]] == [[1, 2, 3]], "one PR into main"
    assert "specs:\n  #1  its finish merged" in r.stdout
    assert spec_prompts(sb) == []
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["3"]]
    (brief,) = finishes(sb)
    assert "implement-spec/references/finish.md and finish spec #1 of me/repo" in brief
    assert "git switch spec-1" in brief
    assert "--unlock-agent a1 spec-1" in Path(sb.cleanup_log).read_text()


def test_until_its_finish_merges_a_specs_landed_slices_stay_open(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--max", "2")
    assert "work-2.txt" not in on_origin(sb, "main")
    assert [i["state"] for i in sb.state()["issues"].values()] == ["open"] * 3
    assert "in-progress" in sb.labels(1)
    assert finishes(sb) == [] and "ended: --max 2 reached" in r.stdout


def landed(sb, **kw):
    sb.spec_state(**kw)
    sb.drain("--anchor", "1", "--max", "2")
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


def test_a_finish_workers_question_goes_to_chris_and_nothing_merges_to_main(sb):
    landed(sb)
    r = sb.drain(env={"FAIL_TICKETS": "1"})
    assert "idle with no PR" in handed(sb, 1)
    assert "ready-for-human" in sb.labels(1)
    assert sb.labels(2) == sb.labels(3) == ["in-progress"], "the landed slices stay"
    assert "merged" not in sb.state()
    assert "specs:\n  #1  its finish handed to Chris" in r.stdout
    (resume,) = sb.prompts()
    assert "SendMessage" in resume[3] and "references/finish.md" in resume[3]


@pytest.mark.parametrize(
    "others",
    [
        {},
        {"2": {"labels": ["ready-for-human"]}},  # Chris merged its PR by hand
        {
            "7": {
                "body": "Part of other/repo#12\n\n## Blocked by\n\n- #9\n",
                "labels": ["ready-for-agent"],
            }
        },
    ],
    ids=["alone", "landed-slice-left-labelled", "malformed-ticket"],
)
def test_a_finish_chris_readied_again_is_started_afresh(sb, others):
    landed(sb, extra={7: {"labels": []}, 9: {"labels": []}})
    sb.drain(env={"FAIL_TICKETS": "1"})
    st = sb.raw_state()
    st["issues"]["1"]["labels"] = ["ready-for-agent", "spec"]
    for n, change in others.items():
        st["issues"][n].update(change)
    sb.save(st)
    sb.git(sb.repo, "worktree", "remove", "--force", str(agent_tree(sb)))
    r = sb.drain()
    assert "moved aside: #1 branch spec-1 -> attempt-1-1" in r.stdout
    assert len(finishes(sb)) == 2
    assert [m[0] for m in sb.state()["merged"]] == [[1, 2, 3]], r.stdout


@pytest.mark.parametrize("env", [{}, {"PR_ON_PROMPT": "1"}])
def test_a_drain_killed_while_the_finish_worker_is_out_resumes_it(sb, env):
    landed(sb)
    hold = sb.tmp / "hold"
    hold.touch()
    proc = sb.drain_live(env={"HERDR_HOLD_FILE": str(hold), **env})
    for line in proc.stdout:
        if line.startswith("worker: working spec-1"):
            break
    proc.send_signal(signal.SIGKILL)
    proc.communicate()
    hold.unlink()
    assert "merged" not in sb.state()
    r = sb.drain(env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(finishes(sb)) == 1, "never started twice"
    assert ("resumed: repo-host was idle" in r.stdout) is bool(env)
    assert [b for b in sb.state()["prs"] if b == "spec-1"] == ["spec-1"]
    assert [m[0] for m in sb.state()["merged"]] == [[1, 2, 3]], r.stdout


def test_a_finish_counts_as_one_ticket_toward_max(sb):
    landed(sb, extra={5: {}})
    r = sb.drain("--max", "2")
    assert [m[0] for m in sb.state()["merged"]] == [[1, 2, 3], [5]], r.stdout


def test_a_one_way_integration_pr_is_chriss_to_merge(sb):
    landed(sb)
    sb.drain(env={"DOOR": "Door: one-way: a live check is owed after merge (#2)"})
    assert "merged" not in sb.state()
    comment = handed(sb, 1)
    assert "gh pr merge 101" in comment
    assert re.search(r"merge-cleanup --repo \S+ --unlock-agent a1 spec-1", comment)


def test_an_integration_pr_that_leaves_a_slice_open_is_not_merged(sb):
    landed(sb)
    sb.drain(env={"LEAVE_OUT": "3"})
    assert "merged" not in sb.state()
    assert "does not close #3 of spec #1" in handed(sb, 1)


def test_a_red_seam_on_the_integration_pr_goes_to_chris(sb):
    landed(sb)
    sb.set_seam("test ! -e work-3.txt")
    sb.drain()
    assert "merged" not in sb.state()
    assert "seam `test ! -e work-3.txt` failed" in handed(sb, 1)


def test_a_finish_waits_for_room_like_any_worker(sb):
    landed(sb)
    r = sb.drain(env={"AWAIT_BOUND_TIMES": "1"})
    assert "waiting: #1's finish, no room for a worker" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1, 2, 3]]


def test_a_spec_whose_slices_were_all_closed_by_hand_has_no_finish(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once", env={"FAIL_TICKETS": "2"})
    st = sb.raw_state()
    for n in "23":
        st["issues"][n]["state"] = "closed"
    sb.save(st)
    r = sb.drain()
    assert finishes(sb) == []
    assert "none landed on its branch: close by hand" in r.stdout


def test_a_slices_question_is_a_stuck_ticket_and_starts_no_later_slice(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"FAIL_TICKETS": "2"})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert "idle with no PR" in handed(sb, 2)
    assert "ready-for-human" in sb.labels(2)
    assert "in-progress" in sb.labels(1), "the spec stays drain's to resume"
    assert sb.handed_comment(1) == []
    assert "spec: #1 slice #2 is ready-for-human" in r.stdout


def test_a_slice_drain_handed_over_and_chris_landed_lets_the_next_one_start(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", env={"FAIL_TICKETS": "2"})
    st = sb.raw_state()
    st["merged_prs"] = {"spec-1": ["Closes #2"]}
    sb.save(st)
    sb.drain("--once")
    assert merged_into(sb) == [["103", "spec-1"]]


@pytest.mark.parametrize("label", ["needs-info", "needs-triage"])
def test_a_slice_that_is_not_ready_for_agent_starts_no_worker(sb, label):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"]["labels"] = [label]
    sb.save(st)
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert "ready for its finish" not in r.stdout
    assert any(
        x.startswith("spec: #1 ") and "#3 is" in x for x in r.stdout.splitlines()
    ), r.stdout


@pytest.mark.parametrize(
    "slice_",
    [
        {"labels": ["needs-info"]},
        {"labels": ["ready-for-human"], "assignees": ["me"]},
    ],
)
def test_a_held_slice_holds_a_ready_one_behind_it(sb, slice_):
    sb.spec_state(slices=(2, 3, 4))
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"].update(slice_)
    sb.save(st)
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert f"spec: #1 slice #3 is {slice_['labels'][0]}" in r.stdout


def test_an_anchored_spec_with_nothing_to_start_is_not_swapped_for_another_ticket(sb):
    sb.spec_state(extra={5: {}})
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"]["labels"] = ["needs-info"]
    sb.save(st)
    r = sb.drain("--anchor", "1", "--once")
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    why = "--anchor #1 has nothing to start: slice #3 is needs-info"
    assert r.returncode == 1 and f"stopped: {why}" in r.stdout


def test_an_anchored_spec_another_session_claimed_is_not_resumed(sb):
    sb.spec_state(extra={5: {}})
    st = sb.raw_state()
    st["issues"]["1"]["labels"] = ["in-progress", "spec"]
    sb.save(st)
    r = sb.drain("--anchor", "1", "--once")
    assert r.returncode == 1 and sb.dispatch_runs() == []
    assert "stopped: --anchor #1 " in r.stdout and "resuming:" not in r.stdout


def test_a_readied_slice_whose_pr_is_still_open_is_not_dispatched_again(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", env={"DOOR": ""})
    st = sb.raw_state()
    st["issues"]["2"]["labels"] = ["ready-for-agent"]
    sb.save(st)
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert "spec: #1 slice #2's workspace is kept" in r.stdout


@pytest.mark.parametrize("argv", [(), ("--anchor", "1")])
def test_a_drain_run_again_after_the_first_slice_merged_starts_the_second(sb, argv):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]]
    r = sb.drain(*argv)
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["3"]]
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


@pytest.mark.parametrize("spec", [1, 9])  # 9: its slices are the older claims
def test_a_drain_that_stopped_with_a_slice_in_flight_resumes_that_slice(sb, spec):
    sb.write_state({spec: SPEC, 2: {"parent": spec}, 3: {"parent": spec}})
    # the look at the worker fails until the drain gives up: the slice's PR is left open
    r = sb.drain("--anchor", str(spec), env={"FAIL_PR_LIST": "dispatched"})
    assert merged_into(sb) == [], r.stdout
    st = sb.raw_state()
    st["issues"]["2"]["labels"] = ["in-progress"]
    st["comments"] = [c for c in st["comments"] if "could not land" not in c[1]]
    sb.save(st)
    sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["3"]]
    assert merged_into(sb) == [["102", f"spec-{spec}"], ["103", f"spec-{spec}"]]


def test_a_slice_claimed_by_another_session_starts_none_past_it(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"]["labels"] = ["in-progress"]
    sb.save(st)
    r = sb.drain()
    assert len(sb.dispatch_runs()) == 1
    assert "spec: #1 slice #3 is claimed by another session" in r.stdout


def test_a_slice_pr_opened_against_the_default_branch_is_not_merged(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"PR_BASE": "main"})
    assert merged_into(sb) == [] and "merged" not in sb.state()
    assert "targets main, not spec-1" in handed(sb, 2)
    assert "work-2.txt" not in on_origin(sb, "spec-1"), r.stdout


@pytest.mark.parametrize(
    ("env", "why"),
    [
        ({"NO_ANCHOR": "1"}, "does not close the anchor #2"),
        ({"DOOR": ""}, "no bare `Door: two-way`"),
    ],
)
def test_a_slice_pr_body_missing_a_field_is_not_merged(sb, env, why):
    sb.spec_state()
    sb.drain("--anchor", "1", env=env)
    assert merged_into(sb) == []
    assert why in handed(sb, 2)


def test_a_one_way_slice_merges_into_the_spec_branch(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once", env={"DOOR": "Door: one-way: data deleted"})
    assert merged_into(sb) == [["102", "spec-1"]]


def test_a_slice_blocked_by_the_one_before_it_starts_once_that_has_landed(sb):
    sb.spec_state(
        slices=(),
        extra={2: {"parent": 1}, 3: {"parent": 1, "body": "## Blocked by\n\n- #2\n"}},
    )
    sb.drain("--anchor", "1")
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


def test_a_slice_is_its_own_bundle_whatever_else_is_ready(sb):
    sb.spec_state(extra={5: {}})
    sb.drain("--anchor", "1", "--once", env={"TAKE": "5"})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert sb.chooser_runs() == []


def test_a_slice_a_plain_ticket_blocks_starts_after_that_ticket_lands(sb):
    sb.spec_state(
        slices=(),
        extra={
            2: {"parent": 1},
            3: {"parent": 1, "body": "## Blocked by\n\n- #5\n"},
            5: {},
        },
    )
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["5"], ["3"]], r.stdout
    assert "spec: #1 spec with no dispatchable slice: #3 blocked by #5" in r.stdout


@pytest.mark.parametrize("moved", [{}, {"RESET_TO_OLD": "1"}])
def test_a_slices_green_worker_run_at_its_head_is_the_merges_run(sb, moved):
    sb.set_seam('echo full >> "$SEAM_LOG"')
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "main's tip")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--once", env={"SEAM_AT": AT_HEAD, **moved})
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == []


def test_a_slice_with_no_green_run_at_its_head_runs_once_on_the_spec_branch(sb):
    sb.set_seam('ls | grep work- | xargs echo >> "$SEAM_LOG"')
    sb.spec_state()
    # each slice is built one commit behind, so #3's head lacks #2's work
    sb.drain("--anchor", "1", "--max", "2", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["work-2.txt", "work-2.txt work-3.txt"]


def declare(sb, line):
    with Path(sb.repo, "AGENTS.md").open("a") as f:
        f.write(line + "\n")
    sb.git(sb.repo, "commit", "-qam", "declare")
    sb.git(sb.repo, "push", "-q", "origin", "main")


def test_a_slice_under_a_declared_slice_scope_owes_no_extra_run(sb):
    set_extra(sb)
    declare(sb, "- **Slice**: `true`")
    sb.spec_state()
    env = extra_env(SEAM_AT=AT_HEAD)
    r = sb.drain("--anchor", "1", "--once", env=env)
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == [] and extra_judge_runs(sb) == []


def scoped(sb, value, narrowed="sh note.sh narrowed --changed origin/main"):
    """A repo whose `Slice` line is `value`; `note.sh` logs and lists by its arguments."""
    script = 'echo "$*" >> "$SEAM_LOG"\necho a.test.sh\ntest -z "$RED"\n'
    Path(sb.repo, "note.sh").write_text(script)
    sb.set_seam("sh note.sh full", narrowed=narrowed)
    declare(sb, f"- **Slice**: {value}")
    sb.spec_state()


def test_a_slice_with_no_green_run_runs_and_lists_the_slice_command(sb):
    scoped(sb, "`sh note.sh slice --changed origin/main`")
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    ran = "slice --changed origin/spec-1"
    assert sb.seam_runs() == [f"{ran} --list", ran]
    (comment,) = pr_comments(sb)
    assert comment.startswith(
        f"selector: listed 1 suite from `sh note.sh {ran} --list`"
    )


def test_a_chained_slice_command_is_listed_by_the_listing_line(sb):
    scoped(sb, "`sh note.sh one && sh note.sh two`")
    declare(sb, "- **Listing**: `sh note.sh list --changed origin/main`")
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    listing = "list --changed origin/spec-1"
    assert sb.seam_runs() == [listing, "one", "two"]
    (comment,) = pr_comments(sb)
    assert comment.startswith(f"selector: listed 1 suite from `sh note.sh {listing}`")
    # the command itself has no `--changed`: it is as wide as declared, and that is said
    assert "so it runs as declared, not against origin/spec-1" in r.stdout


def test_a_slice_listing_needs_no_narrowed_line(sb):
    scoped(sb, "`sh note.sh slice`", narrowed=None)
    sb.drain("--anchor", "1", "--once")
    (comment,) = pr_comments(sb)
    assert comment.startswith("selector: listed 1 suite from `sh note.sh slice --list`")


def test_a_red_slice_is_compared_by_the_slice_command_on_the_spec_branch(sb):
    scoped(sb, "`sh note.sh slice`")
    r = sb.drain("--anchor", "1", "--once", env={"RED": "1"})
    assert merged_into(sb) == []
    compared = "seam red: running `sh note.sh slice` on origin/spec-1 to compare"
    assert compared in r.stdout.splitlines(), r.stdout
    # the listing, the PR's run, the spec branch's run
    assert sb.seam_runs()[:3] == ["slice --list", "slice", "slice"]
    assert set(sb.seam_runs()) == {"slice --list", "slice"}


@pytest.mark.parametrize("at", [None, AT_HEAD], ids=["no-run", "worker-green"])
@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("**", "the `Slice` line names no command"),
        ("`sh note.sh a`, `sh note.sh b`", "holds several backtick spans"),
    ],
)
def test_a_slice_line_that_names_no_one_command_merges_nothing(sb, value, why, at):
    scoped(sb, value)
    sb.drain("--anchor", "1", "--once", env={"SEAM_AT": at} if at else None)
    assert merged_into(sb) == []
    assert sb.seam_runs() == []
    assert why in sb.handed_comment(2)[0]


def test_a_slice_scope_is_run_when_the_declared_ci_ran_nothing(sb, monkeypatch):
    # `command --slice` prints no command here, and an empty one would pass as green
    scoped(sb, "`echo slice ran`")
    declare(sb, "- **CI**: runs the seam on PRs into spec-<p>")
    sb.git(sb.repo, "push", "-q", "origin", "main:spec-1")
    ran = []
    monkeypatch.setattr(
        drain_seam,
        "run_on_merged",
        lambda ctx, what, cmd, *_: ran.append(
            subprocess.run(
                ["sh", "-c", cmd], cwd=ctx.root, env=sb.env, capture_output=True
            )
        ),
    )
    ctx = drain_config.Ctx(sb.repo, "o/r", "origin/spec-1", sb.tmp, 2, 1, None, spec=1)
    drain_seam.seam(ctx, "h", Path(sb.tmp, "s.log"), 1, None, "implement-2")
    assert b"slice ran" in ran[0].stdout.splitlines()


def test_a_pr_into_main_runs_the_narrowed_command_whatever_the_slice_line_says(sb):
    scoped(sb, "**")
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    ran = "narrowed --changed origin/main"
    assert sb.seam_runs() == [f"{ran} --list", ran]


def test_a_slice_in_a_repo_whose_ci_runs_the_seam_is_not_rerun(sb):
    sb.set_seam('echo full >> "$SEAM_LOG"')
    declare(sb, "- **CI**: runs the seam on PRs into spec-<p>")
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == []


def test_a_slice_merge_deploys_nothing(sb):
    sb.set_seam("true")
    declare(sb, "- **Deploy**: `echo deployed`")
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]]
    assert "deploy" not in r.stdout


def test_a_one_slice_spec_lands_on_main_with_its_closing_check_and_closes(sb):
    sb.spec_state(slices=(2,))
    r = sb.drain("--anchor", "1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert merged_into(sb) == []
    assert [m[0] for m in sb.state()["merged"]] == [[2, 1]]
    (check,) = [
        b for n, b in sb.state()["comments"] if n == "2" and "## Closing check" in b
    ]
    assert "only slice of spec #1" in check and "agent-status" not in check
    assert [i["state"] for i in sb.state()["issues"].values()] == ["closed"] * 2
    assert "ready for its finish" not in r.stdout


def test_a_one_slice_spec_worked_again_has_its_closing_check_once(sb):
    sb.spec_state(slices=(2,))
    sb.drain("--anchor", "1", env={"FAIL_TICKETS": "2"})
    st = sb.raw_state()
    st["issues"]["2"]["labels"] = ["ready-for-agent"]
    sb.save(st)
    sb.git(
        sb.repo,
        "worktree",
        "remove",
        "--force",
        str(Path(sb.repo, ".claude", "worktrees", "implement-2")),
    )
    r = sb.drain()
    assert [m[0] for m in sb.state()["merged"]] == [[2, 1]], r.stdout
    checks = [b for _, b in sb.state()["comments"] if "## Closing check" in b]
    assert len(checks) == 1


def test_a_one_slice_spec_in_a_repo_with_no_seam_goes_straight_to_chris(sb):
    Path(sb.repo, "AGENTS.md").write_text("# Repo\n")
    sb.git(sb.repo, "commit", "-qam", "no seam")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.spec_state(slices=(2,))
    sb.drain("--anchor", "1")
    comment = handed(sb, 2)
    assert "the closing check could not be written" in comment
    assert "- try 1" in comment and "- try 2" not in comment
    assert sb.dispatch_runs() == []


def test_a_one_slice_pr_that_does_not_close_its_spec_is_not_merged(sb):
    sb.spec_state(slices=(2,))
    sb.drain("--anchor", "1", env={"NO_SPEC_CLOSE": "1"})
    assert "merged" not in sb.state()
    assert "does not close spec #1" in handed(sb, 2)


def test_a_deferred_slice_holds_the_next_until_it_lands(sb):
    left = sb.tmp / "defers"
    left.write_text("x\n")
    sb.set_seam(
        f"if test -e work-2.txt && test -s {left}; then echo later; : > {left}; exit 75; fi"
    )
    sb.spec_state(extra={5: {}})
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["5"], ["3"]], r.stdout
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


def test_a_slice_whose_dispatch_could_not_read_github_does_not_loop_or_skip_ahead(sb):
    sb.spec_state()
    r = sb.drain(env={"READ_FAIL_TICKETS": "2"})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert r.returncode == 1
    assert "stopped: GitHub could not be read for any ready ticket" in r.stdout
    assert "nothing to drain" not in r.stdout


def test_a_failed_read_of_a_slice_names_the_anchor_that_was_asked_for(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"READ_FAIL_TICKETS": "2"})
    assert "stopped: --anchor #1 could not be dispatched: slice #2: " in r.stdout
    assert "passed over: #1 " not in r.stdout


def test_a_claimed_spec_branch_refusal_claims_nothing(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"BRANCH_REFUSE": "1"})
    assert r.returncode == 1
    assert "stopped: --anchor #1 could not be dispatched: implement-" in r.stdout
    assert sb.labels(1) == ["ready-for-agent", "spec"]
    assert any(
        "drain anchor withdrawn" in b for n, b in sb.state()["comments"] if n == "1"
    )
