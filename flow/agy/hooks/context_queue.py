"""Text a Claude hook wants the model to read, held until `agy` asks for it.

`agy` puts nothing a `PreToolUse` or `PostToolUse` hook says on an allowed call
in front of the model; only a `PreInvocation` `injectSteps` does
(docs/research/agy-headless-cli-reference.md, section 10). So the adapter
queues here and `inject_context.py` drains before the next model call. The
queue is one file per conversation under its artifact directory.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _queue_file(event: dict) -> Path | None:
    home = event.get("artifactDirectoryPath")
    conversation = event.get("conversationId")
    if not (isinstance(home, str) and home and isinstance(conversation, str)):
        return None
    return Path(home) / "scratch" / f"claude-context-{conversation}.jsonl"


def queue(event: dict, text: str) -> None:
    """Hold `text` for this conversation's next model call. Never raises: a
    note that cannot be held is said on stderr."""
    path = _queue_file(event)
    try:
        if path is None:
            raise OSError("the payload lacks artifactDirectoryPath or conversationId")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(text) + "\n")
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"context_queue: lost a hook note ({exc}): {text}\n")


def drain(event: dict) -> list[str]:
    """Every held note, oldest first, leaving the queue empty. A line that is not a JSON
    string is said on stderr and dropped; the good notes around it are kept."""
    path = _queue_file(event)
    if path is None:
        return []
    taken = path.with_name(f"{path.stem}.{os.getpid()}.draining")
    try:
        path.rename(taken)
        lines = taken.read_text(encoding="utf-8").splitlines()
        taken.unlink()
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        taken.unlink(missing_ok=True)  # a per-process name would otherwise pile up
        sys.stderr.write(f"context_queue: unreadable queue {path} ({exc})\n")
        return []
    notes = []
    for line in lines:
        try:
            note = json.loads(line)
        except ValueError:
            note = None
        if isinstance(note, str):
            notes.append(note)
        else:
            sys.stderr.write(
                f"context_queue: dropped a line that is not a JSON string: {line[:200]}\n"
            )
    return notes
