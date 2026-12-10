#!/usr/bin/env python3
"""PreToolUse(run_command) hook: force_ask on host desktop/OBS hazards.

Mirrors the `permissions.ask` host guards in `flow/claude/settings.json`:
- `e2e.sh` with `--main-monitor`
- `taskkill` or `Stop-Process` targeting `obs64` / `obs` / `stream-rig`
"""

from __future__ import annotations

import json
import re
import sys

HAZARDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\be2e\.sh\b.*--main-monitor\b|--main-monitor\b.*\be2e\.sh\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "Host desktop hazard: e2e.sh --main-monitor takes over Chris's main monitor.",
    ),
    (
        re.compile(
            r"\btaskkill(?:\.exe)?\b.*\b(obs(?:64)?|stream-rig)\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "Host desktop hazard: taskkill on OBS or stream-rig requires Chris's approval.",
    ),
    (
        re.compile(
            r"\bStop-Process\b.*\b(obs(?:64)?|stream-rig)\b"
            r"|\b(obs(?:64)?|stream-rig)\b.*\bStop-Process\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "Host desktop hazard: Stop-Process on OBS or stream-rig requires approval.",
    ),
)


def check_command(command: str) -> dict:
    for pattern, reason in HAZARDS:
        if pattern.search(command):
            return {"decision": "force_ask", "reason": reason}
    return {"decision": "allow"}


def main() -> int:
    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"ask_host_hazards: invalid stdin JSON: {exc}\n")
        sys.stdout.write('{"decision": "allow"}\n')
        return 0

    if not isinstance(event, dict):
        sys.stderr.write("ask_host_hazards: stdin JSON was not an object\n")
        sys.stdout.write('{"decision": "allow"}\n')
        return 0

    tool_call = event.get("toolCall")
    args = tool_call.get("args") if isinstance(tool_call, dict) else None
    command = ""
    if isinstance(args, dict):
        for key in ("CommandLine", "command", "Command"):
            val = args.get(key)
            if isinstance(val, str):
                command = val
                break

    if not command:
        sys.stderr.write("ask_host_hazards: missing command in toolCall.args\n")

    sys.stdout.write(json.dumps(check_command(command)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
