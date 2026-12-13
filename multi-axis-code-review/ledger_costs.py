"""Cost from the diff-reviewer transcripts: reading, attribution, tokens and wall clock."""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "docs" / "research"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_schema import (
    _INSIDE_STANDARDS,
    _NOT_APPLICABLE,
    TOKEN_KINDS,
    _dict_line,
    _norm_repo,
    new_row,
    unknown_cost,
)
from review_cache import fold_repo
from tally_review_axes import ALL_AXES

_USAGE_FIELDS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_write": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
}


# A subagent transcript lives at <projects>/<project>/<session>/subagents/agent-<id>.{jsonl,meta.json}, and
# <project> is the working directory with "/" and "/." both written "-" and "--".
_PROJECT_RE = re.compile(
    r"^-home-[^-]+(?:-src-(?P<src>.+?)|--agents-(?P<agents>.+?))(?:--claude-worktrees-(?:implement-(?P<n>\d+)|(?P<other>.+)))?$"
)


def _axis_of(text: str) -> str | None:
    """The one review type a phrase names, or None when it names none or several."""
    low = text.lower()
    if "verif" in low:
        return "verification"
    found = [a for a in ALL_AXES if a in low]
    return found[0] if len(found) == 1 else None


def _first_text(obj: dict) -> str | None:
    content = (
        obj["message"].get("content") if isinstance(obj.get("message"), dict) else None
    )
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict))
    return None


def _parse_stamp(ts) -> tuple[datetime, str] | None:
    """(aware time, the text it came from) of one transcript timestamp, None when it does not parse."""
    if not isinstance(ts, str):
        return None
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC), ts)


def _readable_usage(msg: dict) -> dict | None:
    """The usage block of an assistant message when every token kind in it is an int and input and
    output are present, else None."""
    u = msg.get("usage")
    if (
        isinstance(u, dict)
        and all(isinstance(u.get(_USAGE_FIELDS[k], 0), int) for k in TOKEN_KINDS)
        and all(_USAGE_FIELDS[k] in u for k in ("input", "output"))
    ):
        return u
    return None


def _transcript_tokens(per_id: dict[str, dict], lost: int, no_usage: int) -> dict:
    why = ([f"{lost} unreadable line(s) in the transcript"] if lost else []) + (
        [f"{no_usage} assistant message(s) with no readable usage"]
        if no_usage and per_id
        else []
    )
    if not per_id and not lost:
        why = ["transcript has no usage block"]
    if why:
        return {"status": "unknown", "reason": "; ".join(why)}
    return {
        "status": "known",
        **{k: sum(m[k] for m in per_id.values()) for k in TOKEN_KINDS},
    }


def _transcript_wall(
    stamps: list[tuple[datetime, str]], lost: int, bad_stamps: int
) -> dict:
    if lost or bad_stamps or not stamps:
        return {
            "status": "unknown",
            "reason": (
                f"{lost} unreadable line(s) in the transcript"
                if lost
                else f"{bad_stamps} timestamp(s) do not parse"
                if bad_stamps
                else "transcript has no readable timestamp"
            ),
        }
    lo, hi = min(stamps), max(stamps)
    return {
        "status": "known",
        "start": lo[1],
        "end": hi[1],
        "seconds": round((hi[0] - lo[0]).total_seconds(), 3),
    }


def read_transcript(path: Path) -> dict:
    """The first user message, model, token totals and wall clock of one transcript.
    A streamed message is written as several lines sharing an id, each with the usage so
    far, so each token kind takes its maximum per id. A cache kind a usage block leaves
    out counts as none (the API omits it when nothing was cached). Anything that could
    hide tokens or time leaves that field unknown, with the reason: an unreadable line, an
    assistant message with no readable usage, a timestamp that does not parse."""
    per_id: dict[str, dict] = {}
    stamps: list[tuple[datetime, str]] = []
    models: Counter = Counter()
    first, lost, no_usage, bad_stamps = None, 0, 0, 0
    for n, raw in enumerate(path.read_text(errors="replace").splitlines()):
        if not raw.strip():
            continue
        obj = _dict_line(raw)
        if obj is None:
            lost += 1
            continue
        if isinstance(obj.get("timestamp"), str):
            stamp = _parse_stamp(obj["timestamp"])
            if stamp:
                stamps.append(stamp)
            else:
                bad_stamps += 1
        if first is None and obj.get("type") == "user":
            first = _first_text(obj)
        msg = obj.get("message")
        if obj.get("type") != "assistant" or not isinstance(msg, dict):
            continue
        if isinstance(msg.get("model"), str):
            models[msg["model"]] += 1
        u = _readable_usage(msg)
        if u is None:
            no_usage += 1
            continue
        mine = per_id.setdefault(
            str(msg.get("id") or f"line{n}"), dict.fromkeys(TOKEN_KINDS, 0)
        )
        for k in TOKEN_KINDS:
            mine[k] = max(mine[k], u.get(_USAGE_FIELDS[k], 0))
    return {
        "first": first,
        "model": models.most_common(1)[0][0] if models else None,
        "tokens": _transcript_tokens(per_id, lost, no_usage),
        "wall_clock": _transcript_wall(stamps, lost, bad_stamps),
    }


