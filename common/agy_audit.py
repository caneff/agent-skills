"""The `agy` audit launch (#2478), the long-run counterpart of `agy_session.run`.

Kept beside `agy_session.py`, not in it: that file is over the size cap and may not grow
(`tests/file-size-exceptions.txt`). It goes through `agy_session.launch_env`, so the login check,
the browser-opener stubs and the `HERDR_*` drop apply as for every other launch."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_session
import agy_transcript
import shellcmd

MAX_AUDIT_PROMPT_BYTES = 120_000
KILL_GRACE = 30
MAX_SETTINGS_BYTES = 100_000  # one argv string is capped at 128 KiB
USER_SETTINGS = ".gemini/antigravity-cli/settings.json"
LISTS = ("allow", "deny", "ask")


def user_permissions() -> dict:
    """The user's own `allow`, `deny` and `ask` rules; all empty with no settings file.
    One that cannot be read refuses the run: its deny rules would be dropped unseen."""
    path = Path.home() / USER_SETTINGS
    try:
        held = json.loads(path.read_text(encoding="utf-8")).get("permissions", {})
        lists = {key: held.get(key, []) for key in LISTS}
        if not all(isinstance(rules, list) for rules in lists.values()):
            raise ValueError("a permissions list is not a list")
    except FileNotFoundError:
        return {key: [] for key in LISTS}
    except (OSError, ValueError, AttributeError) as e:
        raise agy_session.Refused(f"cannot read {path}: {e}") from None
    return lists


def audit_settings() -> str:
    """This session's `--settings`: the user's rules, plus every read and every MCP tool
    allowed, and no deny rule of its own (ruled 2026-12-14, #2637). A `--settings` list
    replaces the user's list of the same name
    (docs/research/agy-headless-cli-reference.md, section 12), so each carries theirs."""
    mine = user_permissions()
    permissions = {
        "allow": [*mine["allow"], "read_file(*)", "mcp(*)"],
        "deny": mine["deny"],
        "ask": mine["ask"],
    }
    text = json.dumps({"permissions": permissions})
    if len(text.encode()) > MAX_SETTINGS_BYTES:
        raise agy_session.Refused(
            f"the audit's permission rules are over {MAX_SETTINGS_BYTES} bytes:"
            " too many user rules"
        )
    return text


def walk_settings() -> dict:
    """The `--settings` of a `fresh-eyes` walk: the user's `allow` rules plus every read. The
    list replaces the user's, and outside `auto` mode a command with no allow rule is
    soft-denied, which ends the walk. No `deny` or `ask`, so the user's own stay."""
    return {"permissions": {"allow": [*user_permissions()["allow"], "read_file(*)"]}}


def audit(
    prompt: str,
    repo: str,
    log: str,
    timeout: int,
    on_start: Callable[[], None] = lambda: None,
) -> str | None:
    """Start one `agy` audit session in `repo`; None on success, else why it failed.

    argv is `agy -p <prompt> --model MODEL --output-format json --print-timeout <timeout>s
    --settings <audit_settings()> --mode accept-edits`, slash commands left on. The shell
    runs unsandboxed, as Claude's audit shell does (ruled 2026-12-14, #2800): headless `agy`
    otherwise runs in `auto` mode, which turns the terminal sandbox on. So there is no
    `--sandbox` flag either, and a `BypassSandbox` call, which `bypass_reason` names, means
    the launch went wrong. Each tool follows `toolPermission` (`request-review`), so it needs
    an allow rule in the settings. stdout and stderr go to the file `log`. It runs inside
    `launch_env`, so no login means no `agy` process. There is no usage reading and no Budget
    (ruled 2026-12-11). `agy` cancels a turn at its print timeout and still exits 0, so a run
    whose wall time reached `timeout` is a failure; the quota phrases (`agy_session.QUOTA`) count
    only on a failed exit, as in `run`, so an answer that quotes one is not a quota failure; its process group is killed at
    `timeout + KILL_GRACE`, as `run` does. `on_start` is called once `agy` is running, so a caller
    can tell a failed run from one that never started."""
    if len(prompt.encode()) > MAX_AUDIT_PROMPT_BYTES:
        return f"prompt over {MAX_AUDIT_PROMPT_BYTES} bytes: `agy` was not started"
    try:
        argv = [
            "agy", "-p", prompt,
            "--model", agy_session.MODEL,
            "--output-format", "json",
            "--print-timeout", f"{timeout}s",
            "--settings", audit_settings(),
            "--mode", "accept-edits",
        ]  # fmt: skip
        with (
            agy_session.launch_env({**shellcmd.scrubbed_env(), "PWD": repo}) as env,
            Path(log).open("w+", errors="replace") as out,
        ):
            started = time.monotonic()
            proc = subprocess.Popen(
                argv,
                cwd=repo,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            on_start()
            hung = False
            try:
                proc.wait(timeout=timeout + KILL_GRACE)
            except subprocess.TimeoutExpired:
                hung = True
            finally:
                elapsed = time.monotonic() - started
                with contextlib.suppress(OSError):  # whatever it started goes with it
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            out.seek(0)
            said = out.read()
    except agy_session.Refused as e:
        return str(e)
    except OSError as e:
        return f"cannot run `agy`: {e}"
    if hung:
        return f"`agy` did not finish in {timeout + KILL_GRACE}s"
    if elapsed >= timeout:
        return "reached the print timeout"
    if proc.returncode != 0:
        if agy_session.QUOTA.search(said):
            return "agy quota reached"
        return f"`agy` exited {proc.returncode}"
    return None


def bypass_reason(log: str) -> str | None:
    """Why the run whose `log` this is cannot be shown to have kept every command in its
    sandbox, or None: a `run_command` call with `BypassSandbox` true in the transcript of the
    conversation the log's JSON answer names, or of any subagent of it. A transcript that
    cannot be read, or a subagent with no record, is said to be unchecked, never clean."""
    try:
        said = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"sandbox bypass not checked: cannot read {log}: {e}"
    pending = []
    for line in said.splitlines():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            cid = json.loads(line)["conversation_id"]
            if isinstance(cid, str) and cid:
                pending = [cid]
    if not pending:
        return "sandbox bypass not checked: the log names no conversation"
    root, seen, bypassed, found, unchecked = pending[0], set(), 0, 0, []
    while pending:
        cid = pending.pop()
        if cid in seen:
            continue
        seen.add(cid)
        system = Path.home() / agy_session.BRAIN / cid / ".system_generated"
        path = system / "logs" / "transcript_full.jsonl"
        try:
            steps = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
            calls = agy_transcript.tool_calls(steps)
            used = [(t.get("name"), t.get("args") or {}) for t in calls]
            found += len(used)
            bypassed += sum(
                name == "run_command"
                and args.get("BypassSandbox") not in (None, False, "false")
                for name, args in used
            )
            if not steps:
                raise ValueError("it holds no step")
            children = [p.stem for p in (system / "subagents").glob("*.json")]
        except (OSError, ValueError, TypeError, AttributeError) as e:
            unchecked.append(f"cannot check {path}: {e}")
            continue
        spawned = sum(name == "invoke_subagent" for name, _ in used)
        if spawned > len(children):
            unchecked.append(
                f"conversation {cid} made {spawned} `invoke_subagent` calls"
                f" and records {len(children)} subagents"
            )
        pending += children
    if not (found or unchecked):  # a renamed key would read as every command sandboxed
        unchecked.append(f"no tool call found in the transcript of {root}")
    reasons = []
    if bypassed:
        reasons.append(
            f"bypassed the sandbox (BypassSandbox on {bypassed} `run_command` calls)"
        )
    if unchecked:
        reasons.append(f"sandbox bypass not checked: {unchecked[0]}")
    return "; ".join(reasons) or None
