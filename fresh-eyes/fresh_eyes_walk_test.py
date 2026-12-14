"""`fresh_eyes.py --walk`: what the model is told and allowed, and what a walk
refuses."""

import json
from pathlib import Path

from fresh_eyes_support import (
    assert_refused,
    usage,
)

# --- --walk: Gemini reads with tools, walking a scenario (#2304) ---------------------------------

SCENARIO = (
    "You are a slice worker on spec-9: walk implement/SKILL.md and say where you stop."
)


def walked(world, mode="ok", *args):
    """`--walk` over `SCENARIO`, a `.env` in the repo."""
    (world.repo / ".env").write_text("KEY=value\n")
    world.env["FAKE_MODE"] = mode
    return world.run("--walk", *args, question=SCENARIO)


def test_a_walk_sends_the_scenario_and_the_repo_root_and_no_files(world):
    proc = walked(world)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (sent,) = world.sent()
    assert SCENARIO in sent
    assert str(world.repo.resolve()) in sent
    assert "===== FILE:" not in sent


def test_a_walk_tells_the_model_to_read_with_its_tools_and_not_to_write(world):
    walked(world)
    (sent,) = world.sent()
    assert "read" in sent.lower() and "tools" in sent.lower()
    assert "Do not use tools" not in sent
    said = " ".join(sent.split())
    assert "audit and advisory role" in said
    assert "do not write, edit or create code or files" in said
    assert "may run read-only commands" in said


def test_a_bundle_tells_the_model_its_role_is_audit_only(world):
    world.run()
    said = " ".join(world.sent()[0].split())
    assert "audit and advisory role" in said
    assert "do not write, edit or create code or files" in said
    assert "Do not use tools" in said  # `verify` refuses a bundle run that calls one


def test_a_walk_runs_in_an_empty_directory_with_session_permissions(world):
    proc = walked(world)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (args,) = world.model_runs()
    assert "--sandbox" in args and "--dangerously-skip-permissions" not in args
    seen = world.review()
    assert not Path(seen["cwd"]).is_relative_to(world.repo)
    assert seen["files"] == []
    perms = json.loads(args[args.index("--settings") + 1])["permissions"]
    assert perms["allow"] == ["read_file(*)"]
    deny = perms["deny"]
    assert all(r.startswith("read_file(") for r in deny)
    assert f"read_file({world.home}/.ssh)" in deny
    assert f"read_file({world.repo.resolve()}/.env)" in deny


def test_a_walk_may_read_outside_the_repo(world):
    proc = walked(world, "read-elsewhere")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.notes()) == 1


def test_a_walk_that_reads_a_secret_writes_no_note(world):
    proc = walked(world, "read-secret")
    assert_refused(proc)
    assert "a secret store" in proc.stderr
    assert world.notes() == []


def test_a_walk_is_not_refused_for_the_tools_it_called(world):
    proc = walked(world, "write-tool")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.notes()) == 1


def test_a_bundle_run_still_refuses_any_tool_call(world):
    world.env["FAKE_MODE"] = "read-elsewhere"
    proc = world.run()
    assert proc.returncode == 1 and "used a tool" in proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
    assert world.notes() == []


def test_a_walk_below_the_floor_is_refused_like_a_bundle(world):
    world.env["FAKE_AGY"] = usage(80)
    proc = walked(world)
    assert proc.returncode == 20 and world.model_runs() == []


def test_a_walk_takes_no_files(world):
    proc = walked(world, "ok", "a.md")
    assert proc.returncode == 2 and "--walk" in proc.stderr
    assert world.model_runs() == []


def test_the_walk_note_says_what_the_model_was_given_and_what_it_was_denied(world):
    walked(world)
    (path,) = world.notes()
    text = path.read_text()
    assert "Mode: walk" in text
    assert "secret stores" in text
    assert SCENARIO in text
    assert "## Files sent" not in text
    assert "no tool call" not in text  # the bundle note's claim is false here
