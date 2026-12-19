"""Tests for `drain`: the visual check. The seam and the sandbox: `drain/drain_sandbox.py`."""

import json
import os
import re
import shlex
from pathlib import Path

import pytest
from drain_sandbox import read, write

# --- the visual check before a merge (#2087) ---
VISUAL_CMD = (
    "mkdir -p {out}; if [ -e work-1.txt ]; then echo head; else echo base; fi > {out}/board-light.png; "
    'echo shot >> "$VISUAL_LOG"; cp {out}/board-light.png {out}/board-dark.png'
)


def set_visual(sb, command=VISUAL_CMD, paths="`work-*.txt`"):
    """Commit to main an `AGENTS.md` whose seam section declares a `Visual` command and its paths."""
    sb.set_seam("true")
    text = read(Path(sb.repo, "AGENTS.md"))
    if command:
        text += f"- **Visual**: `{command}`\n"
    if paths:
        text += f"- **Visual paths**: {paths} (a user sees these)\n"
    write(Path(sb.repo, "AGENTS.md"), text)
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "visual")
    sb.git(sb.repo, "push", "-q", "origin", "main")


def judge_runs(sb):
    path = str(Path(sb.tmp, "judge.log"))
    return (
        [json.loads(x) for x in read(path).splitlines()] if Path(path).exists() else []
    )


def visual_env(sb, **extra):
    return {
        "VISUAL_LOG": str(Path(sb.tmp, "visual.log")),
        "SEAM_AT": "## What changed\nMoves the board card",
        **extra,
    }