def attribute(meta: dict, project: str, first: str | None) -> tuple[dict | None, str]:
    """(repo, ticket, type, round) of one diff-reviewer run, or (None, why not)."""
    pm = _PROJECT_RE.match(project)
    if not pm:
        return None, f"project directory {project!r} names no known repo"
    if pm.group("other"):
        return None, (
            "worktree is not implement-N: its repo cannot be told from the directory it sits under, "
            "which may hold a checkout of another repo"
        )
    repo = fold_repo(pm.group("src") or pm.group("agents"))
    desc, head = str(meta.get("description") or ""), (first or "")
    ticket = int(pm.group("n")) if pm.group("n") else None
    if ticket is None and (m := re.search(r"#(\d+)", desc)):
        ticket = int(m.group(1))
    if ticket is None and (m := re.search(r"worktrees/implement-(\d+)", head)):
        ticket = int(m.group(1))
    if ticket is None:
        return (
            None,
            "no ticket in the project directory, the description or the first message",
        )
    by_desc = _axis_of(desc)
    header = re.search(r"axis:\s*\**\s*([a-z ]+)", head[:300].lower())
    by_head = (
        _axis_of(header.group(1))
        if header
        else (_axis_of(head[:200]) if not by_desc else None)
    )
    if by_desc and by_head and by_desc != by_head:
        return None, f"description says {by_desc} but the first message says {by_head}"
    axis = by_desc or by_head
    if axis is None:
        return None, "no review axis in the description or the first message"
    if axis != "verification" and "worktrees/review-" in head[:800]:
        return None, "spec-level review of a review worktree, not of this ticket's PR"
    rm = (
        re.search(r"round[ -]?(\d+)", desc.lower())
        or re.search(r"id prefix:\s*r(\d+)-", head.lower())
        or re.search(r"round[ -]?(\d+)", head[:120].lower())
    )
    return {
        "repo": repo,
        "ticket": ticket,
        "type": axis,
        "round": int(rm.group(1)) if rm else 1,
    }, ""


def read_transcripts(
    root: Path, tickets: set[int] | None = None
) -> tuple[list[dict], list[str], int]:
    """(attributed runs, unattributed with reasons, count of other agent types ignored).
    `tickets` keeps only runs of those tickets, and skips a worktree project directory
    named for another ticket without reading its transcripts."""
    runs: list[dict] = []
    unattributed: list[str] = []
    ignored = 0
    for meta_path in sorted(root.glob("*/*/subagents/agent-*.meta.json")):
        project, agent = meta_path.parts[-4], meta_path.name.removesuffix(".meta.json")
        label = f"{project}/{agent}"
        try:
            meta = json.loads(meta_path.read_text())
            if not isinstance(meta, dict):
                raise ValueError("not an object")
        except (ValueError, OSError):
            unattributed.append(f"{label}: unreadable meta.json")
            continue
        if meta.get("agentType") != "diff-reviewer":
            ignored += 1
            continue
        pm = _PROJECT_RE.match(project)
        if (
            tickets is not None
            and pm
            and pm.group("n")
            and int(pm.group("n")) not in tickets
        ):
            continue
        path = meta_path.with_name(agent + ".jsonl")
        if not path.exists():
            unattributed.append(f"{label}: meta.json has no transcript beside it")
            continue
        try:
            read = read_transcript(path)
        except (OSError, UnicodeError) as e:
            unattributed.append(f"{label}: unreadable transcript ({e.strerror or e})")
            continue
        key, why = attribute(meta, project, read["first"])
        if key is None:
            unattributed.append(f"{label}: {why}")
            continue
        if tickets is not None and key["ticket"] not in tickets:
            continue
        runs.append(
            {
                **key,
                "agent": agent,
                "source": f"{project}/{agent}.jsonl",
                "model": read["model"],
                "tokens": read["tokens"],
                "wall_clock": read["wall_clock"],
            }
        )
    return runs, unattributed, ignored


