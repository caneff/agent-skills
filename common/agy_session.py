"""One headless `agy` session over stream-json, and the checks that the model saw all of it.

The one home of `agy`'s headless limits and their evidence
(docs/research/2026-12-05-agy-headless-message-limit.md); `fresh-eyes/fresh_eyes.py` sends
through here.

- No launch without a login: a logged-out `agy` opens a Google sign-in page on the desktop (about
  11 of them on 2026-12-05, from a test run under a temporary HOME). Every launch goes through
  `launch_env`, which refuses unless `~/.gemini/antigravity-cli/antigravity-oauth-token` holds a
  non-empty `token.refresh_token` (`login_problem`), and puts a directory of `xdg-open`,
  `wslview` and `rundll32` stubs that exit 1 first on the child's PATH. It also drops every
  `HERDR_*` variable (see its docstring). `run`, `agy_audit.audit` and the usage gate's
  `fetch_live` start `agy`.
- A message over MAX_MESSAGE_BYTES is cut by `agy`, which says nothing and still reports
  SUCCESS: it kept 192,000 bytes of 1.8 MB. So material goes in as several messages, each
  under the limit, as stream-json lines on stdin (Linux caps one argument at 128 KiB anyway).
- A session over MAX_TOTAL_BYTES is refused: 1,790,497 bytes made `agy` compact the
  conversation. No run has shown this size fits; the largest that passed was 271,211.
- At its print timeout `agy` cancels the turn and still reports SUCCESS, exit 0, so a run whose
  wall time reached the timeout is refused.
- Every message ends its material with a random sentinel line, and the model is asked for all of
  them back. A compacted model read its own transcript back with tools and recovered every
  sentinel, so `agy_transcript.verify` also reads `agy`'s transcript: each message whole, no
  cancelled or compaction step, no step opening with the compaction heading, and, unless the
  caller allows them, no tool call.
- `agy` runs its tools as it wants (ruled 2026-12-09, #2351): this module asks for no deny rule
  and refuses no run for which tool it called. What holds it to audit work is the callers'
  prompts and where they start it. Without a user-wide deny block headless `agy` runs commands,
  writes files, and under `--sandbox` lifts it on its own
  (docs/research/2026-12-06-agy-deny-rules-headless.md). A walk's reads are checked after the run
  (`agy_walk`).
- No `--sandbox` is passed, and `--mode accept-edits` is (#2800; why:
  docs/research/agy-headless-cli-reference.md, section 12).

Tokens: each `step_update` event carries one step's `usage`
(https://antigravity.google/docs/cli/headless/). `run` fills `turns`, one dict per message sent,
on every way out, a refusal included. A turn's figure is the sum over its steps that carry
`usage` or should: every step but `user_input` and `tool`. It is `unknown`, never zero, when one
of those never reached DONE or lacks the figure, when the turn has none of them, and when no
result closed the turn.

`Refused` carries a non-zero status: 127 `agy` would not start, 124 a timeout,
`agy_budget`'s OVER_BUDGET or UNMETERED, else `agy`'s own exit or 1. `QuotaReached` is the `Refused` of
`agy`'s own quota error.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import shellcmd

if TYPE_CHECKING:
    from agy_budget import Budget

# Model and effort in one `agy models` slug: edit the suffix to change the effort.
MODEL = "gemini-4-neon-xhigh"
MAX_MESSAGE_BYTES = 180_000
MAX_TOTAL_BYTES = 1_150_000
# How `agy` opens the summary it puts in place of a compacted history.
# Where `agy` keeps each conversation's own record of what reached the model.
BRAIN = Path(".gemini") / "antigravity-cli" / "brain"
TOKEN = Path(".gemini") / "antigravity-cli" / "antigravity-oauth-token"
# What `agy` calls to open a sign-in page; each is stubbed to fail, so none opens a browser.
BROWSER_OPENERS = ("xdg-open", "wslview", "rundll32", "rundll32.exe")
# The quota errors `agy` words itself; "disk quota exceeded" is not one.
QUOTA = re.compile(
    r"(?<!disk )quota (?:reached|exceeded|exhausted)|RESOURCE_EXHAUSTED|exhausted your capacity",
    re.IGNORECASE,
)


class Refused(Exception):
    """The session gave no reading the caller may use. `keep_answer`: there is a whole answer, and
    a copy of it outside `docs/research` can hold no secret (`agy_transcript.verify` sets it)."""

    keep_answer = False

    def __init__(self, why: str, status: int = 1):
        super().__init__(why)
        self.status = status or 1


class QuotaReached(Refused):
    pass


class UsageUnread(Exception):
    """A live `agy -p /usage` gave no weekly reading; the message says which failure it was.
    Raised by the usage reader (`implement/gemini-usage-gate.py`)."""


NOT_LOGGED_IN = "agy not logged in: no refresh token in ~/.gemini/antigravity-cli/antigravity-oauth-token"


def login_problem() -> str | None:
    """None when the real HOME's token file holds a non-empty `token.refresh_token`, else
    NOT_LOGGED_IN. A missing, unreadable or wrong-shaped file is a problem, never a login."""
    try:
        data = json.loads((Path.home() / TOKEN).read_text())
        token = data["token"]["refresh_token"]
    except (OSError, ValueError, KeyError, TypeError):
        return NOT_LOGGED_IN
    return None if isinstance(token, str) and token.strip() else NOT_LOGGED_IN


@contextlib.contextmanager
def launch_env(env: dict[str, str] | None = None):
    """The environment for one `agy` launch: `env` (default: this process's) less every `HERDR_*`
    variable, with PATH led by a temporary directory of browser-opener stubs that exit 1.
    herdr's `agy` hook reports the conversation for the pane `HERDR_PANE_ID` names, so an
    inherited one would claim the caller's own pane (#2354). Raises Refused without a login,
    before anything is made (status 127: `agy` was not started); the directory is removed on exit."""
    problem = login_problem()
    if problem:
        raise Refused(problem, 127)
    env = os.environ if env is None else env
    env = {k: v for k, v in env.items() if not k.startswith("HERDR_")}
    with tempfile.TemporaryDirectory(prefix="agy-stubs-") as stubs:
        for name in BROWSER_OPENERS:
            stub = Path(stubs) / name
            stub.write_text("#!/bin/sh\nexit 1\n")
            stub.chmod(0o755)
        env["PATH"] = os.pathsep.join(filter(None, [stubs, env.get("PATH")]))
        yield env


# Our name for each token figure, and `agy`'s.
TOKEN_FIELDS = {
    "uncached_input": "input_tokens",
    "cached_input": "cache_read_tokens",
    "output": "output_tokens",
    "thinking": "thinking_tokens",
    "total": "total_tokens",
}
UNKNOWN = "unknown"
# Steps that are no model call, so owe no `usage`.
NO_MODEL = ("user_input", "tool")


def _turn(steps: list[dict]) -> dict:
    owing = [
        s
        for s in steps
        if s.get("usage") is not None or s.get("step_type") not in NO_MODEL
    ]
    turn = {}
    for name, field in TOKEN_FIELDS.items():
        values = [
            s["usage"].get(field)
            if s.get("state") == "DONE" and isinstance(s.get("usage"), dict)
            else None
            for s in owing
        ]
        known = values and all(type(v) is int for v in values)
        turn[name] = sum(values) if known else UNKNOWN
    return turn


def turn_tokens(events: list[tuple[str, dict]], count: int) -> list[dict]:
    """The tokens of each of `count` messages, from the session's (event, payload) pairs."""
    turns, steps = [], {}
    for event, payload in events:
        if event == "step_update":
            # The latest state of a step; one naming no index never replaces another.
            index = payload.get("step_index")
            steps[object() if index is None else str(index)] = payload
        else:
            turns.append(_turn(list(steps.values())))
            steps = {}
    return turns + [_turn([]) for _ in range(count - len(turns))]


def totals(turns: list[dict]) -> dict:
    """The session's tokens: a figure any turn lacks, or of no turns at all, is `unknown`."""
    out = {}
    for name in TOKEN_FIELDS:
        values = [t[name] for t in turns]
        known = values and UNKNOWN not in values
        out[name] = sum(values) if known else UNKNOWN
    return out


def token_table(turns: list[dict]) -> str:
    """A Markdown table of `turns` and their total."""
    names = [n for n in TOKEN_FIELDS if n != "total"]
    rows = [["message", *(n.replace("_", " ") for n in names)]]
    rows.append(["---"] * len(rows[0]))
    rows += [[k, *(t[n] for n in names)] for k, t in enumerate(turns, 1)]
    total = totals(turns)
    rows.append(["total", *(total[n] for n in names)])
    return "\n".join("| " + " | ".join(map(str, r)) + " |" for r in rows)


def split_text(text: str, limit: int) -> list[str]:
    """`text` in pieces of at most `limit` bytes, cut between lines where one fits."""
    pieces, current, size = [], [], 0
    for line in text.splitlines(keepends=True):
        while line:
            n = len(line.encode())
            if size + n <= limit:
                current.append(line)
                size += n
                break
            if current:
                pieces.append("".join(current))
                current, size = [], 0
                continue
            cut = line.encode()[:limit].decode(errors="ignore")  # one oversized line
            pieces.append(cut)
            line = line[len(cut) :]
    return [*pieces, "".join(current)] if current else pieces


def messages(
    parts: list[str], first: Callable[[int], str], more: str, final: str
) -> tuple[list[str], list[str]]:
    """The session's messages and the sentinel ending each one's part. `first(total)` opens the
    first message; every message but the last ends with `more`, the last with `final`. Refused
    when a message is over MAX_MESSAGE_BYTES or the session over MAX_TOTAL_BYTES."""
    total = len(parts)
    sentinels = [
        f"CHUNK-{k:02}-OF-{total:02}-{secrets.token_hex(4)}"
        for k in range(1, total + 1)
    ]
    sent = []
    for k, (part, sentinel) in enumerate(zip(parts, sentinels, strict=True), 1):
        head = first(total) if k == 1 else ""
        tail = final if k == total else more
        body = part.removesuffix("\n")
        sent.append(
            f"{head}\n\nPART {k} OF {total}\n\n{body}\n{sentinel}\n\n{tail}".strip()
        )
    over = [k for k, m in enumerate(sent, 1) if len(m.encode()) > MAX_MESSAGE_BYTES]
    if over:
        raise Refused(f"message {over[0]} is over the {MAX_MESSAGE_BYTES}-byte limit")
    size = sum(len(m.encode()) for m in sent)
    if size > MAX_TOTAL_BYTES:
        raise Refused(
            f"the session is {size} bytes, over the {MAX_TOTAL_BYTES}-byte limit: "
            "1,790,497 bytes compacted on 2026-12-05, and no run has shown this limit fits"
        )
    return sent, sentinels


def run(
    sent: list[str],
    cwd: str,
    timeout: int,
    extra: list[str] = (),
    turns: list[dict] | None = None,
    budget: Budget | None = None,
    settings: dict | None = None,
) -> list[dict]:
    """The result events of one `agy` session over `sent` in `cwd`, one successful per message,
    the last with a non-empty response. `extra` adds flags (the pass's `--json-schema`).
    `settings` is this session's own `--settings` (a walk's `agy_walk.walk_settings`). `turns`
    is filled with each message's tokens; `budget` bounds the weekly spend (`agy_budget`)."""
    turns = [] if turns is None else turns
    turns[:] = turn_tokens([], len(sent))
    argv = [
        "agy",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        *extra,
        "--model", MODEL,
        "--mode", "accept-edits",
        "--disable-slash-commands",
        "--print-timeout", f"{timeout}s",
    ]  # fmt: skip
    if settings is not None:
        argv += ["--settings", json.dumps(settings)]
    lines = "".join(
        json.dumps({"event": "user", "message": {"content": m}}) + "\n" for m in sent
    )
    # The stubs stay until `agy` and everything it started is gone.
    with launch_env({**shellcmd.scrubbed_env(), "PWD": cwd}) as env:
        # Files, not pipes: a child of `agy` holding a pipe would outlive the timeout.
        with (
            tempfile.TemporaryFile("w+") as stdin,
            tempfile.TemporaryFile("w+", errors="replace") as stdout,
            tempfile.TemporaryFile("w+", errors="replace") as stderr,
        ):
            stdin.write(lines)
            stdin.seek(0)
            started = time.monotonic()
            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=cwd,
                    env=env,
                    stdin=stdin,
                    stdout=stdout,
                    stderr=stderr,
                    start_new_session=True,
                )
            except OSError as e:
                raise Refused(f"cannot run `agy`: {e}", 127) from None
            done = threading.Event()
            watcher = None
            # A thread, so a slow reading delays neither the timeout nor `elapsed`.
            if budget:
                watcher = threading.Thread(
                    target=budget.watch, args=(proc.pid, done, timeout, started)
                )
            hung = False
            try:
                if watcher:
                    watcher.start()
                proc.wait(timeout=timeout + 30)
            except subprocess.TimeoutExpired:
                hung = True
            finally:
                elapsed = time.monotonic() - started
                done.set()
                with contextlib.suppress(OSError):  # whatever it started goes with it
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                if watcher and watcher.is_alive():
                    watcher.join()
            stdout.seek(0)
            stderr.seek(0)
            events = []
            for line in stdout.read().splitlines():
                with contextlib.suppress(ValueError, KeyError, TypeError):
                    event = json.loads(line)
                    if event["event"] in ("step_update", "result"):
                        events.append((event["event"], dict(event[event["event"]])))
            said = stderr.read().strip()[-2000:]
        turns[:] = turn_tokens(events, len(sent))
        results = [payload for event, payload in events if event == "result"]
        if budget and budget.breach:
            raise budget.breach
        if hung:
            raise Refused(f"`agy` did not finish in {timeout + 30}s", 124)
        errors = "; ".join(str(r["error"]) for r in results if r.get("error"))
        detail = " ".join((errors or said or "no message").split())
        failed = proc.returncode != 0 or any(
            r.get("status") != "SUCCESS" for r in results
        )
        if failed and QUOTA.search(f"{errors}\n{said}"):
            raise QuotaReached(detail)
        if elapsed >= timeout:
            raise Refused(
                f"`agy` ran into its {timeout}s print timeout: the answer is missing or cut off",
                124,
            )
        if proc.returncode != 0:
            raise Refused(f"`agy` exited {proc.returncode}: {detail}", proc.returncode)
        if not results:
            raise Refused(f"`agy` printed no result event: {detail}")
        if failed or len(results) != len(sent):
            raise Refused(
                f"`agy` answered {len(results)} of {len(sent)} messages successfully: {detail}"
            )
        if not str(results[-1].get("response") or "").strip():
            raise Refused("`agy` returned an empty answer")
        if budget:
            budget.settle()
        return results
