"""The checks a repo declares advisory (`- **Advisory checks**:` in its
`AGENTS.md` seam section at the PR's base, #2888).

Seam: `settle`, `merge` and `advisory_checks` in-process with a fake clock and
`MemoryTracker`; the command line through the fake `gh`.
"""

# ruff: noqa: F811 (a test takes the imported `cli` fixture by name)
import pr_checks
import pr_settle
import tracker_core
import tracker_memory
from pr_settle_testlib import SHA, WF_PR, Clock, cli, run_check, view  # noqa: F401

SEAM = (
    "## End-to-end seam\n\n- **Seam**: `t`\n- **Blind to**: x\n"
    "- **Advisory checks**: `fuzz`, `slow one` (read a red one)\n"
)
TEST = run_check(name="test")
HUNG = run_check("IN_PROGRESS", None, name="fuzz")
RED = run_check(conclusion="FAILURE", name="fuzz")


def settled(v, names=("fuzz",), ci=True):
    clock = Clock()
    try:
        out = pr_settle.settle(
            lambda: dict(v),
            sleep=clock.sleep,
            now=clock.now,
            poll=5,
            ci=lambda: ci,
            advisory=lambda base: set(names),
        )
    except pr_settle.SettleError as exc:
        return exc, clock
    return out, clock


def test_unstable_from_a_running_advisory_check_alone_settles_at_once():
    out, clock = settled(view("UNSTABLE", checks=[TEST, HUNG]))
    assert out["mergeStateStatus"] == "UNSTABLE" and clock.sleeps == 0
    assert out["advisoryRed"] == []


def test_a_red_advisory_check_settles_and_is_named_on_the_view():
    out, _ = settled(view("UNSTABLE", checks=[TEST, RED]))
    assert out["advisoryRed"] == ["fuzz"]


def test_an_advisory_commit_status_is_matched_by_its_context():
    status = {"__typename": "StatusContext", "context": "fuzz", "state": "FAILURE"}
    out, _ = settled(view("UNSTABLE", checks=[TEST, status]))
    assert out["advisoryRed"] == ["fuzz"]


def test_an_undeclared_running_check_is_still_waited_on():
    exc, clock = settled(view("UNSTABLE", checks=[TEST, HUNG]), names=())
    assert isinstance(exc, pr_settle.PendingError)
    assert clock.t >= pr_settle.CHECKS_SECONDS


def test_a_failed_gating_check_beside_an_advisory_one_fails_with_only_its_run():
    url = "https://github.com/o/r/actions/runs/{}/job/1"
    bad = {**run_check(conclusion="FAILURE", name="test"), "detailsUrl": url.format(1)}
    red = {**RED, "detailsUrl": url.format(2)}
    exc, _ = settled(view("UNSTABLE", checks=[bad, red]))
    assert isinstance(exc, pr_settle.FailedCheckError)
    assert "failed check: test (" in str(exc)
    assert exc.failed_runs == [1] and exc.advisory == {"fuzz"}


def test_an_advisory_check_alone_is_not_a_registered_check():
    exc, _ = settled(view("UNSTABLE", checks=[HUNG]))
    assert "no gating check registered" in str(exc)
    assert "advisory, not counted: fuzz" in str(exc)


def test_unstable_with_every_advisory_check_passed_is_still_refused():
    exc, _ = settled(view("UNSTABLE", checks=[TEST, run_check(name="fuzz")]))
    assert isinstance(exc, pr_settle.SettleError) and "is UNSTABLE" in str(exc)


def test_blocked_is_not_excused_by_an_advisory_check():
    exc, _ = settled(view("BLOCKED", checks=[TEST, HUNG]))
    assert isinstance(exc, pr_settle.SettleError) and "is BLOCKED" in str(exc)


def test_a_running_gating_check_is_waited_on_with_no_pull_request_workflow():
    slow = run_check("IN_PROGRESS", None, name="test")
    exc, _ = settled(view("UNSTABLE", checks=[slow, RED]), ci=False)
    assert isinstance(exc, pr_settle.PendingError)


def merged(v, comment):
    pr_settle.merge(
        lambda: dict(v),
        lambda head: (0, ""),
        SHA,
        ci=lambda: True,
        advisory=lambda base: {"fuzz"},
        comment=comment,
        hold=lambda: None,
        merged_prs=lambda base: [],
    )


def test_merge_comments_the_red_advisory_check():
    posted = []
    merged(view("UNSTABLE", checks=[TEST, RED]), posted.append)
    assert len(posted) == 1 and "`fuzz`" in posted[0] and "red" in posted[0]


def test_merge_posts_nothing_with_no_red_advisory_check():
    posted = []
    merged(view("UNSTABLE", checks=[TEST, HUNG]), posted.append)
    assert posted == []


def test_a_comment_that_cannot_be_posted_is_said_and_the_merge_stands(capsys):
    def comment(body):
        raise tracker_core.TrackerError("rate limited")

    merged(view("UNSTABLE", checks=[TEST, RED]), comment)
    assert "rate limited" in capsys.readouterr().err


def test_the_advisory_names_are_read_from_the_base_branch():
    t = tracker_memory.MemoryTracker(
        files={("main", "AGENTS.md"): SEAM, ("spec-1", "AGENTS.md"): "no section\n"}
    )
    assert pr_checks.advisory_checks(t, "main") == {"fuzz", "slow one"}
    assert pr_checks.advisory_checks(t, "spec-1") == set()


def test_a_repo_with_no_agents_file_declares_nothing_quietly(capsys):
    assert pr_checks.advisory_checks(tracker_memory.MemoryTracker(), "main") == set()
    assert capsys.readouterr().err == ""


def test_an_unreadable_agents_file_excuses_nothing_and_says_so(capsys):
    t = tracker_memory.MemoryTracker(broken={"file_text": "boom"})
    assert pr_checks.advisory_checks(t, "main") == set()
    assert "boom" in capsys.readouterr().err


def test_a_line_naming_no_check_excuses_nothing_and_says_so(capsys):
    text = "## End-to-end seam\n\n- **Advisory checks**: fuzz\n"
    t = tracker_memory.MemoryTracker(files={("main", "AGENTS.md"): text})
    assert pr_checks.advisory_checks(t, "main") == set()
    assert "names no check" in capsys.readouterr().err


def test_the_command_line_merges_past_a_red_advisory_check_and_comments(cli):
    r, state = cli(
        [view("UNSTABLE", checks=[TEST, RED]), {"mergeCommit": {"oid": "m"}}],
        [(0, "")],
        "--head",
        SHA,
        "--merge",
        workflows=WF_PR,
        agents={"main": SEAM},
    )
    assert r.returncode == 0, r.stderr
    assert "merged=m" in r.stdout
    assert len(state["comments"]) == 1 and "`fuzz`" in state["comments"][0][-1]


def test_the_command_line_without_merge_reads_the_declaration_too(cli):
    r, state = cli(
        [view("UNSTABLE", checks=[TEST, HUNG])], workflows=WF_PR, agents={"main": SEAM}
    )
    assert r.returncode == 0, r.stderr
    assert state.get("comments") is None