def test_a_visual_pr_whose_every_pair_passes_is_judged_with_both_sides_and_merged(sb):
    sb.write_state(
        {1: {"body": "Make the board card readable.\n## Blocked by\n\n- None\n"}}
    )
    set_visual(sb)
    r = sb.drain("--once", env=visual_env(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert read(Path(sb.tmp, "visual.log")).split() == ["shot"] * 2  # base, then head
    (run,) = judge_runs(sb)
    assert run["argv"][2:] == ["--permission-mode", "auto"]
    prompt = run["prompt"]
    assert (
        "Make the board card readable." in prompt and "Moves the board card" in prompt
    )
    pairs = re.findall(r"^- (\S+): base (\S+) head (\S+)$", prompt, re.M)
    assert [p[0] for p in pairs] == ["board-dark.png", "board-light.png"]
    for (
        _,
        base,
        head,
    ) in pairs:  # the two sides really differ, and the head is the PR merged into main
        assert (read(base).strip(), read(head).strip()) == ("base", "head")
    comment = [b for _, b in sb.state()["pr_comments"] if b.startswith("visual check:")]
    assert len(comment) == 1 and "board-light.png: pass" in comment[0]
    assert "visual #1: board-dark.png: pass; board-light.png: pass" in r.stdout


@pytest.mark.parametrize(
    "verdict", ["regression: the labels vanish in dark", "unsure: the shot is blank"]
)
def test_a_single_regression_or_unsure_pair_hands_the_pr_to_chris_with_the_images_and_no_merge(
    sb, verdict
):
    sb.write_state({1: {}})
    set_visual(sb)
    say = f"verdict board-light.png: pass\nverdict board-dark.png: {verdict}"
    sb.drain("--once", env=visual_env(sb, JUDGE_SAY=say))
    assert "merged" not in sb.state()
    reason = sb.handed_comment(1)[0]
    assert (
        f"board-dark.png: {verdict}" in reason and "board-light.png: pass" not in reason
    )
    (pair,) = re.findall(
        r"^- board-dark.png: base (\S+) head (\S+)$", judge_runs(sb)[0]["prompt"], re.M
    )
    assert str(Path(pair[0]).parent) in reason and str(Path(pair[1]).parent) in reason
    assert (
        Path(pair[0]).exists() and Path(pair[1]).exists()
    )  # the images outlive the run
    # nothing goes back to the worker: no nudge, one dispatch, and the PR is still open
    assert not sb.prompts()
    assert len(sb.dispatch_runs()) == 1
    assert "ready-for-human" in sb.labels(1)


def test_a_pr_touching_no_visual_path_merges_without_a_shot_or_a_judge_and_says_so(sb):
    sb.write_state({1: {}})
    set_visual(sb, paths="`images/*.css`")
    r = sb.drain("--once", env=visual_env(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert not judge_runs(sb) and not Path(sb.tmp, "visual.log").exists()
    assert "visual #1: no visual path touched" in r.stdout


def test_a_repo_with_no_visual_line_merges_as_before_and_says_so(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=visual_env(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert not judge_runs(sb)
    assert "visual #1: no visual check declared" in r.stdout


@pytest.mark.parametrize(
    "env, why",
    [
        ({"JUDGE_FAIL": "1"}, "the judge exited 1"),
        (
            {"JUDGE_SAY": "they look fine to me"},
            "board-dark.png: unsure: the judge gave no verdict",
        ),
        (
            {"JUDGE_SAY": "verdict board-light.png: pass"},
            "board-dark.png: unsure: the judge gave no verdict",
        ),
        (
            {
                "JUDGE_SAY": "verdict board-light.png: pass\nverdict board-dark.png: PASS maybe"
            },
            "board-dark.png: unsure",
        ),
    ],
)
def test_a_judge_that_fails_or_leaves_a_pair_unanswered_is_a_hand_off_never_a_merge(
    sb, env, why
):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, **env))
    assert "merged" not in sb.state()
    assert why in sb.handed_comment(1)[0]


def test_a_screenshot_command_that_fails_is_a_hand_off_with_no_judge_call(sb):
    sb.write_state({1: {}})
    set_visual(sb, command="mkdir -p {out}; echo boom; exit 3")
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state() and not judge_runs(sb)
    assert "the screenshot command failed" in sb.handed_comment(1)[0]


def test_a_screenshot_command_that_writes_no_image_is_a_hand_off_not_an_empty_pass(sb):
    sb.write_state({1: {}})
    set_visual(sb, command="mkdir -p {out}")
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state() and not judge_runs(sb)
    assert "wrote no image" in sb.handed_comment(1)[0]


def test_a_surface_only_one_side_rendered_is_a_hand_off(sb):
    sb.write_state({1: {}})
    set_visual(
        sb,
        command="mkdir -p {out}; echo x > {out}/a.png; test -e work-1.txt && echo x > {out}/b.png; true",
    )
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state()
    assert "b.png: unsure: rendered only on the head" in sb.handed_comment(1)[0]
    (run,) = judge_runs(
        sb
    )  # the judge is asked about the pair both sides rendered, and only that
    assert re.findall(r"^- (\S+): base ", run["prompt"], re.M) == ["a.png"]


def test_a_visual_declaration_that_cannot_be_read_is_a_hand_off_never_no_check(sb):
    sb.write_state({1: {}})
    set_visual(sb, paths="")
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state()
    assert "no `Visual paths` line" in sb.handed_comment(1)[0]


def test_verdicts_that_cannot_be_recorded_on_the_pr_are_a_hand_off_never_an_unrecorded_merge(
    sb,
):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, PR_COMMENT_FAIL="1"))
    assert "merged" not in sb.state()
    assert "the verdicts could not be recorded on the PR" in sb.handed_comment(1)[0]


def test_a_judge_past_its_wall_clock_is_a_hand_off(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, JUDGE_SLEEP="1", DRAIN_CHOOSER_SECONDS="0.5"))
    assert "merged" not in sb.state()
    assert "the judge did not answer" in sb.handed_comment(1)[0]


def test_a_judge_that_answers_a_pair_twice_is_held_on_the_worse_answer(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    say = (
        "verdict board-light.png: pass\nverdict board-dark.png: pass\n"
        "verdict board-dark.png: regression: gone in dark"
    )
    sb.drain("--once", env=visual_env(sb, JUDGE_SAY=say))
    assert "merged" not in sb.state()
    assert "board-dark.png: regression: gone in dark" in sb.handed_comment(1)[0]


def test_a_hold_reason_keeps_the_image_directories_however_long_the_judges_lines_are(
    sb,
):
    sb.write_state({1: {}})
    set_visual(sb)
    say = "\n".join(
        f"verdict {n}: regression: {'x' * 900}"
        for n in ("board-light.png", "board-dark.png")
    )
    sb.drain("--once", env=visual_env(sb, JUDGE_SAY=say))
    reason = sb.handed_comment(1)[0]
    base = str(Path(sb.tmp, "logs", "visual", "implement-1", "base"))
    assert base in reason and "(the PR)" in reason


def test_a_visual_hold_is_not_called_two_attempts(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain(
        "--once", env=visual_env(sb, JUDGE_SAY="verdict board-light.png: unsure: x")
    )
    assert "after two attempts" not in sb.handed_comment(1)[0]


def test_a_judge_that_cannot_start_is_a_hand_off_never_a_nudge_or_a_crash(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    Path(sb.bin, "claude").unlink()  # one ticket: the chooser is never asked
    # a PATH of the stubs and the system's own, so no real `claude` answers in its place
    path = os.pathsep.join([sb.bin, "/usr/bin", "/bin"])
    r = sb.drain("--once", env=visual_env(sb, PATH=path))
    assert "merged" not in sb.state() and "unexpected" not in r.stderr
    assert "ready-for-human" in sb.labels(1)
    assert "claude" in sb.handed_comment(1)[0], r.stdout + r.stderr
    assert r.returncode == 0, r.stderr
    assert not sb.prompts()


def test_a_closed_ticket_that_cannot_be_read_is_a_hand_off_not_a_judge_without_it(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, FAIL_VIEW="1"))
    assert "merged" not in sb.state() and not judge_runs(sb)


def test_a_relative_log_dir_still_keeps_the_images_the_scratch_tree_wrote(
    sb, monkeypatch
):
    monkeypatch.chdir(sb.tmp)  # drain's cwd, where a relative log dir lands
    sb.write_state({1: {}})
    set_visual(sb)
    r = sb.drain("--once", env=visual_env(sb, DRAIN_LOG_DIR="rel-logs"))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout


def test_visual_judge_prompt_names_read_file_and_runs_via_agy_with_zero_claude(sb):
    sb.write_state(
        {1: {"body": "Make the board card readable.\n## Blocked by\n\n- None\n"}}
    )
    set_visual(sb)
    r = sb.drain("--backend", "agy", "--once", env=visual_env(sb))
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert not sb.claude_calls()
    (call,) = sb.agy_calls()
    assert call[call.index("--model") + 1] == "gemini-4-hydrogen-high"
    assert call[call.index("--mode") + 1] == "accept-edits"
    assert call[call.index("--output-format") + 1] == "json"
    (run,) = judge_runs(sb)
    assert "Read" in run["prompt"] and "read_file" in run["prompt"]


def test_visual_judge_on_agy_quota_stops_drain_without_handing_to_chris(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    r = sb.drain("--backend", "agy", "--once", env=visual_env(sb, FAKE_MODE="quota"))
    assert r.returncode == 1
    assert "stopped: agy quota reached" in r.stdout
    assert "merged" not in sb.state()
    assert sb.handed_comment(1) == []
    assert sb.labels(1) == ["in-progress"]
    assert len(sb.agy_calls()) == 1
    assert not sb.claude_calls()


def test_visual_judge_on_agy_missing_login_stops_drain_without_handing_to_chris(sb):
    from gemini_usage_fixtures import token_path

    sb.write_state({1: {}})
    # Remove the token once screenshots run (after claim/build) so agy_preconditions passes first.
    set_visual(
        sb, command=f"rm -f {shlex.quote(str(token_path(sb.home)))}; " + VISUAL_CMD
    )
    r = sb.drain("--backend", "agy", "--once", env=visual_env(sb))
    assert r.returncode == 1
    assert "stopped: agy not logged in" in r.stdout
    assert "merged" not in sb.state()
    assert sb.handed_comment(1) == []
    assert sb.labels(1) == ["in-progress"]
    assert not sb.agy_calls()
    assert not sb.claude_calls()


def test_extra_runs_judge_on_agy_runs_via_agy_with_zero_claude(sb):
    sb.write_state({1: {}})
    extra_cmd = 'echo extra >> "$SEAM_LOG"'
    sb.set_seam('echo run >> "$SEAM_LOG"')
    text = read(Path(sb.repo, "AGENTS.md"))
    write(
        Path(sb.repo, "AGENTS.md"),
        text + f"- Extra run: every change also runs `{extra_cmd}`, the live files.\n",
    )
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "extra")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    r = sb.drain(
        "--backend",
        "agy",
        "--once",
        env={"EXTRA_SAY": f"extra run: `{extra_cmd}`\nextra runs: 1"},
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert sb.seam_runs() == ["run", "extra"]
    assert not sb.claude_calls()
    (call,) = sb.agy_calls()
    assert call[call.index("--model") + 1] == "gemini-4-hydrogen-high"
    assert call[call.index("--mode") + 1] == "accept-edits"
    assert Path(sb.tmp, "extra-judge.log").exists()
