"""`fresh_eyes.py --walk`: what the model is told and allowed, and what a walk
refuses."""

import json
from pathlib import Path

from fresh_eyes_support import (
    ANSWER,
    assert_refused,
    usage,
)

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


def test_a_walk_runs_in_an_empty_directory_with_session_permissions(world):
    proc = walked(world)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (args,) = world.model_runs()
    assert "--sandbox" not in args and "--dangerously-skip-permissions" not in args
    assert args[args.index("--mode") + 1] == "accept-edits"
    seen = world.review()
    assert not Path(seen["cwd"]).is_relative_to(world.repo)
    assert seen["files"] == []
    perms = json.loads(args[args.index("--settings") + 1])["permissions"]
    assert perms == {"allow": ["command(*)", "read_file(*)"]}


def test_a_walk_may_read_outside_the_repo(world):
    proc = walked(world, "read-elsewhere")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.notes()) == 1


def test_a_walk_that_reads_a_secret_writes_no_note(world):
    proc = walked(world, "read-secret")
    assert_refused(proc)
    assert "a secret store" in proc.stderr
    assert world.notes() == []


def in_a_job(world):
    """Run as `job-run` runs it: the job's log directory, holding its progress file."""
    job = world.home / "job"
    job.mkdir()
    world.env["JOB_PROGRESS"] = str(job / "progress")
    return job


def test_a_walk_refused_for_its_own_transcript_keeps_its_answer_in_the_job_log(world):
    job = in_a_job(world)
    proc = walked(world, "read-own-log")
    assert_refused(proc)
    (kept,) = job.iterdir()
    assert str(kept) in proc.stderr
    first, _, rest = kept.read_text().partition("\n")
    assert first.startswith("REFUSED: ")
    assert "transcript_full.jsonl" in first and "a secret store" in first
    assert ANSWER in rest
    assert world.notes() == []


def test_a_second_refused_walk_in_a_job_leaves_the_first_answer(world):
    job = in_a_job(world)
    world.env["FAKE_ANSWER"] = "the first answer"
    walked(world, "read-own-log")
    world.env["FAKE_ANSWER"] = "the second answer"
    walked(world, "read-own-log")
    kept = "".join(p.read_text() for p in job.iterdir())
    assert "the first answer" in kept and "the second answer" in kept


def test_a_walk_refused_for_a_secret_keeps_no_answer(world):
    job = in_a_job(world)
    assert_refused(walked(world, "read-secret"))
    assert list(job.iterdir()) == []


def test_a_refused_walk_outside_a_job_says_its_answer_was_not_kept(world):
    proc = walked(world, "read-own-log")
    assert_refused(proc)
    assert "answer not kept: no job log directory" in proc.stderr


def test_a_refused_walk_still_says_why_when_its_answer_cannot_be_written(world):
    world.env["JOB_PROGRESS"] = str(world.home / "gone" / "progress")
    proc = walked(world, "read-own-log")
    assert_refused(proc)
    assert "a secret store" in proc.stderr
    assert "answer not kept: " in proc.stderr


def test_a_walk_is_not_refused_for_the_tools_it_called(world):
    proc = walked(world, "write-tool")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.notes()) == 1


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
    assert "name no secret store" in " ".join(text.split())
    assert "except" not in text  # nothing stops a read before the run
    assert SCENARIO in text
    assert "## Files sent" not in text
    assert "no tool call" not in text  # the bundle note's claim is false here
