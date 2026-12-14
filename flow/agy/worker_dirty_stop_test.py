"""Contract tests for the agy worker's dirty-worktree stop hook."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import fixture_identity
from hooks_testlib import isolated_env, run_hook

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"


WORKER_BRIEF = '/implement 42 --tier heavy --controller "drain"'


def _step(source: str, kind: str, content: str) -> dict:
    return {"source": source, "type": kind, "content": content}


def _write_transcript(path: Path, *steps: dict) -> None:
    path.write_text("".join(json.dumps(s) + "\n" for s in steps), encoding="utf-8")


@pytest.mark.parametrize(
    ("payload", "logged"),
    [
        ("", "empty-stdin"),
        ({"cwd": "/no/such/dir"}, "no-termination-reason"),
        (
            {
                "cwd": "/no/such/dir",
                "terminationReason": "NO_TOOL_CALL",
                "transcriptPath": "/no/such/transcript.jsonl",
            },
            "transcript-unreadable",
        ),
    ],
)
def test_worker_dirty_stop_names_what_it_could_not_read(
    tmp_path: Path, payload: dict | str, logged: str
) -> None:
    out, err = run_hook(HOOKS_DIR / "worker_dirty_stop.py", payload, home=tmp_path)
    assert out == {}
    log = (tmp_path / ".gemini" / "worker-dirty-stop.log").read_text(encoding="utf-8")
    assert logged in log
    assert err.strip()


def test_worker_dirty_stop_continues_on_dirty_worktree_and_stops_on_loop(
    tmp_path: Path,
) -> None:
    primary = tmp_path / "repo"
    wt = tmp_path / "wt"
    env = isolated_env(tmp_path)
    subprocess.run(["git", "init", "-q", str(primary)], env=env, check=True)
    fixture_identity.configure(primary, tmp_path, env=env)
    (primary / "a.txt").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(primary), "add", "a.txt"], env=env, check=True)
    subprocess.run(
        ["git", "-C", str(primary), "commit", "-q", "-m", "init"],
        env=env,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(primary), "worktree", "add", "-q", "-b", "wt", str(wt)],
        env=env,
        check=True,
    )

    hook = HOOKS_DIR / "worker_dirty_stop.py"

    # Clean worktree passes.
    clean, _ = run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": WORKER_BRIEF,
            "continuationActive": False,
        },
        home=tmp_path,
    )
    assert clean == {}

    # Dirty worktree forces continuation with the exit-1 uncommitted-work message.
    (wt / "a.txt").write_text("dirty\n", encoding="utf-8")
    dirty, _ = run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": WORKER_BRIEF,
            "continuationActive": False,
        },
        home=tmp_path,
    )
    assert dirty["decision"] == "continue"
    assert "uncommitted work" in dirty["reason"]
    assert "a.txt" in dirty["reason"]

    # Second consecutive stop passes and logs under the isolated scratch HOME.
    looped, _ = run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": WORKER_BRIEF,
            "continuationActive": True,
        },
        home=tmp_path,
    )
    assert looped == {}
    log_file = tmp_path / ".gemini" / "worker-dirty-stop.log"
    assert log_file.is_file()
    assert "passed-dirty" in log_file.read_text(encoding="utf-8")

    # A dirty linked worktree alone does not make a worker.
    bystander, _ = run_hook(
        hook,
        {"cwd": str(wt), "terminationReason": "NO_TOOL_CALL"},
        home=tmp_path,
    )
    assert bystander == {}

    # Worker prompt with missing cwd forces continuation instead of silently passing.
    missing_cwd, _ = run_hook(
        hook,
        {
            "cwd": str(tmp_path / "gone"),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": '/implement 123 --controller "drain"',
        },
        home=tmp_path,
    )
    assert missing_cwd["decision"] == "continue"

    # Dirty primary checkout with non-worker prompt passes unless transcript has /implement.
    (primary / "a.txt").write_text("primary dirty\n", encoding="utf-8")
    non_worker, _ = run_hook(
        hook,
        {
            "cwd": str(primary),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "explain this function",
        },
        home=tmp_path,
    )
    assert non_worker == {}

    transcript = tmp_path / "transcript.jsonl"
    brief = WORKER_BRIEF
    _write_transcript(
        transcript,
        _step("SYSTEM", "SYSTEM_MESSAGE", "a message"),
        _step(
            "USER_EXPLICIT",
            "USER_INPUT",
            f"<USER_REQUEST>\n{brief}\n</USER_REQUEST>",
        ),
    )
    turn2_worker, _ = run_hook(
        hook,
        {
            "cwd": str(primary),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "continue",
            "transcriptPath": str(transcript),
        },
        home=tmp_path,
    )
    assert turn2_worker["decision"] == "continue"
    assert "uncommitted work" in turn2_worker["reason"]
    assert "send a corrected one naming the new sha" in turn2_worker["reason"]

    # A mention that is not the user's brief does not make a worker (#2392).
    for mention in (
        _step("MODEL", "VIEW_FILE", f"<USER_REQUEST>\n{brief}\n</USER_REQUEST>"),
        _step("SYSTEM", "SYSTEM_MESSAGE", brief),
        # One wrong field each, so each filter has its own witness.
        _step("SYSTEM", "USER_INPUT", brief),
        _step("USER_EXPLICIT", "SYSTEM_MESSAGE", brief),
        _step("USER_EXPLICIT", "USER_INPUT", "should I run /implement 42 later?"),
        _step("USER_EXPLICIT", "USER_INPUT", "/implement 42"),
        _step("USER_EXPLICIT", "USER_INPUT", f"should I run {brief} later?"),
        _step("USER_EXPLICIT", "USER_INPUT", '/implement next --controller "x"'),
        _step(
            "USER_EXPLICIT",
            "USER_INPUT",
            '<USER_REQUEST>\n/implement 42\n</USER_REQUEST>\n--controller "x"',
        ),
    ):
        _write_transcript(transcript, mention)
        passed, _ = run_hook(
            hook,
            {
                "cwd": str(primary),
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "thanks, done",
                "transcriptPath": str(transcript),
            },
            home=tmp_path,
        )
        assert passed == {}, f"{mention} read as a worker brief"
