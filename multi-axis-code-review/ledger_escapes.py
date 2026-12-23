"""`escapes`: bugs fixed on the default branch on lines a reviewed PR wrote."""

from __future__ import annotations

import functools
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import shellcmd
from ledger_schema import GATE_TYPE, REVIEWER_TYPES, _findings_state
from ledger_store import read_ledger
from review_cache import CacheDirError, repo_for_checkout

# --- Escapes (#1401, docs/agents/ablations.md) -------------------------------------------------------
# What ablation asks of the ledger: after a review component is switched off, did a bug it would
# have been placed to catch reach the default branch? An escape is a fix commit, within DAYS of a
# reviewed PR's landing, whose diff changes a line that PR wrote.
ESCAPE_DAYS = 14


FIX_PATTERN = r"(?i)\b(fix|fixes|fixed|bug|regression)\b"


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


# A skip reason names a component only when it is one of these; a free-text reason (a Gemini gate's
# printed line) is one component, `other`, so the table is not split by wording.
_SKIP_REASONS = ("ablation", "size", "ceiling", "unmeasured")


_BLAME_RE = re.compile(r"^([0-9a-f]{40}) \d+ \d+")


class EscapeError(Exception):
    """The history cannot answer: refused by name, never read as no escapes."""


def _git(repo_dir: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    try:
        return shellcmd.git(["-C", str(repo_dir), *args], ok=ok).stdout
    except shellcmd.CmdError as exc:
        raise EscapeError(str(exc)) from None


@functools.cache
def _old_ranges(repo_dir: Path, fix: str) -> dict[str, list[tuple[int, int]]]:
    """The lines a commit changes, removes or inserts beside, as (first, last) in its parent, per
    file. File names come from `--name-only -z`, never from a patch header, so a space, a quoted
    non-ASCII name or `diff.noprefix` cannot misread one; only `@@` hunk headers are parsed from the
    patch, and no content line starts with `@@`. An insertion names the two parent lines around it."""
    names = _git(repo_dir, "diff", "--name-only", "-z", "--no-renames", f"{fix}^", fix)
    out: dict[str, list[tuple[int, int]]] = {}
    for path in filter(None, names.split("\0")):
        patch = _git(
            repo_dir, "diff", "-U0", "--no-renames", f"{fix}^", fix, "--", path
        )
        hunks = [m for line in patch.splitlines() if (m := _HUNK_RE.match(line))]
        # A binary file's patch has no hunk, so its bytes are never read as text (#1979).
        if not hunks or not _exists(repo_dir, f"{fix}^", path):
            continue
        parent_lines = len(_git(repo_dir, "show", f"{fix}^:{path}").splitlines())
        if not parent_lines:
            continue
        for m in hunks:
            first, count = (
                int(m.group(1)),
                int(m.group(2) if m.group(2) is not None else 1),
            )
            span = (
                (first, first + count - 1)
                if count
                else (max(min(first, parent_lines), 1), min(first + 1, parent_lines))
            )
            out.setdefault(path, []).append(span)
    return out


def _exists(repo_dir: Path, rev: str, path: str) -> bool:
    try:
        done = shellcmd.git(
            ["-C", str(repo_dir), "cat-file", "-e", f"{rev}:{path}"], ok=(0, 1, 128)
        )
    except (
        shellcmd.CmdError
    ) as exc:  # git absent or timed out: the history cannot answer
        raise EscapeError(str(exc)) from None
    return done.returncode == 0


@functools.cache
def _origins(repo_dir: Path, fix: str, path: str, first: int, last: int) -> set[str]:
    blame = _git(
        repo_dir, "blame", "--porcelain", "-L", f"{first},{last}", f"{fix}^", "--", path
    )
    return {m.group(1) for line in blame.splitlines() if (m := _BLAME_RE.match(line))}


def find_escapes(
    repo_dir: Path, rows: list[dict], days: int, fix_pattern: str, fetch: bool = True
) -> dict:
    """Escapes of the reviewed PRs the ledger's rows name, read from `repo_dir`'s default branch.
    A landing is the oldest commit whose body says `Closes #<n>` (or Fixes, Resolves) or whose
    subject carries `(#<n>)`; a reviewed ticket with none is listed in `not_landed`, never counted
    as clean. `origin` is fetched first, so the default branch is not a stale copy. A fix that
    only inserts lines is attributed to the two lines it inserts between. A git failure
    anywhere is an error, never a smaller count."""
    if fetch:
        _git(repo_dir, "fetch", "-q", "origin")
    try:
        repo = repo_for_checkout(repo_dir)
    except CacheDirError as exc:
        raise EscapeError(str(exc)) from exc
    try:
        default = shellcmd.default_branch(str(repo_dir))
    except shellcmd.CmdError as exc:
        raise EscapeError(str(exc)) from None
    skipped: dict[int, set[str]] = {}
    reviewed: set[int] = set()
    for r in rows:
        if r["repo"] != repo or r["type"] not in (*REVIEWER_TYPES, GATE_TYPE):
            continue
        for ticket in r.get("tickets") or [r["ticket"]]:
            reviewed.add(ticket)
            if _findings_state(r) == "skipped":
                reason = r.get("skip_reason")
                skipped.setdefault(ticket, set()).add(
                    f"{r['type']}:{reason if reason in _SKIP_REASONS else 'other'}"
                )
    pattern = re.compile(fix_pattern)
    landings, not_landed = {}, []
    for ticket in sorted(reviewed):
        found = _git(
            repo_dir,
            "log",
            default,
            "--extended-regexp",
            "--regexp-ignore-case",
            f"--grep=(closes|fixes|resolves) #{ticket}([^0-9]|$)",
            f"--grep=\\(#{ticket}\\)",
            "--format=%H%x09%ct",
        ).splitlines()
        if not found:
            not_landed.append(ticket)
            continue
        sha, ts = found[-1].split(
            "\t"
        )  # the oldest: a squash lands once, a later mention is a follow-up
        landings[ticket] = (sha, int(ts))
    escapes = []
    for ticket, (landing, landed_at) in landings.items():
        for line in _git(
            repo_dir,
            "log",
            f"{landing}..{default}",
            "--no-merges",
            "--reverse",
            "--format=%H%x09%ct%x09%s",
        ).splitlines():
            fix, ts, subject = line.split("\t", 2)
            if (
                not 0 <= int(ts) - landed_at <= days * 86400
                or not pattern.search(subject)
                or subject.startswith("Sweep:")
            ):
                continue
            ranges = _old_ranges(repo_dir, fix)
            files = sorted(
                f
                for f, spans in ranges.items()
                if any(landing in _origins(repo_dir, fix, f, a, b) for a, b in spans)
            )
            if files:
                escapes.append(
                    {
                        "ticket": ticket,
                        "landing": landing,
                        "fix": fix,
                        "subject": subject,
                        "days": (int(ts) - landed_at) // 86400,
                        "files": files,
                        "skipped": sorted(skipped.get(ticket, ())),
                    }
                )
    components: dict[str, dict[str, int]] = {}
    for ticket, names in skipped.items():
        for name in names:
            row = components.setdefault(name, {"prs": 0, "escapes": 0})
            row["prs"] += ticket in landings
            row["escapes"] += sum(e["ticket"] == ticket for e in escapes)
    return {
        "repo": repo,
        "days": days,
        "reviewed": len(reviewed),
        "landed": len(landings),
        "not_landed": not_landed,
        "escapes": escapes,
        "by_component": dict(sorted(components.items())),
    }


def cmd_escapes(args) -> int:
    try:
        rows = read_ledger(args.ledger)
        result = find_escapes(
            args.repo_dir, rows, args.days, args.fix_pattern, not args.no_fetch
        )
    except (FileNotFoundError, ValueError, EscapeError, re.error) as e:
        print(f"review_ledger escapes: {e}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(result, indent=2))
        return 0
    print(
        f"{len(result['escapes'])} escape(s) across {result['landed']} landed reviewed PR(s) of "
        f"{result['repo']}, fixes within {result['days']} days (fix subject matching {args.fix_pattern!r})."
    )
    if result["not_landed"]:
        print(
            "Reviewed, never landed on the default branch (no escape can be counted): "
            + ", ".join(f"#{n}" for n in result["not_landed"])
        )
    print()
    print("| skipped component | PRs | escapes |\n|---|---|---|")
    for name, c in result["by_component"].items():
        print(f"| {name} | {c['prs']} | {c['escapes']} |")
    print()
    for e in result["escapes"]:
        print(
            f"- #{e['ticket']}: {e['fix'][:12]} {e['subject']} ({e['days']}d, {', '.join(e['files'])})"
            + (f" — skipped: {', '.join(e['skipped'])}" if e["skipped"] else "")
        )
    return 0
