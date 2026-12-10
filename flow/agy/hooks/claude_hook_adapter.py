#!/usr/bin/env python3
"""Bridge Antigravity CLI (`agy`) hooks to existing `flow/claude/hooks/*.sh`.

Reuses the Claude hook scripts in place so git-ownership, footgun, and post-push
rules never drift between harnesses. Translates `agy` camelCase protojson input
to Claude's snake_case input, runs the target hook in the agent's `cwd`, and
maps blocks/denies back to strict `agy` camelCase protojson on stdout.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
from pathlib import Path

CLAUDE_HOOKS_DIR = Path(__file__).resolve().parents[2] / "claude" / "hooks"


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")


def _extract_command(event: dict) -> str:
    tool_call = event.get("toolCall")
    if not isinstance(tool_call, dict):
        return ""
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ""
    for key in ("CommandLine", "command", "Command"):
        value = args.get(key)
        if isinstance(value, str):
            return value
    return ""


def _parse_claude_block(stdout: str, stderr: str) -> str | None:
    text = stdout.strip()
    if text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            if data.get("decision") == "block":
                return str(data.get("reason") or "Blocked by Claude hook.")
            hook_out = data.get("hookSpecificOutput")
            if isinstance(hook_out, dict) and hook_out.get("permissionDecision") == "deny":
                return str(
                    hook_out.get("permissionDecisionReason")
                    or hook_out.get("reason")
                    or "Denied by Claude hook."
                )
    if stderr.strip():
        return stderr.strip()
    return None


def _run_pre(script: Path, event: dict, *, fail_closed: bool) -> dict:
    if not script.is_file():
        if fail_closed:
            return {
                "decision": "deny",
                "reason": f"claude_hook_adapter: missing fail-closed hook {script}",
            }
        return {"decision": "allow"}

    command = _extract_command(event)
    if not command:
        return {"decision": "allow"}

    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else None
    run_cwd = cwd if cwd and Path(cwd).is_dir() else None
    claude_event = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": run_cwd or "",
        "transcript_path": event.get("transcriptPath", ""),
    }

    try:
        res = subprocess.run(
            ["bash", str(script)],
            input=json.dumps(claude_event),
            capture_output=True,
            text=True,
            cwd=run_cwd,
            timeout=18,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        if fail_closed:
            return {
                "decision": "deny",
                "reason": f"claude_hook_adapter: {script.name} failed to run ({exc})",
            }
        return {"decision": "allow"}

    if res.returncode == 2:
        reason = _parse_claude_block(res.stdout, res.stderr) or f"Blocked by {script.name}."
        return {"decision": "deny", "reason": reason}

    if res.returncode != 0:
        if fail_closed:
            detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
            return {
                "decision": "deny",
                "reason": f"claude_hook_adapter: {script.name} errored ({detail})",
            }
        return {"decision": "allow"}

    if res.stdout.strip():
        reason = _parse_claude_block(res.stdout, "")
        if reason is not None:
            return {"decision": "deny", "reason": reason}

    # PreToolUse requires an explicit `decision`; omitting it ({}) denies with an empty reason.
    return {"decision": "allow"}


def _run_post(script: Path, event: dict) -> dict:
    if not script.is_file():
        return {}
    if event.get("error"):
        return {}

    command = _extract_command(event)
    if not command:
        return {}

    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else None
    run_cwd = cwd if cwd and Path(cwd).is_dir() else None
    claude_event = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {"stdout": "", "stderr": ""},
        "cwd": run_cwd or "",
        "transcript_path": event.get("transcriptPath", ""),
    }

    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["bash", str(script)],
            input=json.dumps(claude_event),
            capture_output=True,
            text=True,
            cwd=run_cwd,
            timeout=13,
            check=False,
        )

    # Never emit overwriteResult so the agent keeps the real command output.
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("pre", "post"))
    parser.add_argument("--fail-closed", action="store_true")
    parser.add_argument("script", help="Script filename under flow/claude/hooks/")
    args = parser.parse_args(argv)

    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        if args.phase == "pre" and args.fail_closed:
            _emit(
                {
                    "decision": "deny",
                    "reason": f"claude_hook_adapter: unreadable hook stdin JSON ({exc})",
                }
            )
            return 0
        _emit({"decision": "allow"} if args.phase == "pre" else {})
        return 0

    if not isinstance(event, dict):
        event = {}

    script = CLAUDE_HOOKS_DIR / args.script
    if args.phase == "pre":
        out = _run_pre(script, event, fail_closed=args.fail_closed)
    else:
        out = _run_post(script, event)
    _emit(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
