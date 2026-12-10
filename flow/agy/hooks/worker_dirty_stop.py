#!/usr/bin/env python3
"""Stop hook: prevent a worker checkout from stopping with uncommitted work.

Mirrors `flow/claude/hooks/worker-dirty-stop.sh` (#1907) for Antigravity CLI:
- Triggers only on normal turn completion (`terminationReason == "NO_TOOL_CALL"`).
- Triggers in a linked git worktree (worker checkout), or when the user's own
  message, `lastUserInput` or one in the transcript, opens with an
  `/implement` or `/implement-spec` brief carrying `--controller "<name>"`.
- Respects `continuationActive` so a Stop hook never loops infinitely; logs
  second-pass dirty stops and hook faults to `~/.gemini/worker-dirty-stop.log`.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

GATE = Path(__file__).resolve().parents[3] / "implement" / "pre-report-gate.sh"
# The brief `flow/claude/hooks/worker-alert-lib.sh` reads, in `agy`'s wrapper.
# `[^<]` keeps `--controller` inside the request, not in what follows it.
WORKER_BRIEF_RE = re.compile(
    r"^\s*(?:<USER_REQUEST>\s*)?/implement(?:-spec)?\s+[0-9]+\b"
    r'[^<]*--controller "[^"<]+"'
)


def _log(kind: str, detail: str) -> None:
    log_file = Path.home() / ".gemini" / "worker-dirty-stop.log"
    with contextlib.suppress(OSError):
        log_file.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp}\t{kind}\t{detail}\n")


def _warn(kind: str, detail: str) -> None:
    sys.stderr.write(f"worker_dirty_stop: {kind}: {detail}\n")
    _log(kind, detail)


def _is_linked_worktree(cwd: Path) -> bool:
    try:
        res = subprocess.run(
            [
                "git",
                "-C",
                str(cwd),
                "rev-parse",
                "--path-format=absolute",
                "--git-dir",
                "--git-common-dir",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        detail = f"{cwd}: {exc}"
        sys.stderr.write(f"worker_dirty_stop: git worktree probe failed ({detail})\n")
        _log("git-probe-error", detail)
        return False
    if res.returncode != 0:
        err = res.stderr.strip()
        if err and "not a git repository" not in err.lower():
            sys.stderr.write(
                f"worker_dirty_stop: git probe exit {res.returncode}: {err}\n"
            )
            _log("git-probe-error", f"{cwd}: exit {res.returncode}: {err}")
        return False
    lines = res.stdout.splitlines()
    if len(lines) < 2:
        return False
    return lines[0].strip() != lines[1].strip()


def _is_brief(text: object) -> bool:
    return isinstance(text, str) and WORKER_BRIEF_RE.match(text) is not None


def _has_worker_prompt(event: dict) -> bool:
    """True when the user's own message is a worker brief.

    Only what the user typed counts. Tool output, file text and system
    messages in the transcript can all quote a brief (#2392).
    """
    if _is_brief(event.get("lastUserInput")):
        return True
    transcript = event.get("transcriptPath")
    if not isinstance(transcript, str) or not transcript:
        return False
    try:
        with Path(transcript).open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    step = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (
                    isinstance(step, dict)
                    and step.get("source") == "USER_EXPLICIT"
                    and step.get("type") == "USER_INPUT"
                    and _is_brief(step.get("content"))
                ):
                    return True
    except (OSError, ValueError) as exc:
        _warn("transcript-unreadable", f"{transcript}: {exc}")
    return False


def evaluate(event: dict, *, gate: Path = GATE) -> dict:
    reason = event.get("terminationReason")
    if reason and reason != "NO_TOOL_CALL":
        return {}
    if not reason:
        _warn("no-termination-reason", "checking the tree as for a normal stop")

    prompt_worker = _has_worker_prompt(event)
    active = bool(event.get("continuationActive"))

    cwd_raw = event.get("cwd")
    cwd: Path | None = None
    cwd_err: str | None = None
    if not isinstance(cwd_raw, str) or not cwd_raw:
        cwd_err = "missing cwd"
    else:
        try:
            candidate = Path(cwd_raw)
            if candidate.is_dir():
                cwd = candidate
            else:
                cwd_err = f"cwd does not exist ({cwd_raw!r})"
        except (OSError, ValueError) as exc:
            cwd_err = f"unreadable cwd ({exc})"

    if cwd is None:
        if prompt_worker:
            if active:
                _log("cwd-missing", cwd_err or "unknown")
                return {}
            return {
                "decision": "continue",
                "reason": (
                    f"worker-dirty-stop: cannot check tree ({cwd_err}); "
                    "verify git status before stopping."
                ),
            }
        return {}

    if not (prompt_worker or _is_linked_worktree(cwd)):
        return {}

    if not gate.is_file():
        if active:
            _log("gate-missing", str(gate))
            return {}
        return {
            "decision": "continue",
            "reason": (
                f"worker-dirty-stop: cannot find {gate}, so the tree could not "
                "be checked; commit your work and report."
            ),
        }

    try:
        res = subprocess.run(
            ["bash", str(gate), "HEAD"],
            cwd=str(cwd),
            env={**os.environ, "PRE_REPORT_TREE_ONLY": "1"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        if active:
            _log("gate-error", f"{cwd}: {exc}")
            return {}
        return {
            "decision": "continue",
            "reason": (
                f"worker-dirty-stop: tree check failed to run ({exc}); "
                "verify git status before stopping."
            ),
        }

    if res.returncode == 0:
        return {}

    out = (res.stdout + "\n" + res.stderr).strip()
    if active:
        first_line = out.splitlines()[0] if out else f"exit {res.returncode}"
        _log("passed-dirty", f"{cwd}: stop already continued once; {first_line}")
        return {}

    if res.returncode == 1:
        return {
            "decision": "continue",
            "reason": (
                "You are stopping with uncommitted work. Commit it (a WIP commit "
                "is fine); delete only what you created and no longer need, and "
                "ask before deleting anything else. If you already sent your "
                f"report, send a corrected one naming the new sha. {out}"
            ).strip(),
        }
    return {
        "decision": "continue",
        "reason": (
            f"worker-dirty-stop: the tree check could not run "
            f"(exit {res.returncode}): {out}"
        ),
    }


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        _warn("empty-stdin", "no Stop event to check; allowing the stop")
        sys.stdout.write("{}\n")
        return 0
    try:
        event = json.loads(raw)
    except json.JSONDecodeError as exc:
        detail = f"invalid stdin JSON ({exc})"
        sys.stderr.write(f"worker_dirty_stop: {detail}\n")
        _log("invalid-json", detail)
        sys.stdout.write("{}\n")
        return 0
    if not isinstance(event, dict):
        detail = "stdin JSON was not an object"
        sys.stderr.write(f"worker_dirty_stop: {detail}\n")
        _log("invalid-json", detail)
        event = {}
    sys.stdout.write(json.dumps(evaluate(event)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
