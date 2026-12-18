"""`review_launch.py`'s command line (#2866): the gate, the ticket read, the
capture and the three briefs, ending in the three `Agent` prompts."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement"))
import gemini_usage_fixtures
import review_launch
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


def gemini_usage(world, percent=10, token="refresh-token"):
    gemini_usage_fixtures.install_agy(world.bindir)
    if token is not None:
        gemini_usage_fixtures.write_agy_token(world.tmp, token)
    return {
        "FAKE_AGY": json.dumps(
            gemini_usage_fixtures.reply(gemini_usage_fixtures.buckets(weekly=percent))
        )
    }


def test_agy_backend_runs_gemini_gate_ignores_claude_cap_and_prints_invoke_subagent(
    world,
):
    usage(world, 99)
    env = gemini_usage(world, percent=15)
    got = world.run(
        SCRIPT, "--ticket", "7", "--backend", "agy", "--review-model", "pro", **env
    )
    assert got.returncode == 0, got.stdout + got.stderr
    assert "gemini usage 15% ok" in got.stdout
    assert "claude usage" not in got.stdout
    assert "invoke_subagent" in got.stdout
    assert "diff-reviewer" in got.stdout
    assert "Model: pro" in got.stdout
    assert len(briefs(got)) == 3

    got_env = world.run(
        SCRIPT,
        "--ticket",
        "7",
        "--review-model",
        "inherit",
        ANTIGRAVITY_AGENT="1",
        **env,
    )
    assert got_env.returncode == 0, got_env.stdout + got_env.stderr
    assert "Model: inherit" in got_env.stdout
    assert len(briefs(got_env)) == 3


def test_agy_backend_refuses_without_review_model(world):
    env = gemini_usage(world, percent=10)
    for flags, extra_env in (
        (["--backend", "agy"], env),
        ([], env | {"ANTIGRAVITY_AGENT": "1"}),
    ):
        got = world.run(SCRIPT, "--ticket", "7", *flags, **extra_env)
        assert got.returncode == 2, got.stdout + got.stderr
        assert "--review-model" in got.stderr
        assert "prompt:" not in got.stdout


def test_agy_capped_usage_refuses_unless_unexpired_lift_is_present(world):
    env = gemini_usage(world, percent=95)
    got = world.run(
        SCRIPT, "--ticket", "7", "--backend", "agy", "--review-model", "pro", **env
    )
    assert got.returncode == 20, got.stdout + got.stderr
    assert "spawn     none" in got.stdout and "prompt:" not in got.stdout
    assert not world.state.exists() or world.gh_calls("issue") == []

    lift = world.tmp / ".cache/agent-skills/claude-usage-gate-lift"
    lift.parent.mkdir(parents=True, exist_ok=True)
    lift.write_text(f"{time.time() - 60}\n")
    expired = world.run(
        SCRIPT, "--ticket", "7", "--backend", "agy", "--review-model", "pro", **env
    )
    assert expired.returncode == 20, expired.stdout + expired.stderr
    assert "prompt:" not in expired.stdout

    lift.write_text(f"{time.time() + 3600}\n")
    lifted = world.run(
        SCRIPT, "--ticket", "7", "--backend", "agy", "--review-model", "pro", **env
    )
    assert lifted.returncode == 0, lifted.stdout + lifted.stderr
    assert "gate lifted until" in lifted.stdout
    assert len(briefs(lifted)) == 3


def test_agy_unknown_usage_refuses_even_under_unexpired_lift(world):
    lift = world.tmp / ".cache/agent-skills/claude-usage-gate-lift"
    lift.parent.mkdir(parents=True, exist_ok=True)
    lift.write_text(f"{time.time() + 3600}\n")
    env = gemini_usage(world, token=None)
    got = world.run(
        SCRIPT, "--ticket", "7", "--backend", "agy", "--review-model", "pro", **env
    )
    assert got.returncode == 1, got.stdout + got.stderr
    assert got.stderr.startswith("review_launch: "), got.stderr
    assert "unknown" in got.stderr.lower()
    assert "prompt:" not in got.stdout
    assert not world.state.exists() or world.gh_calls("issue") == []


def test_explicit_backend_claude_overrides_antigravity_agent(world):
    usage(world, 10)
    got = world.run(
        SCRIPT,
        "--ticket",
        "7",
        "--backend",
        "claude",
        ANTIGRAVITY_AGENT="1",
    )
    assert got.returncode == 0, got.stdout + got.stderr
    assert "claude usage 10% ok" in got.stdout
    assert "Agent" in got.stdout and "invoke_subagent" not in got.stdout


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr"),
    [
        (30, "10 1790000000\n", "failed\n"),
        (0, "nan 1790000000\n", ""),
        (0, "inf 1790000000\n", ""),
        (0, "-1 1790000000\n", ""),
        (0, "10 -1\n", ""),
        (0, "10\n", ""),
    ],
)
def test_agy_usage_gate_refuses_nonzero_exit_and_malformed_exit_zero_readings(
    monkeypatch, returncode, stdout, stderr
):
    def fake_run(argv, **kw):
        return subprocess.CompletedProcess(
            argv, returncode, stdout=stdout, stderr=stderr
        )

    monkeypatch.setattr(review_launch.shellcmd, "run", fake_run)
    with pytest.raises(review_launch.LaunchError):
        review_launch.usage_gate("agy")