def _merge_cost(runs: list[dict]) -> tuple[dict, str | None]:
    """The cost of one review row from the runs attributed to it: tokens and seconds add;
    one unknown run makes that field unknown."""
    cost = {"usage_delta": dict(_NOT_APPLICABLE)}
    for cost_field in ("tokens", "wall_clock"):
        bad = [
            r[cost_field]["reason"] for r in runs if r[cost_field]["status"] != "known"
        ]
        if bad:
            cost[cost_field] = {
                "status": "unknown",
                "reason": "; ".join(sorted(set(bad))),
            }
        elif cost_field == "tokens":
            cost[cost_field] = {
                "status": "known",
                **{k: sum(r[cost_field][k] for r in runs) for k in TOKEN_KINDS},
            }
        else:
            cost[cost_field] = {
                "status": "known",
                "start": min(r[cost_field]["start"] for r in runs),
                "end": max(r[cost_field]["end"] for r in runs),
                "seconds": round(sum(r[cost_field]["seconds"] for r in runs), 3),
            }
    models = sorted({r["model"] for r in runs if r["model"]})
    return cost, (models[0] if len(models) == 1 else None)


def attach_costs(
    rows: list[dict],
    runs: list[dict],
    missing: str | None,
    held: dict[str, str] | None = None,
) -> tuple[list[dict], dict]:
    """Fill each row's cost from its transcripts; returns (rows for runs no sidecar row holds,
    {"multi": the rows that sum more than one transcript, "shared": the transcripts behind a shared key}). A verification run whose round differs from
    its sidecar's joins that row when the ticket has exactly one verification row. Two sidecar
    rows on one key cannot split a transcript between them, so both stay unknown. Over-engineering
    cost stays inside standards. `held` maps a transcript an appended row counts to that row's id:
    it joins that row alone, and is never costed into another (#1304)."""
    held = held or {}
    canon = {_norm_repo(r["repo"]): r["repo"] for r in rows}
    by_key: dict[tuple, list[dict]] = {}
    by_type: dict[tuple, list[dict]] = {}
    for r in rows:
        for t in r["tickets"]:
            by_key.setdefault((r["repo"], t, r["type"], r["round"]), []).append(r)
        by_type.setdefault((r["repo"], r["ticket"], r["type"]), []).append(r)
    joined: dict[str, list[dict]] = {}
    shared: dict[str, str] = {}
    shared_runs: dict[str, list[str]] = {}
    unjoined: list[dict] = []
    for run in runs:
        run["repo"] = canon.get(_norm_repo(run["repo"]), run["repo"])
        hits = by_key.get((run["repo"], run["ticket"], run["type"], run["round"]), [])
        if not hits and run["type"] == "verification":
            hits = by_type.get((run["repo"], run["ticket"], "verification"), [])
            hits = hits if len(hits) == 1 else []
        holder = held.get(run["source"])
        if holder is not None and [h["row_id"] for h in hits] != [holder]:
            continue
        if len(hits) > 1:
            key = f"({run['repo']}, #{run['ticket']}, {run['type']}, round {run['round']})"
            shared_runs.setdefault(key, []).append(run["source"])
            for h in hits:
                shared[h["row_id"]] = (
                    f"{len(hits)} sidecar rows share ({run['repo']}, #{run['ticket']}, "
                    f"{run['type']}, round {run['round']}); a transcript cannot be split between them"
                )
        elif hits:
            joined.setdefault(hits[0]["row_id"], []).append(run)
        else:
            unjoined.append(run)
    multi = []
    for r in rows:
        runs_here = joined.get(r["row_id"], [])
        if r["type"] == "over-engineering":
            r["cost"] = {
                "tokens": dict(_INSIDE_STANDARDS),
                "wall_clock": dict(_INSIDE_STANDARDS),
                "usage_delta": dict(_NOT_APPLICABLE),
            }
        elif r["row_id"] in shared:
            r["cost"] = unknown_cost(shared[r["row_id"]])
        elif runs_here:
            r["cost"], r["model"] = _merge_cost(runs_here)
            if r["model"]:
                r["status"]["fields"]["model"] = {"status": "known"}
            r["status"]["sources"] += [run["source"] for run in runs_here]
            if len(runs_here) > 1:
                multi.append(f"{r['row_id']}: {len(runs_here)} transcripts summed")
        else:
            r["cost"] = unknown_cost(missing or "no transcript attributed to this row")
    new_rows = []
    for run in unjoined:
        cost, model = _merge_cost([run])
        new_rows.append(
            new_row(
                f"{run['repo']}/{run['ticket']}/{run['type']}/{run['round']}/{run['agent']}",
                run["repo"],
                [run["ticket"]],
                run["type"],
                run["round"],
                run["agent"],
                [],
                {
                    "status": "unknown",
                    "reason": "no findings sidecar for this run: nothing found, or nothing written",
                },
                [run["source"]],
                model=model,
                cost=cost,
            )
        )
    return new_rows, {
        "multi": multi,
        "shared": [f"{k}: {', '.join(v)}" for k, v in sorted(shared_runs.items())],
    }
