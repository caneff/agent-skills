"""Text gaps in the implement-spec run docs (#2322, #2323): each test pins one
sentence an agent following the skill needs, read from the file that owns it.
A phrase is checked after whitespace is folded, so a reflow is not a failure.
"""

import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def text(rel):
    return re.sub(r"\s+", " ", (HERE / rel).read_text())


def section(doc, heading):
    """The text from `heading` to the next `## ` heading."""
    start = doc.index(heading)
    nxt = doc.find(" ## ", start + len(heading))
    return doc[start : nxt if nxt != -1 else len(doc)]


def test_no_memory_rules_source_left():
    for rel in ("SKILL.md", "agents.py", "box_caps.py", "references/loop.md"):
        assert "memory" + " rules" not in text(rel), rel
    assert "OPERATIONS.md" in text("box_caps.py")
    assert "OPERATIONS.md" in text("references/loop.md")


# Each rule below is tested in the reference that holds it, so the entry file has
# to keep saying to read that reference, where the step needs it.
@pytest.mark.parametrize(
    ("heading", "pointer"),
    [
        ("## The loop", "references/resume.md"),
        ("## The loop", "references/subagent-slice.md"),
        ("## The loop", "references/liveness-rules.md"),
        ("## Holds, parks and rulings", "references/rulings.md"),
        ("## Liveness", "references/liveness-rules.md"),
        ("## Finishing the run", "references/finish.md"),
    ],
)
def test_skill_keeps_the_pointer_to_each_reference(heading, pointer):
    assert pointer in section(text("SKILL.md"), heading), pointer


def test_committed_gb_is_defined():
    loop = section(text("SKILL.md"), "## The loop")
    assert "sum of the `ulimit -v` caps of the jobs now running" in loop
    assert "not `free -g`'s `used`" in loop


def test_slice_collision_merges_spec_base_not_rebase():
    tail = section(text("references/merge-tail.md"), "## First PR to land wins")
    assert "git merge --no-edit origin/spec-<p>" in tail
    assert "no rebase and no force-push" in tail
    assert "`--theirs` is `origin/spec-<p>`" in tail


def test_vanished_worker_has_a_reachable_recovery():
    parking = section(text("references/rulings.md"), "## Parking and escalation")
    assert "run-file.md` § Resume" in parking
    assert "park" not in parking.split("vanished", 1)[1].split("Everything else")[0]
    runfile = text("references/run-file.md")
    assert "`ready-for-agent`" in runfile
    assert "moves the kept branch and workspace aside" in runfile


def test_closure_reads_a_fast_forwarded_workspace():
    loop = section(text("SKILL.md"), "## The loop")
    assert "git merge --ff-only origin/spec-<n>" in loop
    assert "as `<repo-root>`" in loop


def test_stalled_pane_without_question_has_a_next_action():
    live = text("references/liveness-rules.md")
    assert "send it one `continue` message" in live
    assert "reads `stalled` again with no new commit on its branch" in live
    assert "that message parks" in live


def test_integration_steps_run_in_the_spec_worktree():
    branch = section(text("references/finish.md"), "## The integration branch")
    assert "git -C <that worktree>" in branch
    assert "never on the default branch" in branch


def test_closing_check_is_a_step_and_its_run_is_the_full_run():
    branch = section(text("references/finish.md"), "## The integration branch")
    assert "**The closing check.**" in branch
    assert "the one full run the spec owes besides the nightly backstop" in branch


def test_escaped_collision_covers_a_declared_repo():
    tail = text("references/merge-tail.md")
    assert "a file no closure named" in tail


def test_friction_log_points_at_workflow_filing_rule():
    log = section(text("SKILL.md"), "## The friction log")
    assert "WORKFLOW.md" in log
    assert "~/.claude/CLAUDE.md" not in log


def test_control_states_the_subagent_controller_rule():
    control = section(
        text("../implement/references/controller-variants.md"), "## Controller variants"
    )
    drain = control.index("**A controller named `drain` is no session**")
    rule = control[control.index("**A controller named `subagent`", drain) :]
    assert "Resolve nothing and send nothing" in rule
    assert "end your turn with the question" in rule
    assert 'final message is the "PR up" block' in rule
    assert "`--run <run-id>`" in rule


def test_a_subagent_workers_spawner_is_told_to_forward_a_stray_report_3001():
    control = section(
        text("../implement/references/controller-variants.md"), "## Controller variants"
    )
    assert "from an agent you did not start yourself" in control
    assert (
        "`SendMessage` it whole to the worker's agent id matching that ticket"
        in control
    )
    assert "python3 ~/.agents/skills/implement-spec/runfile.py resume" in control
    assert "runfile.py show <run-id>" in control
    for pointer in (
        "references/subagent-slice.md",
        "../implement/references/dispatch.md",
    ):
        assert "stray report" in text(pointer), pointer
    slice_doc = text("references/subagent-slice.md")
    assert "from a reviewer the slice started" not in slice_doc
    assert "nested subagent the slice started" in slice_doc


def test_review_step_and_reviewer_handle_nested_timeout_fallback_3001():
    skill = text("../multi-axis-code-review/SKILL.md")
    assert (
        "because a nested agent reports to the top-level session instead of its spawner"
        not in skill
    )
    assert "is waiting on its own background work" in skill
    assert "controller-variants.md" in skill
    control = section(
        text("../implement/references/controller-variants.md"), "## Controller variants"
    )
    assert "subagent-stop-hold.py" in control
    assert "Blocked:" in control
    review = text("../implement/references/review.md")
    assert "Wait for every axis" in review
    reviewer = text("../flow/claude/agents/diff-reviewer.md")
    assert "kill -TERM" in reviewer
    assert "never `kill -9`" in reviewer
    assert "confirm with `ps`" in reviewer


def test_loop_dispatches_a_slice_as_a_subagent():
    path = text("references/subagent-slice.md")
    steps = (
        "--subagent",
        'isolation: "worktree"',
        "run_in_background: true",
        "runfile.py clump <run-id>",
        "--agent <agent id>",
        "PRE_REPORT_TREE_ONLY=1 bash ~/.agents/skills/implement/pre-report-gate.sh HEAD",
        "Merge by `implement/references/merge.md`",
        "--unlock-agent <agent id>",
    )
    at = [path.index(step) for step in steps]
    assert at == sorted(at), dict(zip(steps, at, strict=True))


def test_loop_names_the_subagent_resume_path():
    loop = section(text("SKILL.md"), "## The loop")
    assert "references/subagent-slice.md" in loop
    path = text("references/subagent-slice.md")
    for step in ("claude --resume", "runfile.py resume", "`SendMessage` to each"):
        assert step in path, step


def test_the_stop_hook_names_a_file_that_holds_the_drain_rule():
    hook = text("../flow/claude/hooks/worker-stop-drain-lib.sh")
    named = re.search(r"~/\.agents/skills/(implement/\S+?\.md) and act on it", hook)
    assert "**A controller named `drain` is no session**" in text("../" + named[1])
