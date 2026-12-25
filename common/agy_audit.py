"""The `agy` audit launch (#2478), the long-run counterpart of `agy_session.run`.

It goes through `agy_session.launch_env`, so the login check, the browser-opener stubs and the
`HERDR_*` drop apply as for every other launch."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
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
QUOTA_REASON = "agy quota reached"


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
    """This session's `--settings`: the user's rules, plus every read and every MCP tool allowed
    and no deny rule of its own (ruled 2026-12-14, #2637), plus every command (#2800). A
    `--settings` list replaces the user's list of the same name
    (docs/research/agy-headless-cli-reference.md, section 12), so each carries theirs."""
    mine = user_permissions()
    permissions = {
        "allow": [*mine["allow"], "command(*)", "read_file(*)", "mcp(*)"],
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


def audit(
    prompt: str,
    repo: str,
    log: str,
    timeout: int | float,
    on_start: Callable[[], None] = lambda: None,
    model: str | None = None,
    conversation: str | None = None,
) -> str | None:
    """Start one `agy` audit session in `repo`; None on success, else why it failed.
    With a `conversation` id it passes `--conversation <id>`, continuing that session.

    argv is `agy -p <prompt> --model <model or agy_session.MODEL> --output-format json
    --print-timeout <timeout>s --mode accept-edits --settings <audit_settings()>`,
    slash commands left on. The mode keeps the shell out of a sandbox (#2800): headless `agy`
    with no mode runs in `auto`, which turns the terminal sandbox on, with no network and
    `~/.cache` read-only. So a command reaches the network and every file the user can; `ask`
    and `deny` rules still hold. Outside `auto` a tool needs an allow rule, hence `command(*)`.
    stdout and stderr go to the file `log`. It runs inside `launch_env`, so no login means no
    `agy` process. There is no usage reading and no Budget (ruled 2026-12-11). `agy` cancels a
    turn at its print timeout and still exits 0, so a run whose wall time reached `timeout` is a
    failure; the quota phrases (`agy_session.QUOTA`) count only on a failed exit, as in `run`,
    so an answer that quotes one is not a quota failure; its process group is killed at `timeout
    + KILL_GRACE`, as `run` does. `on_start` is called once `agy` is running, so a caller can
    tell a failed run from one that never started."""
    if len(prompt.encode()) > MAX_AUDIT_PROMPT_BYTES:
        return f"prompt over {MAX_AUDIT_PROMPT_BYTES} bytes: `agy` was not started"
    timeout_arg = f"{int(timeout)}s" if float(timeout).is_integer() else f"{timeout}s"
    try:
        argv = [
            "agy", "-p", prompt,
            "--model", model or agy_session.MODEL,
            "--output-format", "json",
            "--print-timeout", timeout_arg,
            "--mode", "accept-edits",
            "--settings", audit_settings(),
        ]  # fmt: skip
        if conversation:
            argv += ["--conversation", conversation]
        with (
            agy_session.launch_env(
                {**shellcmd.scrubbed_env(), "PWD": repo, "AUDITS_NO_OPEN": "1"}
            ) as env,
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
    result = _result(said)
    # a quota stop that outlasted the timeout is still a quota stop
    if (
        result is not None
        and result.get("status") != "SUCCESS"
        and agy_session.QUOTA.search(str(result.get("error") or ""))
    ):
        return QUOTA_REASON
    if proc.returncode != 0 and agy_session.QUOTA.search(said):
        return QUOTA_REASON
    if elapsed >= timeout:
        return "reached the print timeout"
    if proc.returncode != 0:
        return f"`agy` exited {proc.returncode}"
    # An answer with no status is a failure too, bar one that names denied actions:
    # the caller reads those.
    if result is not None and not (
        result.get("status") == "SUCCESS"
        or ("status" not in result and result.get("denied_actions"))
    ):
        return _not_success(result)
    return None


def conversation_id(log: str) -> str | None:
    """The `conversation_id` of the last JSON answer in the `agy` output `log`, or None
    when it names none or cannot be read."""
    try:
        said = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = None
    for line in said.splitlines():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            cid = json.loads(line)["conversation_id"]
            if isinstance(cid, str) and cid:
                found = cid
    return found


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


def _json_objects(text: str) -> list[dict]:
    """JSON dict objects parsed from `agy -p --output-format json` stdout/stderr output."""
    objs, decoder, pos = [], json.JSONDecoder(), 0
    while (idx := text.find("{", pos)) != -1:
        try:
            obj, end = decoder.raw_decode(text, idx)
        except ValueError:
            pos = idx + 1
        else:
            if isinstance(obj, dict):
                objs.append(obj)
            pos = end
    return objs


def _not_success(result: dict) -> str:
    """Why an answer whose status is not SUCCESS is a failure."""
    detail = " ".join(str(result.get("error") or "").split())[:150]
    status = f"`agy` returned {result.get('status')}"
    return f"{status}: {detail}" if detail else status


def _result(text: str) -> dict | None:
    """The last JSON answer object in `agy`'s output, or None when it printed none."""
    results = [
        o
        for o in _json_objects(text)
        if any(k in o for k in ("status", "response", "error", "denied_actions"))
    ]
    return results[-1] if results else None


def ask(
    prompt: str,
    repo: str,
    log: str,
    timeout: int | float,
    model: str | None = None,
) -> tuple[int, str]:
    """Run one headless `agy -p` turn, appending its output to `log` and returning
    `(0, response_text)` on success or `(exit_code, raw_output)` on a non-zero non-quota
    exit. Raises `agy_session.QuotaReached` on quota exhaustion and `agy_session.Refused`
    on missing login (status 127), timeout, launch error, non-SUCCESS result, denied action,
    or empty/unparseable answer."""
    problem = agy_session.login_problem()
    if problem:
        raise agy_session.Refused(problem, 127)
    with tempfile.TemporaryDirectory(prefix="agy-ask-") as tmp:
        raw_log = str(Path(tmp, "agy.log"))
        why = audit(prompt, repo, raw_log, timeout, model=model)
        raw_text = (
            Path(raw_log).read_text(encoding="utf-8", errors="replace")
            if Path(raw_log).exists()
            else ""
        )
    with Path(log).open("a", encoding="utf-8") as out:
        out.write(raw_text or (f"{why}\n" if why else ""))
    if why == agy_session.NOT_LOGGED_IN:
        raise agy_session.Refused(why, 127)
    if why == QUOTA_REASON:
        raise agy_session.QuotaReached(why)
    if why:
        exited = re.fullmatch(r"`agy` exited (\d+)", why)
        if exited:
            return int(exited.group(1)), raw_text
        raise agy_session.Refused(why)
    res = _result(raw_text)
    if res is None:
        raise agy_session.Refused(f"`agy` returned no JSON answer (log {log})")
    if res.get("status") != "SUCCESS":
        err = str(res.get("error") or "")
        detail = " ".join(err.split())[:150]
        if agy_session.QUOTA.search(err):
            raise agy_session.QuotaReached(
                f"agy quota reached: {detail}" if detail else "agy quota reached"
            )
        raise agy_session.Refused(_not_success(res))
    if res.get("denied_actions"):
        raise agy_session.Refused(f"`agy` denied action: {res['denied_actions']}")
    response = res.get("response")
    if not isinstance(response, str) or not response.strip():
        raise agy_session.Refused("`agy` returned an empty answer")
    return 0, response
