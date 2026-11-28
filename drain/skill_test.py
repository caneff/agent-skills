"""Tests for `drain/SKILL.md`. Two things a machine reads off it: the
frontmatter that makes it user-typed only (install and skill discovery read
those keys), and the flags it names, each checked against `drain.py --help`
so a renamed flag goes red.
"""
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "SKILL.md")
DRAIN = os.path.join(HERE, "drain.py")


def skill_text():
    with open(SKILL) as handle:
        return handle.read()


@pytest.fixture
def frontmatter():
    match = re.match(r"---\n(.*?)\n---\n", skill_text(), re.S)
    assert match is not None, "SKILL.md must open with frontmatter"
    return dict(line.split(": ", 1) for line in match.group(1).splitlines())


def test_user_typed_only_and_named_drain(frontmatter):
    assert frontmatter.get("name") == "drain"
    assert frontmatter.get("disable-model-invocation") == "true"


def test_description_is_not_parked(frontmatter):
    assert not frontmatter["description"].strip('"').startswith("Parked: ")


def test_every_flag_it_names_is_one_drain_accepts():
    helped = subprocess.run([sys.executable, DRAIN, "--help"], capture_output=True, text=True)
    assert helped.returncode == 0, helped.stderr
    # the usage span and the `drain` command line; `job-run`'s own flags are not drain's
    spans = [re.search(r"`/drain [^`]*`", skill_text()), re.search(r"-- drain [^\n]*", skill_text())]
    assert None not in spans, "the usage span or the drain command line is missing"
    named = {flag for span in spans for flag in re.findall(r"--[a-z][a-z-]*", span.group(0))}
    assert named, "no flag found in the skill: the pattern matched nothing"
    for flag in named:
        assert flag in helped.stdout, f"{flag} is not a drain.py flag"


def live_layer_step():
    """The `Live layer` bullet of the report steps: from its label to the next bullet or EOF."""
    match = re.search(r"^- \*\*Live layer\*\*:.*?(?=^- \*\*|\Z)", skill_text(), re.S | re.M)
    assert match is not None, "the Live layer step is missing"
    return " ".join(match.group(0).split())


def test_live_layer_runs_itself_and_asks_only_for_the_main_monitor():
    step = live_layer_step()
    # twitch-rules-scroller's rulings (2026-11-09, 2026-11-10): a virtual-monitor run needs no go
    assert "run it yourself" in step
    assert "`--main-monitor`" in step
    assert "needs no go" in step
    # the old rule, a blanket ask before any run, is gone
    assert "run nothing yet" not in step
    assert "once per drain on Chris's go" not in step


def test_live_layer_says_what_an_exit_75_means():
    step = live_layer_step()
    assert "75" in step
    assert "not red" in step
