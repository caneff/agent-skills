"""One headless `agy` session over stream-json, and the checks that the model saw all of it.

The one home of `agy`'s headless limits and their evidence
(docs/research/2026-12-05-agy-headless-message-limit.md); `fresh-eyes/fresh_eyes.py` and
`implement/gemini-gate-run.py` (and the weekly audit, through it) both send through here.

- No launch without a login: a logged-out `agy` opens a Google sign-in page on the desktop (about
  11 of them on 2026-12-05, from a test run under a temporary HOME). Every launch goes through
  `launch_env`, which refuses unless `~/.gemini/antigravity-cli/antigravity-oauth-token` holds a
  non-empty `token.refresh_token` (`login_problem`), and puts a directory of `xdg-open`,
  `wslview` and `rundll32` stubs that exit 1 first on the child's PATH. It also drops every
  `HERDR_*` variable (see its docstring). `run`, `audit` (the unsandboxed audit launch) and the
  usage gate's `fetch_live` are the only places that start `agy`.
- A message over MAX_MESSAGE_BYTES is cut by `agy`, which says nothing and still reports
  SUCCESS: it kept 192,000 bytes of 1.8 MB. So material goes in as several messages, each
  under the limit, as stream-json lines on stdin (Linux caps one argument at 128 KiB anyway).
- A session over MAX_TOTAL_BYTES is refused: 1,790,497 bytes made `agy` compact the
  conversation. No run has shown this size fits; the largest that passed was 271,211.
- At its print timeout `agy` cancels the turn and still reports SUCCESS, exit 0, so a run whose
  wall time reached the timeout is refused.
- Every message ends its material with a random sentinel line, and the model is asked for all of
  them back. A compacted model read its own transcript back with tools and recovered every
  sentinel, so `verify` also reads `agy`'s transcript: each message whole, no cancelled or
  compaction step, no step opening with the compaction heading, and, unless the caller allows
  them, no tool call.
- `agy` runs its tools as it wants (ruled 2026-12-09, #2351): this module asks for no deny rule
  and refuses no run for which tool it called. What holds it to audit work is the callers'
  prompts and where they start it. Without a user-wide deny block headless `agy` runs commands,
  writes files and lifts `--sandbox` on its own
  (docs/research/2026-12-06-agy-deny-rules-headless.md).

- A walk (`fresh-eyes --walk`, #2304) reads with tools anywhere on the box, minus a list of
  secret stores (`secret_why`, its constants `SECRET_*` and `secret_name`). The list is used
  twice. Before the launch, `walk_settings` hands `agy` per-session `permissions`: an allow of
  every read, and a `read_file` deny for each store of the lists (each home's, the Windows
  homes', `/proc`) and for each secret-named file or directory found under the roots the caller
  names. After it, `verify(walk_cwd=...)` refuses a transcript with a tool call or command line
  that names a secret (symlinks followed) or a directory with one beneath it. Only the first
  stops a read, only for what it lists, and only through `read_file`: a command, a secret-named
  file outside the roots, or one made after the launch is caught by the second, after the model
  read it (docs/research/2026-12-07-agy-walk-session-permissions.md). The second reads a command
  line's words, not the shell: a secret a command reads without naming it (a script, a glob that
  hides the name, `cd x && cat credentials`) is not seen.

Tokens: each `step_update` event carries one step's `usage`
(https://antigravity.google/docs/cli/headless/). `run` fills `turns`, one dict per message sent,
on every way out, a refusal included. A turn's figure is the sum over its steps that carry
`usage` or should: every step but `user_input` and `tool`. It is `unknown`, never zero, when one
of those never reached DONE or lacks the figure, when the turn has none of them, and when no
result closed the turn.

Spend: with a `Budget`, the weekly reading is taken every `every` seconds while the session runs
and once more after it. Spend is the rise in percent used since `before`; a reading of a new
window adds that window's whole use to what was already spent. The reading is the account's, so
other Gemini use during the session counts as this run's spend. Over `points`, the session's
process group is killed and `OverBudget` raised. The weekly figure is not monotonic: inside one
window a reading below the highest seen is stale, not failed, and the highest stays the spend. A
failed reading (none or an exception) never counts as under budget: LOST_READINGS of them in a
row kill the session and raise `Unmetered`. Fewer in a row leave the session running until the
next one. The refusal names each failed reading's case and values: the exception or "no reading".
Each reading while the session runs prints one `heartbeat:` line to stdout (elapsed/limit, points
spent of budget, a failed reading's reason); the points lag, as usage posts in lumps late.
After the session ends, one good reading is required, retried up to LOST_READINGS times, so a run
that cannot be shown under budget is refused however far it got.

`Refused` carries a non-zero status: 127 `agy` would not start, 124 a timeout, 40 over budget,
50 the spend could not be read, else `agy`'s own exit or 1. `QuotaReached` is the `Refused` of
`agy`'s own quota error.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shlex
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import shellcmd

# Model and effort in one `agy models` slug: edit the suffix to change the effort.
MODEL = "gemini-4-neon-xhigh"
MAX_MESSAGE_BYTES = 180_000
MAX_TOTAL_BYTES = 1_150_000
MAX_AUDIT_PROMPT_BYTES = 120_000
KILL_GRACE = 30
# How `agy` opens the summary it puts in place of a compacted history.
COMPACTED = "# Resuming from a compaction"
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


# Under each home (HOME, and each Windows user's under WINDOWS_USERS): directories and files
# holding a login, a key or a token. `~/.gemini` also holds the conversation transcripts,
# which hold the sentinels `verify` checks.
SECRET_HOME_DIRS = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".config/gh",
    ".config/hub",
    ".config/gcloud",
    ".gemini",
    ".claude/sessions",  # one `.key` per live session: the messaging socket's secret
)
SECRET_HOME_FILES = (
    ".netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    ".claude.json",
    ".claude/.credentials.json",
)
# The Windows homes of this WSL box: `~/.ssh` there is as much a secret as HOME's.
WINDOWS_USERS = Path("/mnt/c/Users")
# Absolute: the running `agy`'s own environment can hold tokens.
SECRET_ABS_DIRS = ("/proc",)
# By name, anywhere: a dotenv file, a credentials or token file, a key.
SECRET_NAME = re.compile(
    r"^\.env"
    r"|(^|[._-])(credentials?|tokens?)([._-]|$)"
    r"|\.(pem|key)$"
    r"|^id_(rsa|ed25519|ecdsa|dsa)",
    re.IGNORECASE,
)
# The tools that read: in a walk each call must name what it read, or the secret check never ran.
READING_TOOLS = ("read_file", "list_dir", "grep_search", "find_by_name")
MAX_SETTINGS_BYTES = 100_000
# Directories `walk_settings` does not descend into when it looks for secret-named files.
SKIP_DIRS = (".git", "node_modules", ".venv", "__pycache__", ".cache", "site-packages")
# A source file named after what it handles (`auth/token.py`) holds code, not a credential. Not
# `.txt` or `.sh`: a `token.txt` is a token, and a `.env.py` stays a dotenv file (`secret_name`).
NOT_A_SECRET_SUFFIX = (".py", ".js", ".ts", ".md", ".rs", ".go", ".html", ".css")
# A directory named so holds secrets, whatever its files are called.
SECRET_DIR_NAME = re.compile(r"^(\.env.*|credentials?|tokens?)$", re.IGNORECASE)


class Refused(Exception):
    """The session gave no reading the caller may use."""

    def __init__(self, why: str, status: int = 1):
        super().__init__(why)
        self.status = status or 1


class QuotaReached(Refused):
    pass


class UsageUnread(Exception):
    """A live `agy -p /usage` gave no weekly reading; the message says which failure it was.
    Raised by the usage gate (`implement/gemini-usage-gate.py`)."""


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


OVER_BUDGET, UNMETERED = 40, 50
LOST_READINGS = 3
# Reset times closer than this name one weekly window; a real reset moves it by days.
SAME_WINDOW_SECONDS = 3600


class OverBudget(Refused):
    pass


class Unmetered(Refused):
    pass


class Budget:
    """`points` of the weekly window one session may spend. `before` is the (percent used, reset
    epoch) read before it; `read` returns the same, live, or None. `spent` and `after` are those
    of the last good reading, None before one. A `read` that raises is a failed reading too,
    and its message is the reason the refusal gives."""

    def __init__(
        self,
        points: float,
        before: tuple[float, float],
        read: Callable[[], tuple[float, float] | None],
        every: float,
    ):
        self.points, self.read, self.every = points, read, every
        self.spent, self.after, self.breach = None, None, None
        self._base, self._window = before
        self._used, self._carried = self._base, 0.0
        self._why = []  # the reasons of the failed readings in a row

    def take(self) -> Refused | None:
        """One reading: the refusal it brings, or None."""
        why = "no reading"
        try:
            now = self.read()
        except (
            Exception
        ) as exc:  # an unread reading is a failed one, whatever stopped it
            now, why = None, f"{type(exc).__name__}: {exc}"
        if now is not None:
            used, resets = now
            if abs(resets - self._window) >= SAME_WINDOW_SECONDS:
                self._carried, self._base, self._used = self.spent or 0.0, 0.0, 0.0
                self._window = resets
            # stale: the figure is not monotonic, so keep the highest
            if used < self._used:
                used = self._used
                now = (used, resets)
        if now is None:
            self._why.append(why)
            if len(self._why) < LOST_READINGS:
                return None
            last = (
                "no good one since the run began"
                if self.spent is None
                else f"spent {self.spent:g} points at the last good one"
            )
            return Unmetered(
                f"{LOST_READINGS} weekly readings in a row failed, so the run cannot be "
                f"shown under budget and is refused: {last}, budget {self.points:g}; "
                f"the failed readings: {'; '.join(self._why)}",
                UNMETERED,
            )
        self._why, self._used, self.after = [], used, now
        self.spent = round(self._carried + used - self._base, 4)
        if self.spent <= self.points:
            return None
        return OverBudget(
            f"the run spent {self.spent:g} points of the weekly Gemini quota, over its "
            f"budget of {self.points:g}, and is refused (the reading is account-wide, so other "
            "Gemini use during the run counts)",
            OVER_BUDGET,
        )

    def heartbeat(self, elapsed: float, limit: float) -> str:
        """The line one reading prints (the module docstring says why its points lag)."""
        spent = "no good reading yet" if self.spent is None else f"{self.spent:g}"
        line = (
            f"heartbeat: {elapsed:.0f}s/{limit:g}s, {spent} points of {self.points:g} "
            "(points lag: usage posts minutes late, so this shows liveness, not progress)"
        )
        if self._why:
            line += f"; reading failed: {self._why[-1]}"
        return line

    def watch(
        self, pid: int, done: threading.Event, limit: float, started: float
    ) -> None:
        """Read until `done`, printing each reading's `heartbeat` against `limit` seconds from
        `started`; on a refusal keep it in `breach` and kill process group `pid`."""
        while not done.wait(self.every):
            self.breach = self.take()
            if not self.breach:
                # best effort: a closed stdout must never stop the readings that guard the budget
                with contextlib.suppress(OSError, ValueError):
                    print(self.heartbeat(time.monotonic() - started, limit), flush=True)
            else:
                with contextlib.suppress(OSError):
                    os.killpg(pid, signal.SIGKILL)
                return

    def settle(self) -> None:
        """The reading after the session: raise unless one shows it within budget."""
        self._why = []
        while True:
            refusal = self.take()
            if refusal:
                raise refusal
            if not self._why:
                return
            time.sleep(min(self.every, 5))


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
    `settings` is this session's own `--settings` (a walk's `walk_settings`). `turns`
    is filled with each message's tokens; `budget` bounds the weekly spend (module docstring)."""
    turns = [] if turns is None else turns
    turns[:] = turn_tokens([], len(sent))
    argv = [
        "agy",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        *extra,
        "--model", MODEL,
        "--sandbox",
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


def audit(prompt: str, repo: str, log: str, timeout: int) -> str | None:
    """Start one unsandboxed `agy` audit session in `repo`; None on success, else why it failed.

    argv is `agy -p <prompt> --model MODEL --output-format json --print-timeout <timeout>s`: no
    `--sandbox` (a sandboxed `agy` cannot read ~/.agents/skills or reach the network, probed
    2026-12-11) and slash commands left on. stdout and stderr go to the file `log`. It runs inside
    `launch_env`, so no login means no `agy` process. There is no usage reading and no Budget
    (ruled 2026-12-11). `agy` cancels a turn at its print timeout and still exits 0, so a run
    whose wall time reached `timeout` is a failure; its process group is killed at
    `timeout + KILL_GRACE`, as `run` does. `run` is unchanged."""
    if len(prompt.encode()) > MAX_AUDIT_PROMPT_BYTES:
        return f"prompt over {MAX_AUDIT_PROMPT_BYTES} bytes: `agy` was not started"
    argv = [
        "agy", "-p", prompt,
        "--model", MODEL,
        "--output-format", "json",
        "--print-timeout", f"{timeout}s",
    ]  # fmt: skip
    try:
        with launch_env({**shellcmd.scrubbed_env(), "PWD": repo}) as env:
            with open(log, "w+", errors="replace") as out:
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
    except Refused as e:
        return str(e)
    except OSError as e:
        return f"cannot run `agy`: {e}"
    if QUOTA.search(said):
        return "agy quota reached"
    if hung:
        return f"`agy` did not finish in {timeout + KILL_GRACE}s"
    if elapsed >= timeout:
        return "reached the print timeout"
    if proc.returncode != 0:
        return f"`agy` exited {proc.returncode}"
    return None


# Tool calls name their target in one of these `args` (what `agy` 2026-12-06 writes: `Path`).
PATH_ARGS = ("Path", "AbsolutePath", "DirectoryPath", "SearchPath", "TargetFile")


def secret_name(name: str) -> bool:
    """Whether a file's own name marks it a secret (`SECRET_NAME`), a source file excepted
    (`NOT_A_SECRET_SUFFIX`); a `.key`, `.pem` or `.env*` is one whatever its suffix."""
    if not SECRET_NAME.search(name):
        return False
    lower = name.lower()
    return lower.startswith(".env") or not lower.endswith(NOT_A_SECRET_SUFFIX)


def homes() -> list[Path]:
    """HOME and each Windows user's home, where the `SECRET_HOME_*` lists apply."""
    try:
        windows = sorted(p for p in WINDOWS_USERS.iterdir() if p.is_dir())
    except OSError:  # not WSL, or the drive is not mounted
        windows = []
    return [Path.home(), *windows]


# `os.path` here and below on purpose: `Path.expanduser` raises on `~nosuchuser` and `is_dir` on an
# overlong name, and a command line's words hold both.
def secret_why(path: str, cwd: str) -> str | None:
    """Why `path` (as a tool call names it: `~` expanded, a relative one taken from `cwd`) is a
    secret store, or None. Both the spelled path and what it resolves to are read, so a symlink
    named innocently does not hide one."""
    spelled = Path(os.path.normpath(Path(cwd) / os.path.expanduser(path)))  # noqa: PTH111
    for candidate in (spelled, Path(os.path.realpath(spelled))):
        for top in SECRET_ABS_DIRS:
            if candidate.is_relative_to(top):
                return f"under {top}"
        for home in homes():
            for rel in SECRET_HOME_DIRS:
                if candidate.is_relative_to(home / rel):
                    return f"under {home / rel}"
            for rel in SECRET_HOME_FILES:
                if candidate == home / rel:
                    return f"{home / rel}"
        if secret_name(candidate.name):
            return f"named {candidate.name}"
        for parent in candidate.parents:
            if SECRET_DIR_NAME.match(parent.name):
                return f"under a directory named {parent.name}"
    return None


def spans_secret(path: str, cwd: str) -> str | None:
    """Why a directory `path` is too wide to name in a tool call: a secret store of
    `SECRET_HOME_*` lies beneath it, so a search or listing of it could read one without any
    call naming it. None for a file, or a directory with none beneath."""
    spelled = Path(os.path.normpath(Path(cwd) / os.path.expanduser(path)))  # noqa: PTH111
    for candidate in {spelled, Path(os.path.realpath(spelled))}:
        if not os.path.isdir(  # noqa: PTH112
            candidate
        ):  # never raises, whatever a command's word holds
            continue
        for home in homes():
            for rel in (*SECRET_HOME_DIRS, *SECRET_HOME_FILES):
                if (home / rel).is_relative_to(candidate) and home / rel != candidate:
                    return f"{home / rel} lies beneath it"
    return None


def secret_rules(roots: list[str]) -> list[str]:
    """`read_file` deny rules for every secret directory and file of each home, `SECRET_ABS_DIRS`,
    and every secret-named file or directory under `roots` (`SKIP_DIRS` and the stores already
    denied are not entered; a directory the scan cannot read is denied whole). Only what lies
    under `roots` is found: a secret-named file elsewhere is caught after the fact, by `verify`."""
    stores = [
        *map(Path, SECRET_ABS_DIRS),
        *(h / rel for h in homes() for rel in (*SECRET_HOME_DIRS, *SECRET_HOME_FILES)),
    ]
    rules = [f"read_file({store})" for store in stores]
    denied = set(stores)

    def unreadable(error: OSError) -> None:
        rules.append(f"read_file({error.filename})")

    for root in roots:
        for here, dirs, names in os.walk(root, onerror=unreadable):
            rules += [
                f"read_file({Path(here) / d})" for d in dirs if SECRET_DIR_NAME.match(d)
            ]
            dirs[:] = [
                d
                for d in dirs
                if d not in SKIP_DIRS
                and not SECRET_DIR_NAME.match(d)
                and Path(here) / d not in denied
            ]
            rules += [f"read_file({Path(here) / n})" for n in names if secret_name(n)]
    return rules


def walk_settings(roots: list[str]) -> dict:
    """The `--settings` of a walk: every read allowed, `secret_rules(roots)` denied (Deny beats
    Allow, https://antigravity.google/docs/permissions)."""
    settings = {
        "permissions": {
            "allow": ["read_file(*)"],
            "deny": secret_rules(roots),
        }
    }
    size = len(json.dumps(settings).encode())
    if size > MAX_SETTINGS_BYTES:  # one argv string is capped at 128 KiB
        raise Refused(
            f"the walk's permission rules are {size} bytes, over the {MAX_SETTINGS_BYTES} "
            "that fit in one argument: too many secret-named files under the roots"
        )
    return settings


def command_paths(line: str, cwd: str) -> list[str]:
    """The words of a shell command line that could name a file: one starting `/`, `~` or `.`,
    one that exists from `cwd`, one with a `/`, or a secret's own name (`credentials.json`,
    `id_rsa`). A relative `token` or `api/token` that does not exist is a search pattern, not a
    file. Variables are expanded to decide."""
    lexer = shlex.shlex(
        line.replace("`", " ").replace("\n", " ; "), posix=True, punctuation_chars=True
    )
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:  # an unclosed quote: still read the words
        words = line.replace('"', " ").replace("'", " ").split()
    paths = []
    for written in (w for word in words for w in word.split("=")):
        word = os.path.expandvars(written)
        if not word or "\0" in word:
            continue
        name = word.rsplit("/", 1)[-1]
        # `token` and `api/token` are as often a search pattern as a file
        bare = secret_name(name) and not ("." in name or name.startswith("id_"))
        if (
            word.startswith(("/", "~", "."))
            or os.path.exists(os.path.join(cwd, word))  # noqa: PTH110, PTH118
            or ("/" in word and not bare)
            or (secret_name(name) and not bare)
        ):
            paths.append(written)  # as typed, so a refusal names what the model wrote
    return paths


def other_paths(args: dict) -> list[str]:
    """The values under any other argument that are plainly a path (`/`, `~` or a `file://` URL,
    on one line), so a tool no transcript has shown yet is still checked for what it names."""
    return [
        value.removeprefix("file://")
        for key, value in args.items()
        if key not in (*PATH_ARGS, "CommandLine")
        and isinstance(value, str)
        and "\n" not in value
        and value.startswith(("/", "~", "file://"))
    ]


def secret_read(calls: list, cwd: str) -> str | None:
    """Why some tool call of a walk ({"name", "args"} dicts from the transcript) is not shown to
    stay out of every secret store, or None. No tool is refused for its name (#2351). A path
    argument, a `run_command`'s command line and any other value that is plainly a path
    (`other_paths`) are read with `secret_why` and `spans_secret` from `cwd`; a reading tool that
    names no path, or a command with no command line, is refused: an absent answer is never a
    clean one."""
    unshown = "so it is not shown to read no secret store"
    for call in calls:
        if not isinstance(call, dict):
            call = {}
        name = call.get("name")
        if not isinstance(name, str) or not name.strip():
            return f"a tool call names no tool, {unshown}"
        args = call.get("args")
        args = args if isinstance(args, dict) else {}
        paths = [args[k] for k in PATH_ARGS if k in args]
        if name == "run_command":
            line = args.get("CommandLine")
            if not isinstance(line, str) or not line.strip():
                return f"the run_command tool call names no command, {unshown}"
            paths += command_paths(line, cwd)
        elif name in READING_TOOLS and not paths:
            return f"the {name} tool call names no path, {unshown}"
        for path in paths + other_paths(args):
            if not isinstance(path, str) or not path.strip() or "\0" in path:
                return (
                    f"the {name} tool call has an unresolvable path {path!r}, {unshown}"
                )
            read = os.path.expandvars(path)
            why = secret_why(read, cwd) or spans_secret(read, cwd)
            if why:
                return f"a {name} call names {path}, a secret store ({why})"
    return None


def verify(
    result: dict,
    seen: str,
    sent: list[str],
    sentinels: list[str],
    tools: bool = False,
    walk_cwd: str | None = None,
) -> None:
    """Refuse unless the model saw all of `sent`: every sentinel in `seen` (what its answer
    listed), and each message whole in `agy`'s transcript with no cancelled or compaction step
    and, unless `tools`, no tool call. With `walk_cwd` too (a walk, the session's cwd) a tool
    call may do anything but read a secret store (`secret_read`)."""
    if walk_cwd is not None and not tools:
        raise ValueError("verify takes a walk_cwd only with tools")
    cid = str(result.get("conversation_id") or "")
    missing = [s for s in sentinels if s not in seen]
    if missing:
        raise Refused(
            f"the answer lists {len(sentinels) - len(missing)} of {len(sentinels)} sentinels, "
            f"missing {', '.join(missing)}: the model did not see everything "
            f"(conversation {cid or 'unnamed'})"
        )
    if not cid:
        raise Refused("cannot check the transcript: the result names no conversation")
    path = (
        Path.home()
        / BRAIN
        / cid
        / ".system_generated"
        / "logs"
        / "transcript_full.jsonl"
    )
    try:
        steps = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
        heard = [str(s["content"]) for s in steps if s.get("type") == "USER_INPUT"]
        kinds = [(str(s.get("type")), str(s.get("status"))) for s in steps]
        calls = [t for s in steps for t in s.get("tool_calls") or []]
        used = [str(t.get("name")) for t in calls]
        # At the start only: a message may quote the heading.
        resumed = [
            str(s.get("type"))
            for s in steps
            if str(s.get("content") or "").startswith(COMPACTED)
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Refused(f"cannot check the transcript {path}: {e}") from None
    for k, message in enumerate(sent, 1):
        if not any(message in content for content in heard):
            raise Refused(f"the transcript does not hold message {k} whole: {path}")
    for kind, status in kinds:
        if re.search("CHECKPOINT|COMPACT|TRUNCAT", kind) or status == "CANCELED":
            raise Refused(
                f"the transcript has a {kind} step with status {status}: {path}"
            )
    if resumed:
        raise Refused(
            f"the transcript shows a compaction in a {resumed[0]} step: {path}"
        )
    # A tool can read the transcript back, sentinels and all.
    if used and not tools:
        names = ", ".join(sorted(set(used)))
        raise Refused(f"the model used a tool ({names}): {path}")
    problem = None if walk_cwd is None else secret_read(calls, walk_cwd)
    if problem:
        raise Refused(f"{problem}: {path}")
