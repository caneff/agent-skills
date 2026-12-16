"""`review_launch.py`'s command line (#2866): the gate, the ticket read, the
capture and the three briefs, ending in the three `Agent` prompts."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement"))
from one_call_testlib import sh, world  # noqa: F401

SCRIPT = Path(__file__).resolve().parent / "review_launch.py"


def usage(world, percent):
    path = world.tmp / ".cache/agent-skills/claude-usage.json"
    path.parent.mkdir(parents=True)
    now = time.time()
    window = {"used_percentage": percent, "resets_at": now + 3600}
    path.write_text(json.dumps({"fetched": now, "rate_limits": {"five_hour": window}}))


def launch(world, *extra):
    return world.run(SCRIPT, "--ticket", "7", *extra)


def captured(got):
    return Path(re.search(r"^capture   (\S+\.patch);", got.stdout, re.M)[1])


def briefs(got):
    """`{axis: brief text}` of the prompts printed."""
    out = {}
    for prompt in re.findall(r"^prompt: (.*)$", got.stdout, re.M):
        path = Path(re.search(r"Read (\S+) and carry out", prompt)[1])
        out[re.search(r"the (\w+) review", prompt)[1]] = path.read_text()
    return out


def test_it_prints_one_prompt_an_axis_over_one_capture(world):
    usage(world, 10)
    world.gh["issue"] = "## The body as filed"
    got = launch(world, "--ruling", "keep it", "--test-command", "pytest -q")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "gate      claude usage 10% ok" in got.stdout
    written = briefs(got)
    assert sorted(written) == ["correctness", "spec", "standards"]
    patch = str(captured(got))
    assert "+x = 1" in captured(got).read_text()
    spec = world.repo / ".scratch" / "spec-7.md"
    assert "## The body as filed" in spec.read_text()
    for axis, text in written.items():
        assert patch in text and "keep it" in text, axis
        assert "write shared.py" in text, axis
    assert str(spec) in written["spec"] and str(spec) not in written["standards"]
    assert "pytest -q" in written["correctness"]
    assert world.gh_calls("issue", "view")[0][2:5] == ["7", "--repo", "o/r"]


def test_the_capture_leaves_out_what_landed_on_the_default_branch_since(world):
    usage(world, 10)
    world.origin_commit("elsewhere.py", "z = 3\n")
    got = launch(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "elsewhere.py" not in captured(got).read_text()


def test_a_slice_diffs_against_its_integration_branch(world):
    usage(world, 10)
    world.push("HEAD:refs/heads/spec-1")
    world.commit("second.py", "y = 2\n")
    sh(world.repo, "git", "config", "branch.work.base", "spec-1")
    got = launch(world)
    assert got.returncode == 0, got.stdout + got.stderr
    text = captured(got).read_text()
    assert "second.py" in text and "shared.py" not in text


def test_a_capped_axis_gets_no_prompt(world):
    usage(world, 99)
    got = launch(world)
    assert got.returncode == 20, got.stdout + got.stderr
    assert "spawn     none" in got.stdout and "prompt:" not in got.stdout
    assert not world.state.exists() or world.gh_calls("issue") == []


def test_unread_usage_is_said_and_the_wave_still_spawns(world):
    got = launch(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "claude usage unknown" in got.stdout
    assert len(briefs(got)) == 3


def test_an_empty_diff_prints_no_prompt(world):
    sh(world.repo, "git", "reset", "-q", "--hard", "origin/main")
    got = launch(world)
    assert got.returncode == 1
    assert "prompt:" not in got.stdout and "is empty" in got.stderr
    assert got.stderr.startswith("review_launch: "), got.stderr


def test_a_ticket_that_renders_as_nothing_prints_no_prompt(world):
    world.gh["issue"] = ""
    got = launch(world)
    assert got.returncode == 1 and "rendered as nothing" in got.stderr, got.stderr
    assert got.stderr.startswith("review_launch: "), got.stderr
    assert "prompt:" not in got.stdout


def test_an_unresolved_test_command_is_said(world):
    got = launch(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "test      no command in the correctness brief:" in got.stdout
