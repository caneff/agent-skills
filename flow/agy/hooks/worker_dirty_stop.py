#!/usr/bin/env python3
"""Stop hook: prevent a worker checkout from stopping with uncommitted work.

Mirrors `flow/claude/hooks/worker-dirty-stop.sh` (#1907) for Antigravity CLI:
- Triggers only on normal turn completion (`terminationReason == "NO_TOOL_CALL"`).
- Triggers only in a linked git worktree (worker checkout) or when `lastUserInput`
  opens with `/implement` or `/implement-spec`.
- Respects `continuationActive` so a Stop hook never loops infinitely; logs
  second-pass dirty stops to `~/.gemini/worker-dirty-stop.log`.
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
WORKER_PROMPT_RE = re.compile(r"^\s*/implement(?:-spec)?(?:\s|$)")


def _log_path() -> Path:
    return Path.home() / ".gemini" / "worker-dirty-stop.log"


def _log(kind: str, detail: str) -> None:
    log_file = _log_path()
    with contextlib.suppress(OSError):
        log_file.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp}\t{kind}\t{detail}\n")


def _is_linked_worktree(cwd: Path) -> bool:
    try:
        git_dir = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-dir"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        common_dir = subprocess.run(
            [
                "git",
                "-C",
                str(cwd),
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"worker_dirty_stop: git worktree probe failed ({exc})\n")
        return False
    if git_dir.returncode != 0 or common_dir.returncode != 0:
        return False
    return git_dir.stdout.strip() != common_dir.stdout.strip()


def _has_worker_prompt(event: dict) -> bool:
    last_input = event.get("lastUserInput")
    return isinstance(last_input, str) and bool(WORKER_PROMPT_RE.match(last_input))


def evaluate(event: dict, *, gate: Path = GATE) -> dict:
    reason = event.get("terminationReason")
    if reason and reason != "NO_TOOL_CALL":
        return {}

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
                f"ask before deleting anything else. {out}"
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
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"worker_dirty_stop: invalid stdin JSON ({exc})\n")
        sys.stdout.write("{}\n")
        return 0
    if not isinstance(event, dict):
        sys.stderr.write("worker_dirty_stop: stdin JSON was not an object\n")
        event = {}
    sys.stdout.write(json.dumps(evaluate(event)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
