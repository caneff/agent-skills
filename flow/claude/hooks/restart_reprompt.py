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
from datetime import datetime, timedelta, timezone
from pathlib import Path

WINDOW = timedelta(minutes=10)
FRESH = timedelta(minutes=30)
WAIT_S = 300
STATE = Path.home() / ".local/state/restart-reprompt"


def log(message):
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "log").open("a") as out:
        out.write(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {message}\n")


def parse_time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def restart_times(server_log):
    """(last sign of life of the old server, start of the running one)."""
    previous = found = None
    with open(server_log, errors="replace") as lines:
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
    with open(transcript, errors="replace") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # the line the restart cut in half
            if entry.get("type") not in ("user", "assistant") or entry.get("isSidechain") or entry.get("isMeta"):
                continue
            message = entry.get("message")
            if not isinstance(message, dict) or message.get("model") == "<synthetic>" or not entry.get("timestamp"):
                continue
            yield entry


def cut_off(transcript, died, started):
    """What to say about the interrupted step, or None when there is none."""
    last = call = None
    returned = False
    for entry in conversation(transcript):
        if parse_time(entry["timestamp"]) >= started:
            return None  # already moving again
        last = entry
        if entry["type"] == "assistant" and blocks(entry, "tool_use"):
            call, returned = entry, False
        elif blocks(entry, "tool_result"):
            returned = True
    if last is None or call is None or parse_time(last["timestamp"]) < died - WINDOW:
        return None
    wanted = "tool_use" if last["type"] == "assistant" else "tool_result"
    if not blocks(last, wanted):
        return None
    tool = blocks(call, "tool_use")[-1]
    given = " ".join(json.dumps(tool.get("input", {})).split())[:200]
    outcome = "its result came back and nothing followed" if returned else "no result was recorded"
    return (
        f"herdr restarted at {started:%Y-%m-%dT%H:%M:%SZ} and cut this session off partway through a turn. "
        f"Last tool call: {tool.get('name')} {given} at {call['timestamp']}; {outcome}. "
        "Re-check state before you continue: a step may have half-happened."
    )


def pane_of(session_id):
    """(pane id, status) of the agent running `session_id`, or (None, why)."""
    out = subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True, timeout=10)
    if out.returncode != 0:
        return None, f"herdr agent list exited {out.returncode}"
    for agent in json.loads(out.stdout)["result"]["agents"]:
        if (agent.get("agent_session") or {}).get("value") == session_id:
            return agent["pane_id"], agent.get("agent_status")
    return None, "no herdr agent runs this session"


def deliver(payload):
    session, transcript = payload["session_id"], payload["transcript_path"]
    died, started = restart_times(Path(os.environ["HERDR_SOCKET_PATH"]).with_name("herdr-server.log"))
    if datetime.now(timezone.utc) - started > FRESH or not cut_off(transcript, died, started):
        return
    deadline = time.monotonic() + float(os.environ.get("RESTART_REPROMPT_WAIT_S") or WAIT_S)
    while True:
        pane, status = pane_of(session)
        if pane and status in ("idle", "done"):
            break
        if time.monotonic() >= deadline:
            log(f"not prompted: {session}: pane {pane} never went idle ({status})")
            return
        time.sleep(1)
    prompt = cut_off(transcript, died, started)  # again: someone may have typed while we waited
    if not prompt:
        return
    STATE.mkdir(parents=True, exist_ok=True)
    try:
        (STATE / f"{session}.{int(started.timestamp())}").touch(exist_ok=False)
    except FileExistsError:
        return
    sent = subprocess.run(["herdr", "agent", "prompt", pane, prompt], capture_output=True, text=True, timeout=30)
    if sent.returncode != 0:
        log(f"not prompted: {session}: herdr agent prompt {pane} exited {sent.returncode}: {sent.stderr.strip()}")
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
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, env={**os.environ, "RESTART_REPROMPT_FOREGROUND": "1"}, text=True,
        )
        child.stdin.write(raw)
        child.stdin.close()
        return
    try:
        deliver(payload)
    except Exception as error:  # detached: the log is the only place this can be seen
        log(f"not prompted: {payload.get('session_id')}: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
