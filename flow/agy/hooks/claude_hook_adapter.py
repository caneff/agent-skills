#!/usr/bin/env python3
"""Bridge Antigravity CLI (`agy`) hooks to existing `flow/claude/hooks/*.sh`.

Reuses the Claude hook scripts in place so git-ownership, footgun, and post-push
rules never drift between harnesses. Translates `agy` camelCase protojson input
to Claude's snake_case input, runs the target hook in the agent's `cwd`, and
maps blocks/denies back to strict `agy` camelCase protojson on stdout. A
rewritten command becomes `overwrite`, and text for the model is queued for
`inject_context.py` (`context_queue.py`).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import context_queue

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


def _extract_path(event: dict) -> str:
    """The file an `agy` edit tool names."""
    tool_call = event.get("toolCall")
    args = tool_call.get("args") if isinstance(tool_call, dict) else None
    if not isinstance(args, dict):
        return ""
    for key in ("Path", "TargetFile", "AbsolutePath", "FilePath"):
        value = args.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _claude_event(event: dict, command: str, cwd: str) -> dict:
    tool_call = event.get("toolCall")
    args = tool_call.get("args", {})
    # `agy` has no background flag: a command it is not asked to wait for gets
    # the smallest wait, 500 ms, or `IsDaemon`.
    wait = args.get("WaitMsBeforeAsync")
    background = args.get("IsDaemon") is True or (isinstance(wait, int) and wait <= 500)
    return {
        "tool_name": "Bash",
        "tool_input": {
            "command": command,
            "run_in_background": background,
            "description": args.get("toolSummary", ""),
        },
        "tool_use_id": tool_call.get("id", ""),
        "session_id": event.get("conversationId", ""),
        "cwd": cwd,
        "transcript_path": event.get("transcriptPath", ""),
    }


def _native_rule(command: str) -> str | None:
    """Why `command` must not be rewritten: the `agy` `ask` or `deny` rule that
    names it, or that the rules cannot be read. `agy` matches them against the
    rewritten command, and `job-run -- bash -c '...'` matches none."""
    path = Path.home() / ".gemini" / "antigravity-cli" / "settings.json"
    flat = " ".join(command.split())
    try:
        permissions = json.loads(path.read_text(encoding="utf-8")).get(
            "permissions", {}
        )
        ask, deny = permissions.get("ask", []), permissions.get("deny", [])
        if not (isinstance(ask, list) and isinstance(deny, list)):
            return "agy's permission rules cannot be read (ask or deny is not a list)"
        rules = [*ask, *deny]
        for rule in rules:
            found = re.fullmatch(r"command\((.*)\)", rule, re.DOTALL)
            if found and " ".join(found[1].split("*")[0].split()) in flat:
                return f"it matches the agy rule {rule}"
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return f"agy's permission rules cannot be read ({exc})"
    return None


def _uncapped_where_job_run_cannot_cap(command: str) -> str:
    """`agy` can run commands where no capped scope can be made, and there
    `job-run` refuses its default memory cap. It refuses `--memory 0` wherever it
    can cap (#2903), so the command's own shell asks it, since this hook's
    environment is not the one the command runs in."""
    if not command.startswith("job-run "):
        return command
    probe = "$(job-run --can-cap >/dev/null 2>&1 || echo --memory 0)"
    return f"job-run {probe} {command.removeprefix('job-run ')}"


def _claude_answer(stdout: str) -> dict:
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _is_object(stdout: str) -> bool:
    try:
        return isinstance(json.loads(stdout), dict)
    except json.JSONDecodeError:
        return False


def _context(answer: dict) -> list[str]:
    """What a Claude hook's answer says to the model or the user."""
    hook_out = answer.get("hookSpecificOutput")
    extra = hook_out.get("additionalContext") if isinstance(hook_out, dict) else None
    return [
        text
        for text in (answer.get("systemMessage"), extra)
        if isinstance(text, str) and text.strip()
    ]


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


def _block_reason(answer: dict) -> str | None:
    """Why a Claude hook's answer blocks the call, or None when it does not."""
    if answer.get("decision") == "block":
        return str(answer.get("reason") or "Blocked by Claude hook.")
    hook_out = answer.get("hookSpecificOutput")
    if isinstance(hook_out, dict) and hook_out.get("permissionDecision") == "deny":
        return str(
            hook_out.get("permissionDecisionReason")
            or hook_out.get("reason")
            or "Denied by Claude hook."
        )
    return None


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

    claude_event = _claude_event(event, command, run_cwd or "")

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
            _block_reason(_claude_answer(res.stdout))
            or res.stderr.strip()
            or f"Blocked by {script.name}."
        )
        return {"decision": "deny", "reason": reason}

    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
        return _fail_or_allow(
            fail_closed=fail_closed,
            phase="pre",
            msg=f"claude_hook_adapter: {script.name} errored ({detail})",
        )

    out: dict = {"decision": "allow"}
    answer = _claude_answer(res.stdout)
    if fail_closed and res.stdout.strip() and not _is_object(res.stdout):
        return {
            "decision": "deny",
            "reason": f"claude_hook_adapter: {script.name} printed a non-JSON answer: "
            f"{res.stdout.strip()[:200]}",
        }
    reason = _block_reason(answer)
    if reason is not None:
        return {"decision": "deny", "reason": reason}
    message = answer.get("systemMessage")
    # A guard says "I did not run" as a systemMessage and exit 0.
    if fail_closed and isinstance(message, str) and message.strip():
        return {"decision": "deny", "reason": message.strip()}
    for note in _context(answer):
        context_queue.queue(event, note)

    hook_out = answer.get("hookSpecificOutput")
    updated = hook_out.get("updatedInput") if isinstance(hook_out, dict) else None
    rewritten = updated.get("command") if isinstance(updated, dict) else None
    if isinstance(rewritten, str):
        why = _native_rule(command)
        if why is None:
            out["overwrite"] = {
                "CommandLine": _uncapped_where_job_run_cannot_cap(rewritten)
            }
        else:
            context_queue.queue(
                event,
                f"`{command}` was not wrapped by {script.name}, because {why}, so "
                "this background job leaves no `job-run` record.",
            )
    return out


def _run_post(script: Path, event: dict, *, timeout: int) -> dict:
    if not script.is_file():
        sys.stderr.write(f"claude_hook_adapter: missing post hook {script}\n")
        return {}
    if event.get("error"):
        return {}

    command = _extract_command(event)
    file_path = _extract_path(event)
    if not command and not file_path:
        tool = (event.get("toolCall") or {}).get("name")
        if tool and tool != "run_command":
            context_queue.queue(
                event,
                f"`{tool}` named no file path the adapter reads, so this edit "
                f"was not checked by {script.name}.",
            )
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
        "tool_name": "Bash" if command else "Edit",
        "tool_input": {"command": command} if command else {"file_path": file_path},
        "tool_response": {"stdout": "", "stderr": ""},
        "session_id": event.get("conversationId", ""),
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
        elif notes := _context(_claude_answer(res.stdout)):
            for note in notes:
                context_queue.queue(event, note)
        elif res.stdout.strip():
            # Anything that is not a hook answer is a log line, not for the model.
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
