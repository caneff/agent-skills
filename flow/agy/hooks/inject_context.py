#!/usr/bin/env python3
"""PreInvocation hook: hand the model what the Claude hooks said since the last
model call (`context_queue.py`)."""

from __future__ import annotations

import json
import sys

import context_queue


def main() -> int:
    try:
        event = json.loads(sys.stdin.read())
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"inject_context: unreadable hook stdin JSON ({exc})\n")
        event = None
    notes = context_queue.drain(event) if isinstance(event, dict) else []
    steps = [{"systemMessage": {"systemMessage": note}} for note in notes]
    sys.stdout.write(json.dumps({"injectSteps": steps} if steps else {}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
