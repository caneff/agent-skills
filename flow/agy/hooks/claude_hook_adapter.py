#!/usr/bin/env python3
"""Bridge Antigravity CLI (`agy`) hooks to existing `flow/claude/hooks/*.sh`.

Reuses the Claude hook scripts in place so git-ownership, footgun, and post-push
rules never drift between harnesses. Translates `agy` camelCase protojson input
to Claude's snake_case input, runs the target hook in the agent's `cwd`, and
maps blocks/denies back to strict `agy` camelCase protojson on stdout.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

CLAUDE_HOOKS_DIR = Path(__file__).resolve().parents[2] / "claude" / "hooks"


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")


def _fail_or_allow(*, fail_closed: bool, phase: str, msg: str) -> dict:
    if phase == "pre" and fail_closed:
        return {"decision": "deny", "reason": msg}
    sys.stderr.write(f"{msg}\n")
    return {"decision": "allow"} if phase == "pre" else {}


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


def _resolve_cwd(event: dict) -> tuple[str | None, str | None]:
    """Return `(run_cwd, error_detail)` for `event['cwd']` without crashing."""
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return None, "missing cwd in hook payload"
    try:
        if Path(cwd).is_dir():
            return cwd, None
    except (OSError, ValueError) as exc:
        return None, f"unreadable cwd {cwd!r} ({exc})"
    return None, f"cwd is not a directory ({cwd!r})"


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
            if isinstance(hook_out, dict) and (
                hook_out.get("permissionDecision") == "deny"
            ):
                return str(
                    hook_out.get("permissionDecisionReason")
                    or hook_out.get("reason")
                    or "Denied by Claude hook."
                )
    if stderr.strip():
        return stderr.strip()
    return None


def _system_message(stdout: str) -> str | None:
    """The `systemMessage` of a Claude hook's answer, which also goes to stderr."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    message = data.get("systemMessage") if isinstance(data, dict) else None
    if not isinstance(message, str) or not message.strip():
        return None
    sys.stderr.write(f"claude_hook_adapter: {message.strip()}\n")
    return message.strip()


def _run_pre(
    script: Path,
    event: dict,
    *,
    fail_closed: bool,
    timeout: int,
) -> dict:
    if not script.is_file():
        return _fail_or_allow(
            fail_closed=fail_closed,
            phase="pre",
            msg=f"claude_hook_adapter: missing hook {script}",
        )

    command = _extract_command(event)
    if not command:
        return _fail_or_allow(
            fail_closed=fail_closed,
            phase="pre",
            msg=f"claude_hook_adapter: missing command for {script.name}",
        )

    run_cwd, cwd_err = _resolve_cwd(event)
    if run_cwd is None and fail_closed:
        return _fail_or_allow(
            fail_closed=True,
            phase="pre",
            msg=f"claude_hook_adapter: {script.name} cannot run ({cwd_err})",
        )
    if run_cwd is None:
        sys.stderr.write(
            f"claude_hook_adapter: {script.name} runs outside the agent's cwd "
            f"({cwd_err})\n"
        )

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
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return _fail_or_allow(
            fail_closed=fail_closed,
            phase="pre",
            msg=f"claude_hook_adapter: {script.name} failed to run ({exc})",
        )

    if res.returncode == 2:
        reason = (
            _parse_claude_block(res.stdout, res.stderr) or f"Blocked by {script.name}."
        )
        return {"decision": "deny", "reason": reason}

    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
        return _fail_or_allow(
            fail_closed=fail_closed,
            phase="pre",
            msg=f"claude_hook_adapter: {script.name} errored ({detail})",
        )

    if res.stdout.strip():
        reason = _parse_claude_block(res.stdout, "")
        if reason is not None:
            return {"decision": "deny", "reason": reason}
        warning = _system_message(res.stdout)
        # A guard says "I did not run" as a systemMessage and exit 0.
        if warning and fail_closed:
            return {"decision": "deny", "reason": warning}

    return {"decision": "allow"}


def _run_post(script: Path, event: dict, *, timeout: int) -> dict:
    if not script.is_file():
        sys.stderr.write(f"claude_hook_adapter: missing post hook {script}\n")
        return {}
    if event.get("error"):
        return {}

    command = _extract_command(event)
    if not command:
        return {}

    run_cwd, cwd_err = _resolve_cwd(event)
    if run_cwd is None:
        sys.stderr.write(
            f"claude_hook_adapter: skipping post hook {script.name} ({cwd_err})\n"
        )
        return {}

    # agy PostToolUse stdin does not include command stdout/stderr (agy's builtin
    # `agy-customizations/docs/hooks.md`),
    # so `event.get("error")` above is the failure signal and `tool_response`
    # carries empty strings for Claude hook compatibility.
    claude_event = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {"stdout": "", "stderr": ""},
        "cwd": run_cwd,
        "transcript_path": event.get("transcriptPath", ""),
    }

    try:
        res = subprocess.run(
            ["bash", str(script)],
            input=json.dumps(claude_event),
            capture_output=True,
            text=True,
            cwd=run_cwd,
            timeout=timeout,
            check=False,
        )
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
            sys.stderr.write(
                f"claude_hook_adapter: post hook {script.name} errored ({detail})\n"
            )
        elif res.stdout.strip():
            # agy PostToolUse has no additionalContext field; log notices to stderr.
            sys.stderr.write(
                f"claude_hook_adapter: post hook {script.name}: {res.stdout.strip()}\n"
            )
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(
            f"claude_hook_adapter: post hook {script.name} failed ({exc})\n"
        )

    # Never emit overwriteResult so the agent keeps the real command output.
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("pre", "post"))
    parser.add_argument("--fail-closed", action="store_true")
    parser.add_argument("--timeout", type=int, default=None)
    parser.add_argument("script", help="Script filename under flow/claude/hooks/")
    args = parser.parse_args(argv)

    timeout = (
        args.timeout
        if args.timeout is not None
        else (16 if args.phase == "pre" else 12)
    )
    raw = sys.stdin.read()
    if not raw.strip():
        _emit(
            _fail_or_allow(
                fail_closed=args.fail_closed,
                phase=args.phase,
                msg="claude_hook_adapter: empty hook stdin payload",
            )
        )
        return 0

    try:
        event = json.loads(raw)
    except json.JSONDecodeError as exc:
        _emit(
            _fail_or_allow(
                fail_closed=args.fail_closed,
                phase=args.phase,
                msg=f"claude_hook_adapter: unreadable hook stdin JSON ({exc})",
            )
        )
        return 0

    if not isinstance(event, dict):
        _emit(
            _fail_or_allow(
                fail_closed=args.fail_closed,
                phase=args.phase,
                msg="claude_hook_adapter: hook stdin JSON was not an object",
            )
        )
        return 0

    script = CLAUDE_HOOKS_DIR / args.script
    if args.phase == "pre":
        out = _run_pre(script, event, fail_closed=args.fail_closed, timeout=timeout)
    else:
        out = _run_post(script, event, timeout=timeout)
    _emit(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
