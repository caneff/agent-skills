#!/usr/bin/env python3
"""Re-prompt a herdr-restored session that a restart cut off mid-turn (#2901).

A `SessionStart` hook. herdr restores a pane with `claude --resume`, so the
hook fires once in each restored session, after a WSL boot and after a herdr
restart alike. It detaches, waits for the pane to be idle, and sends one
`herdr agent prompt` when the transcript's last entry from before the restart
is a tool call, or a tool result nothing replied to, written no more than
WINDOW before the old herdr server's last log line.

The loop questions (`flow/claude/OPERATIONS.md` § Adding a loop):
1. Trigger: `SessionStart` with source `resume`, in a herdr pane, within
   FRESH of the server's start.
2. Reads the session's transcript, `herdr-server.log` beside
   `HERDR_SOCKET_PATH` and `herdr agent list`. Writes a claim file and a log
   line under `~/.local/state/restart-reprompt/`.
3. Triggers one turn in the same session.
4. A human re-enters at that pane; the log lists every session prompted, and
   every one found cut off and not prompted.
5. Two runs prompt once: the claim file is created with O_EXCL, one per
   session per server start, and a transcript that already has a real entry
   after the start is left alone.
"""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

WINDOW = timedelta(minutes=10)
FRESH = timedelta(minutes=30)
WAIT_S = 300
STATE = Path.home() / ".local/state/restart-reprompt"


def log(message):
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "log").open("a") as out:
        out.write(f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ} {message}\n")


def parse_time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def restart_times(server_log):
    """(last sign of life of the old server, start of the running one)."""
    previous = found = None
    with Path(server_log).open(errors="replace") as lines:
        for line in lines:
            try:
                when = parse_time(line.split(maxsplit=1)[0])
            except (ValueError, IndexError):
                continue
            if "api server listening" in line:
                found = (previous or when, when)
            previous = when
    if found is None:
        raise ValueError(f"no server start in {server_log}")
    return found


def blocks(entry, kind):
    content = entry["message"].get("content")
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == kind]


def conversation(transcript):
    """The session's own user and assistant entries, without the ones Claude
    Code writes itself (a resume appends a `<synthetic>` assistant reply)."""
    with Path(transcript).open(errors="replace") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # the line the restart cut in half
            if (
                entry.get("type") not in ("user", "assistant")
                or entry.get("isSidechain")
                or entry.get("isMeta")
            ):
                continue
            message = entry.get("message")
            if (
                not isinstance(message, dict)
                or message.get("model") == "<synthetic>"
                or not entry.get("timestamp")
            ):
                continue
            yield entry


def mid_turn(entry):
    """Whether this last entry leaves the turn unfinished. Claude Code writes
    each block as its own entry, so a kill can land after a thinking block, or
    after the text that introduces a tool call."""
    if entry["type"] == "user":
        return bool(blocks(entry, "tool_result"))
    return (
        not blocks(entry, "text") or entry["message"].get("stop_reason") == "tool_use"
    )


def interruption_prompt(session, transcript, died, started):
    """What to send about the interrupted step, or None when there is none."""
    last, calls, answered = None, {}, set()
    for entry in conversation(transcript):
        if parse_time(entry["timestamp"]) >= started:
            return None  # already moving again
        last = entry
        if entry["type"] == "assistant":
            for block in blocks(entry, "tool_use"):
                calls[block.get("id")] = (block, entry["timestamp"])
        elif blocks(entry, "tool_result"):
            answered.update(b.get("tool_use_id") for b in blocks(entry, "tool_result"))
        else:
            calls, answered = {}, set()  # a new turn
    if not calls or not mid_turn(last):
        return None
    if parse_time(last["timestamp"]) < died - WINDOW:
        if set(calls) - answered:
            log(
                f"not prompted: {session}: a tool call with no result is older than the {WINDOW} window ({transcript})"
            )
        return None
    unanswered = [key for key in calls if key not in answered]
    tool, when = calls[unanswered[-1] if unanswered else list(calls)[-1]]
    given = json.dumps(tool.get("input", {}))[:200]
    outcome = (
        "no result was recorded"
        if unanswered
        else "its result came back and nothing followed"
    )
    return (
        f"herdr restarted at {started:%Y-%m-%dT%H:%M:%SZ} and cut this session off partway through a turn. "
        f"Last tool call: {tool.get('name')} {given} at {when}; {outcome}. "
        "Re-check state before you continue: a step may have half-happened."
    )


def pane_of(session_id):
    """(pane id, its status), or (None, why there is no pane)."""
    out = subprocess.run(
        ["herdr", "agent", "list"], capture_output=True, text=True, timeout=10
    )
    if out.returncode != 0:
        return None, f"herdr agent list exited {out.returncode}"
    for agent in json.loads(out.stdout)["result"]["agents"]:
        if (agent.get("agent_session") or {}).get("value") == session_id:
            return agent["pane_id"], agent.get("agent_status")
    return None, "no herdr agent runs this session"


def deliver(payload):
    session, transcript = payload["session_id"], payload["transcript_path"]
    died, started = restart_times(
        Path(os.environ["HERDR_SOCKET_PATH"]).with_name("herdr-server.log")
    )
    if datetime.now(UTC) - started > FRESH or not interruption_prompt(
        session, transcript, died, started
    ):
        return
    deadline = time.monotonic() + float(
        os.environ.get("RESTART_REPROMPT_WAIT_S") or WAIT_S
    )
    while True:
        pane, detail = pane_of(session)
        if pane and detail in ("idle", "done"):
            break
        if time.monotonic() >= deadline:
            why = f"pane {pane} never went idle ({detail})" if pane else detail
            log(f"not prompted: {session}: {why}")
            return
        time.sleep(1)
    prompt = interruption_prompt(
        session, transcript, died, started
    )  # again: someone may have typed while we waited
    if not prompt:
        return
    STATE.mkdir(parents=True, exist_ok=True)
    try:
        (STATE / f"{session}.{int(started.timestamp())}").touch(exist_ok=False)
    except FileExistsError:
        return
    sent = subprocess.run(
        ["herdr", "agent", "prompt", pane, prompt],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if sent.returncode != 0:
        log(
            f"not prompted: {session}: herdr agent prompt {pane} exited {sent.returncode}: {sent.stderr.strip()}"
        )
        return
    log(f"prompted {session} in pane {pane} ({transcript})")


def main():
    if os.environ.get("HERDR_ENV") != "1":
        return
    raw = sys.stdin.read()
    payload = json.loads(raw)
    if payload.get("source") != "resume" or payload.get("agent_id"):
        return
    if not os.environ.get("RESTART_REPROMPT_FOREGROUND"):
        # The pane cannot take a prompt until this hook returns.
        child = subprocess.Popen(
            [sys.executable, __file__],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, "RESTART_REPROMPT_FOREGROUND": "1"},
            text=True,
        )
        child.stdin.write(raw)
        child.stdin.close()
        return
    try:
        deliver(payload)
    except Exception as error:  # detached: the log is the only place this can be seen
        log(
            f"not prompted: {payload.get('session_id')}: {type(error).__name__}: {error}"
        )


if __name__ == "__main__":
    main()
