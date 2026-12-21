"""Format the end-of-drain `Result` summary. The contract: `drain/CONTRACT.md`."""

import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_shell


def summary(result):
    """The result lines, `passed over:` for each ready ticket left, and the
    closing `ended:` line. It is not a `stopped:` line and does not change the
    exit code."""
    lines = []
    if result.merged:
        lines.append("merged:")
        for m in result.merged:
            lines.append(
                f"  {drain_shell.refs(m['tickets'])}  {m['via']}  {m['sha']}"
                + (f"  ({m['note']})" if m["note"] else "")
            )
            lines += [
                f"    deploy: {x}" for x in (m.get("deploy") or {}).get("owed", [])
            ]
    if result.closed:
        lines += ["closed, no PR:"] + [
            f"  {drain_shell.refs(m['tickets'])}  {m['via']}"
            + (f"  ({m['note']})" if m["note"] else "")
            for m in result.closed
        ]
    if result.handed:
        lines += ["handed to Chris:"] + [
            f"  {drain_shell.refs(b)}  {r}" for b, r in result.handed
        ]
    if result.deferred:
        lines += ["deferred:"] + [
            f"  {drain_shell.refs(d['tickets'])}  {d['via']}  {d['line']}"
            for d in result.deferred
        ]
    if result.waiting:
        lines += ["spec runs waiting on blockers:"] + [
            f"  {drain_shell.refs(w['tickets'])}  waiting on {drain_shell.refs(w['blockers'])}"
            for w in result.waiting
        ]
    if result.specs:
        lines += ["specs:"] + [f"  #{n}  {why}" for n, why in result.specs.items()]
    if result.stop:
        lines.append(f"stopped: {result.stop}")
    if not (
        result.merged
        or result.closed
        or result.handed
        or result.deferred
        or result.waiting
        or result.specs
        or result.stop
    ):
        lines.append("nothing to drain")
    if result.passed is None:
        lines.append(f"passed over: {result.unread}")
    else:
        lines += [f"passed over: #{n} {why}" for n, why in result.passed]
    lines.append(f"ended: {result.ended}")
    return "\n".join(lines)
