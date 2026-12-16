"""`restart_reprompt.py` run as Claude Code runs it: hook JSON on stdin, a
herdr log beside `HERDR_SOCKET_PATH`, a fake `herdr` on PATH that records
every prompt."""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("restart_reprompt.py")
SID = "sid-1"


def ago(**kw):
    return (datetime.now(UTC) - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def assistant(content, when, model="claude-x"):
    return {
        "type": "assistant",
        "timestamp": when,
        "message": {"role": "assistant", "model": model, "content": content},
    }


def user(content, when, **extra):
    return {
        "type": "user",
        "timestamp": when,
        "message": {"role": "user", "content": content},
        **extra,
    }


def tool_use(when, command="gh pr merge 1726", call="t1"):
    return assistant(
        [
            {
                "type": "tool_use",
                "id": call,
                "name": "Bash",
                "input": {"command": command},
            }
        ],
        when,
    )


def tool_result(when, call="t1"):
    return user([{"type": "tool_result", "tool_use_id": call, "content": "ok"}], when)


def thinking(when):
    return assistant([{"type": "thinking", "thinking": "hm"}], when)


def text(when, model="claude-x"):
    return assistant([{"type": "text", "text": "done"}], when, model)


class FakeHerdr:
    """A herdr install whose server died 3 minutes ago and restarted 2 minutes ago."""

    def __init__(self, root):
        self.root = root
        self.calls = root / "calls"
        self.transcript = root / "t.jsonl"
        (root / "herdr").mkdir()
        self.restarted(minutes_ago=2)
        (root / "bin").mkdir()
        fake = root / "bin/herdr"
        fake.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "if sys.argv[1:3] == ['agent', 'list']:\n"
            f"    if os.environ.get('FAKE_TYPES'): open({str(self.transcript)!r}, 'a').write(os.environ['FAKE_TYPES'])\n"
            f"    held = os.path.exists({str(root / 'held')!r})\n"
            "    agent = {'pane_id': 'w1:p1', 'agent_status': 'working' if held else os.environ.get('FAKE_STATUS', 'idle'),\n"
            f"             'agent_session': {{'value': {SID!r}}}}}\n"
            "    print(json.dumps({'result': {'agents': [agent]}}))\n"
            "else:\n"
            f"    open({str(self.calls)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        )
        fake.chmod(0o755)

    def restarted(self, minutes_ago):
        (self.root / "herdr/herdr-server.log").write_text(
            f"{ago(hours=9)}  INFO herdr::api::server: api server listening path=x\n"
            f"{ago(minutes=minutes_ago + 1)}  INFO herdr::pane: pane session terminated pane=1\n"
            f"{ago(minutes=minutes_ago)}  INFO herdr::api::server: api server listening path=x\n"
            f"{ago(seconds=30)}  INFO herdr::logging: herdr starting\n"
        )

    def run(self, entries, source="resume", extra=None, **env):
        self.transcript.write_text("".join(json.dumps(e) + "\n" for e in entries))
        payload = {
            "hook_event_name": "SessionStart",
            "source": source,
            "session_id": SID,
            "transcript_path": str(self.transcript),
            **(extra or {}),
        }
        full = {
            "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
            "HOME": str(self.root),
            "HERDR_ENV": "1",
            "HERDR_SOCKET_PATH": str(self.root / "herdr/herdr.sock"),
            "RESTART_REPROMPT_FOREGROUND": "1",
            "RESTART_REPROMPT_WAIT_S": "1",
            **env,
        }
        out = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input=json.dumps(payload),
            env=full,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert out.returncode == 0, out.stderr
        assert out.stdout == "", (
            "SessionStart stdout would land in the session's context"
        )

    def prompts(self):
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def log(self):
        path = self.root / ".local/state/restart-reprompt/log"
        return path.read_text() if path.exists() else ""


@pytest.fixture
def box(tmp_path):
    return FakeHerdr(tmp_path)


def test_a_dangling_tool_call_is_prompted_once_and_logged(box):
    box.run([user("go", ago(minutes=4)), tool_use(ago(minutes=3))])
    [call] = box.prompts()
    assert call[:3] == ["agent", "prompt", "w1:p1"]
    assert "gh pr merge 1726" in call[3]
    assert "Bash" in call[3]
    assert "Re-check" in call[3]
    assert "restarted at 20" in call[3]
    assert SID in box.log()


def test_a_tool_result_with_no_reply_is_prompted(box):
    # The 2026-12-15 shape: resume itself appends a synthetic reply.
    box.run(
        [
            tool_use(ago(minutes=4)),
            tool_result(ago(minutes=3, seconds=30)),
            {"type": "attachment", "timestamp": ago(minutes=3)},
            text(ago(seconds=50), model="<synthetic>"),
        ]
    )
    [call] = box.prompts()
    assert "gh pr merge 1726" in call[3]


def test_a_finished_turn_is_not_prompted(box):
    box.run(
        [tool_use(ago(minutes=4)), tool_result(ago(minutes=4)), text(ago(minutes=3))]
    )
    assert box.prompts() == []


def test_a_session_from_before_the_window_is_not_prompted(box):
    box.run([tool_use(ago(minutes=60))])
    assert box.prompts() == []


def test_a_second_run_prompts_nothing(box):
    entries = [tool_use(ago(minutes=3))]
    box.run(entries)
    box.run(entries)
    assert len(box.prompts()) == 1


@pytest.mark.parametrize(
    "moving", [user("carry on", ago(seconds=30)), tool_use(ago(seconds=30), "ls", "t2")]
)
def test_a_session_already_continued_after_the_restart_is_not_prompted(box, moving):
    box.run([tool_use(ago(minutes=3)), moving])
    assert box.prompts() == []


def test_a_session_that_moves_while_the_hook_waits_is_not_prompted(box):
    typed = json.dumps(tool_use(ago(seconds=-5), "ls", "t2")) + "\n"
    box.run([tool_use(ago(minutes=3))], FAKE_TYPES=typed)
    assert box.prompts() == []


def test_a_restart_long_past_is_not_acted_on(box):
    box.restarted(minutes_ago=45)
    box.run([tool_use(ago(minutes=46))])
    assert box.prompts() == []


def test_a_subagents_own_session_start_is_ignored(box):
    box.run([tool_use(ago(minutes=3))], extra={"agent_id": "sub-1"})
    assert box.prompts() == []


@pytest.mark.parametrize(
    "cut",
    [
        thinking(ago(minutes=3)),
        {
            **text(ago(minutes=3)),
            "message": {**text("x")["message"], "stop_reason": "tool_use"},
        },
    ],
)
def test_a_turn_cut_off_between_blocks_is_prompted(box, cut):
    box.run([tool_use(ago(minutes=4)), tool_result(ago(minutes=3, seconds=30)), cut])
    assert len(box.prompts()) == 1


def test_a_new_turn_does_not_inherit_the_last_turns_tool_call(box):
    box.run(
        [
            tool_use(ago(minutes=5)),
            tool_result(ago(minutes=5)),
            text(ago(minutes=5)),
            user("and now?", ago(minutes=4)),
            thinking(ago(minutes=3)),
        ]
    )
    assert box.prompts() == []


def test_the_unanswered_one_of_two_calls_is_the_one_named(box):
    box.run(
        [
            tool_use(ago(minutes=4), "gh pr view", "a"),
            tool_use(ago(minutes=4), "gh pr merge 1726", "b"),
            tool_use(ago(minutes=4), "git log", "c"),
            tool_result(ago(minutes=3), "a"),
            tool_result(ago(minutes=3), "c"),
        ]
    )
    [call] = box.prompts()
    assert "gh pr merge 1726" in call[3]
    assert "no result was recorded" in call[3]


def test_an_unanswered_call_older_than_the_window_is_logged(box):
    box.run([tool_use(ago(minutes=60))])
    assert box.prompts() == []
    assert "not prompted" in box.log() and "older than" in box.log()


def test_a_subagents_entries_do_not_count(box):
    box.run([tool_use(ago(minutes=4)), {**text(ago(minutes=3)), "isSidechain": True}])
    assert len(box.prompts()) == 1


@pytest.mark.parametrize("source", ["startup", "clear", "compact"])
def test_only_a_resume_is_prompted(box, source):
    box.run([tool_use(ago(minutes=3))], source=source)
    assert box.prompts() == []


def test_outside_herdr_nothing_happens(box):
    box.run([tool_use(ago(minutes=3))], HERDR_ENV="")
    assert box.prompts() == []


def test_a_pane_that_never_goes_idle_is_logged_and_left_unclaimed(box):
    entries = [tool_use(ago(minutes=3))]
    box.run(entries, FAKE_STATUS="blocked")
    assert box.prompts() == []
    assert "not prompted" in box.log() and "blocked" in box.log()
    box.run(entries)
    assert len(box.prompts()) == 1


def test_an_unreadable_herdr_log_is_logged_not_silent(box):
    (box.root / "herdr/herdr-server.log").unlink()
    box.run([tool_use(ago(minutes=3))])
    assert box.prompts() == []
    assert "herdr-server.log" in box.log()


def test_the_hook_returns_before_the_prompt_is_sent(box):
    (box.root / "held").touch()  # the pane is busy for as long as the hook runs
    box.run(
        [tool_use(ago(minutes=3))],
        RESTART_REPROMPT_FOREGROUND="",
        RESTART_REPROMPT_WAIT_S="20",
    )
    assert box.prompts() == []
    (box.root / "held").unlink()
    deadline = time.monotonic() + 15
    while not box.prompts() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(box.prompts()) == 1


def test_a_session_with_no_herdr_agent_says_so(box):
    fake = box.root / "bin/herdr"
    fake.write_text(fake.read_text().replace(repr(SID), repr("someone-else")))
    box.run([tool_use(ago(minutes=3))])
    assert "no herdr agent runs this session" in box.log()
    assert "never went idle" not in box.log()
