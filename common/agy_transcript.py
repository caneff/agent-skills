"""What `agy`'s transcript says a session did: `verify`, and `tool_calls`, its one reader of
tool calls. The limits it checks against, and their evidence, are `agy_session.py`'s."""

import json
import re
from pathlib import Path

import agy_session
import agy_walk

COMPACTED = "# Resuming from a compaction"


def transcript_path(cid: str) -> Path:
    """Where agy keeps conversation `cid`'s transcript, one JSON step a line."""
    system = Path.home() / agy_session.BRAIN / cid / ".system_generated"
    return system / "logs" / "transcript_full.jsonl"


def read_steps(path: Path) -> list:
    """The steps of the transcript at `path`, one JSON object a line."""
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def tool_calls(steps: list) -> list:
    """Every tool call of a transcript's `steps`, or ValueError where they show the key was
    renamed, which is never read as no tool use: call records ({"name", "args"}) under another
    key, which a session cut off before any result still holds, or a tool's result (a `GENERIC`
    step; the 188 transcripts read on 2026-12-14 hold one only where a call was made) and no
    call."""
    for step in steps:
        for key, value in step.items():
            if (
                key != "tool_calls"
                and isinstance(value, list)
                and any(
                    isinstance(v, dict) and {"name", "args"} <= v.keys() for v in value
                )
            ):
                raise ValueError(f"it holds tool calls under {key!r}")
    calls = [t for s in steps for t in s.get("tool_calls") or []]
    if not calls and any(s.get("type") == "GENERIC" for s in steps):
        raise ValueError("it holds a tool result and no tool call")
    return calls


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
    call may do anything but read a secret store (`agy_walk.secret_read`)."""
    if walk_cwd is not None and not tools:
        raise ValueError("verify takes a walk_cwd only with tools")
    cid = str(result.get("conversation_id") or "")
    missing = [s for s in sentinels if s not in seen]
    if missing:
        raise agy_session.Refused(
            f"the answer lists {len(sentinels) - len(missing)} of {len(sentinels)} sentinels, "
            f"missing {', '.join(missing)}: the model did not see everything "
            f"(conversation {cid or 'unnamed'})"
        )
    if not cid:
        raise agy_session.Refused(
            "cannot check the transcript: the result names no conversation"
        )
    path = transcript_path(cid)
    try:
        steps = read_steps(path)
        heard = [str(s["content"]) for s in steps if s.get("type") == "USER_INPUT"]
        kinds = [(str(s.get("type")), str(s.get("status"))) for s in steps]
        # At the start only: a message may quote the heading.
        resumed = [
            str(s.get("type"))
            for s in steps
            if str(s.get("content") or "").startswith(COMPACTED)
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise agy_session.Refused(f"cannot check the transcript {path}: {e}") from None
    for k, message in enumerate(sent, 1):
        if not any(message in content for content in heard):
            raise agy_session.Refused(
                f"the transcript does not hold message {k} whole: {path}"
            )
    for kind, status in kinds:
        if re.search("CHECKPOINT|COMPACT|TRUNCAT", kind) or status == "CANCELED":
            raise agy_session.Refused(
                f"the transcript has a {kind} step with status {status}: {path}"
            )
    if resumed:
        raise agy_session.Refused(
            f"the transcript shows a compaction in a {resumed[0]} step: {path}"
        )
    try:
        calls = tool_calls(steps)
        used = [str(t.get("name")) for t in calls]
    except (ValueError, TypeError, AttributeError) as e:
        raise agy_session.Refused(f"cannot check the transcript {path}: {e}") from None
    # A tool can read the transcript back, sentinels and all.
    if used and not tools:
        names = ", ".join(sorted(set(used)))
        raise agy_session.Refused(f"the model used a tool ({names}): {path}")
    problem = None if walk_cwd is None else agy_walk.secret_read(calls, walk_cwd, cid)
    if problem:
        refused = agy_session.Refused(f"{problem}: {path}")
        # All the calls again: the first refusal says nothing of what a later call read.
        again = agy_walk.secret_read(calls, walk_cwd, cid, own_records=True)
        refused.keep_answer = again is None
        raise refused
