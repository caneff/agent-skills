#!/usr/bin/env python3
"""PreToolUse(run_command) hook: force_ask on host desktop/OBS hazards.

Mirrors the `permissions.ask` host guards in `flow/claude/settings.json`:
- `e2e.sh` with `--main-monitor` or `--cursor-bench` (which implies it)
- `taskkill` or `Stop-Process` targeting `obs64` / `obs` / `stream-rig`

Input it cannot inspect is denied, never asked about: `hooks/guard.sh` does the
same for a crash or a hang of this process.
"""

from __future__ import annotations

import json
import re
import sys

HAZARDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\be2e\.sh\b.*--(main-monitor|cursor-bench)\b"
            r"|--(main-monitor|cursor-bench)\b.*\be2e\.sh\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "Host desktop hazard: e2e.sh --main-monitor or --cursor-bench takes over "
        "Chris's main monitor.",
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


def _deny(reason: str) -> int:
    sys.stderr.write(f"ask_host_hazards: {reason}\n")
    sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}) + "\n")
    return 0


def check_command(command: str) -> dict:
    for pattern, reason in HAZARDS:
        if pattern.search(command):
            return {"decision": "force_ask", "reason": reason}
    return {"decision": "allow"}


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return _deny("empty hook stdin payload; cannot inspect host hazards")

    try:
        event = json.loads(raw)
    except json.JSONDecodeError as exc:
        return _deny(f"invalid stdin JSON ({exc}); cannot inspect host hazards")

    if not isinstance(event, dict):
        return _deny("stdin JSON was not an object; cannot inspect host hazards")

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
        return _deny("missing command in toolCall.args; cannot inspect hazards")

    sys.stdout.write(json.dumps(check_command(command)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
