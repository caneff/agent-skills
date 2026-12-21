"""Text gaps in the run docs (#2322, #2323): each test pins one sentence an
agent needs, read from the file that owns it.
A phrase is checked after whitespace is folded, so a reflow is not a failure.
"""

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def text(rel):
    return re.sub(r"\s+", " ", (HERE / rel).read_text())


def section(doc, heading):
    """The text from `heading` to the next `## ` heading."""
    start = doc.index(heading)
    nxt = doc.find(" ## ", start + len(heading))
    return doc[start : nxt if nxt != -1 else len(doc)]


def test_vanished_worker_has_a_reachable_recovery():
    resume = section(text("references/run-file.md"), "## Resume")
    assert "**A vanished worker**" in resume
    assert "`ready-for-agent`" in resume
    assert "Move the kept branch and workspace aside" in resume


def test_the_finish_brief_addresses_its_worker_and_no_controller_skill():
    brief = text("references/finish.md")
    assert "You are the finish worker of spec" in brief
    assert "implement-spec/SKILL.md" not in brief


def test_closing_check_is_a_step_and_its_run_is_the_full_run():
    branch = section(text("references/finish.md"), "## The integration branch")
    assert "**The closing check.**" in branch
    assert "the one full run the spec owes besides the nightly backstop" in branch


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
    assert "stray report" in text("../implement/references/dispatch.md")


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
