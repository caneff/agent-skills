"""One headless `agy` session over stream-json, and the checks that the model saw all of it.

The one home of `agy`'s headless limits and their evidence
(docs/research/2026-12-05-agy-headless-message-limit.md); `fresh-eyes/fresh_eyes.py` and
`implement/gemini-gate-run.py` (and the weekly audit, through it) both send through here.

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

`Refused` carries a non-zero status: 127 `agy` would not start, 124 a timeout, else `agy`'s own
exit or 1. `QuotaReached` is the `Refused` of `agy`'s own quota error.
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
import time
from collections.abc import Callable
from pathlib import Path

import shellcmd

MODEL = "gemini-4-carbon-high"
MAX_MESSAGE_BYTES = 180_000
MAX_TOTAL_BYTES = 1_150_000
# How `agy` opens the summary it puts in place of a compacted history.
COMPACTED = "# Resuming from a compaction"
# Where `agy` keeps each conversation's own record of what reached the model.
BRAIN = Path(".gemini") / "antigravity-cli" / "brain"
# The quota errors `agy` words itself; "disk quota exceeded" is not one.
QUOTA = re.compile(
    r"(?<!disk )quota (?:reached|exceeded|exhausted)|RESOURCE_EXHAUSTED|exhausted your capacity",
    re.IGNORECASE,
)


class Refused(Exception):
    """The session gave no reading the caller may use."""

    def __init__(self, why: str, status: int = 1):
        super().__init__(why)
        self.status = status or 1


class QuotaReached(Refused):
    pass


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


def run(sent: list[str], cwd: str, timeout: int, extra: list[str] = ()) -> list[dict]:
    """The result events of one `agy` session over `sent` in `cwd`, one successful per message,
    the last with a non-empty response. `extra` adds flags (the pass's `--json-schema`)."""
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
    lines = "".join(
        json.dumps({"event": "user", "message": {"content": m}}) + "\n" for m in sent
    )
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
                env={**shellcmd.scrubbed_env(), "PWD": cwd},
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
        except OSError as e:
            raise Refused(f"cannot run `agy`: {e}", 127) from None
        try:
            proc.wait(timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            raise Refused(f"`agy` did not finish in {timeout + 30}s", 124) from None
        finally:
            with contextlib.suppress(OSError):  # whatever it started goes with it
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        elapsed = time.monotonic() - started
        stdout.seek(0)
        stderr.seek(0)
        results = []
        for line in stdout.read().splitlines():
            with contextlib.suppress(ValueError, KeyError, TypeError):
                event = json.loads(line)
                if event["event"] == "result":
                    results.append(dict(event["result"]))
        said = stderr.read().strip()[-2000:]
    errors = "; ".join(str(r["error"]) for r in results if r.get("error"))
    detail = " ".join((errors or said or "no message").split())
    failed = proc.returncode != 0 or any(r.get("status") != "SUCCESS" for r in results)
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
    return results


def verify(
    result: dict, seen: str, sent: list[str], sentinels: list[str], tools: bool = False
) -> None:
    """Refuse unless the model saw all of `sent`: every sentinel in `seen` (what its answer
    listed), and each message whole in `agy`'s transcript with no cancelled or compaction step
    and, unless `tools`, no tool call."""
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
        used = [str(t.get("name")) for s in steps for t in s.get("tool_calls") or []]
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
