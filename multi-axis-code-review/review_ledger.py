#!/usr/bin/env python3
"""Review ledger: one JSONL row per review run, and a per-review-type value table.

    review_ledger.py harvest [--cache DIR] [--transcripts DIR] [--ledger PATH] [--review-file PATH]
    review_ledger.py append  --repo R --ticket N --type standards|spec|correctness|verification
                             [--round K] [--cache DIR] [--transcripts DIR] [--ledger PATH]
    review_ledger.py append  --repo R --ticket N --type witness-mutation|call-site-mutation|worker-mutation
                             --mutation-id ID --seconds S --status-file PATH
                             [--mutated-file F --old-sha256 H] [--output-file PATH] [--tokens I,O,CW,CR]
                             [--round K] [--ledger PATH]
    review_ledger.py append  --repo R --ticket N --type gemini-gate
                             [--skip-reason WHY | --refusal WHY] [--cache DIR] [--ledger PATH]
    review_ledger.py append  --repo R --type gemini-audit (--record PATH [--refusal WHY] | --skip-reason WHY)
                             [--ledger PATH]
    review_ledger.py append  --repo R --ticket N --type standards|spec|correctness --skip-reason WHY [--ledger PATH]
    review_ledger.py correct --repo R --ticket N --row ROW_ID --outcome red|green|unknown --reason WHY
                             [--ledger PATH]
    review_ledger.py disposition --repo R --ticket N --row ROW_ID --disposition strengthened|rewrote|accepted
                             --reason WHY [--sha FIX_SHA] [--ledger PATH]
    review_ledger.py escapes --repo-dir CHECKOUT [--ledger PATH] [--days 14] [--fix-pattern RE] [--no-fetch]
                             [--format md|json]
    review_ledger.py cache-dir [--repo NAME]
    review_ledger.py migrate [--ledger PATH]
    review_ledger.py report  [--ledger PATH] [--weights FILE] [--prices FILE] [--split 1/k|none]
                             [--format md|json]

`harvest` reads the findings and dispositions sidecars under a review cache
(the layout `tally_review_axes.py` reads) and writes one row per axis run for
standards, spec, correctness and verification, plus an over-engineering row
holding the standards report's `OE` findings. It joins each finding's outcome
from `dispositions-<n>.jsonl` and its severity from the findings sidecar by id,
normalises drifted outcome labels, and marks each finding unique or shared
across the reviewers on the same ticket. Every label mapping, unmapped value,
overlap match and unjoinable disposition goes to the review file. Rows are
keyed by row id, so harvesting the same tree twice rewrites the same rows; a
harvest replaces every earlier harvest row, and never deletes a row `append` wrote
or loses what it knew (`merge_harvest`, #1304).
A sidecar whose name is off the harvested patterns, an unreadable line and an
empty sidecar are listed or marked `unknown`, never dropped or read as clean.

Cost (#1266) is read from the diff-reviewer subagent transcripts under
`--transcripts` (`<project>/<session>/subagents/agent-<id>.{jsonl,meta.json}`): the
project directory names the repo and the worktree's ticket, the description and first
message name the axis and round. Tokens by kind come from each message's `usage`
(a streamed message counts once), wall clock from the first and last timestamps. A row
with no attributable transcript, or a transcript with no `usage`, is `unknown` with the
reason, never zero; over-engineering's cost stays inside its standards row. A transcript
no row holds becomes a row with unknown findings; one that cannot be attributed is listed.
A mutation row written with a wrong outcome is corrected, never edited (#1658): `correct`
appends a `correction` row naming it by id, and `read_ledger` (every reader's door: `report`,
`escapes`, `fix_check`, the audit range) serves the named row with the correction's outcome,
the highest-numbered correction of a row winning. The false row's line stays in the file;
`update_ledger` alone reads it raw. A correction holds the digest of the row it was made
against, so a mutation re-run under the same id is not read as already corrected.
A verification pass never counts toward overlap. Severity weights, the overlap split and
the price table (`--prices`, dollars per million tokens by model) live in `report`, never
in the ledger, so changing any of them needs no reharvest. `report` sums cost over known
rows only, counts the rest, and divides value by dollars over rows whose cost and findings
are both known.

Gemini rows are harvested from `gemini-adversarial-<n>-gate.{json,out}` records in the cache and typed
`gemini-gate` (a record of any other phase is listed, not harvested), wall clock from the
record's `started` and `completed`, findings from the `.out`'s `- [severity] title (file:lines)` lines with
severity as written, outcomes from the ticket's dispositions sidecar lines `gemini-gate-<label>` (label: the
finding's number, or its severity's initial and number among that severity; a split disposition's two halves
`<id>a` and `<id>b` join as one; no such line is `unknown`). A record with a non-zero status is a refusal
row: no findings, counted in `report`'s `refused` column and never in `clean passes`. A `.out` whose
findings cannot be read is `unknown`, never empty.

Gemini rows from `append` are the ones `implement/gemini-gate-run.py` writes from the worker's wave, one per pass. The pass's
record's `tokens` (the session's totals, `unknown` where `agy` gave no figure) go into the row's
`session_tokens`, an audit record's too. The
record carries `usage_before` and `usage_after`, each `<percent> <resetsAt>` as `implement/gemini-usage-gate.py
--percent` prints it from a live read, taken just before the launch and just after the run. `append --type
gemini-gate` and `harvest` both read them into the row's usage change, the percentage points between the two
readings of one window (the reset time names the window). A reading that is missing, unreadable or failed, two
readings of different windows, and a percentage that fell are `unknown` with the reason, never zero; usage is
per account, so other Gemini use during the pass is counted in it. A pass not launched (the weekly limit, a
spent budget) is appended with `--skip-reason` and no record: zero wall clock and a known zero change, findings
status `skipped`, counted in `report`'s `skipped` column and never in `clean passes`. A run the gate refuses
as raced or stale is appended with `--refusal WHY`: its findings describe a diff the PR no longer has, so
the row holds none and counts as refused, and a later `harvest` keeps it.

An audit row (#1361) is the weekly audit's one run over the merged PRs that skipped the
gate: `append --type gemini-audit --record PATH`, no ticket. The
record is a JSON object holding `prs` (the PR numbers), `range` (the diff range reviewed), `status`,
`started`, `completed`, `usage_before` and `usage_after`; findings come from the `.out` beside it.
Its usage change, refusal and skip follow the pass rows' rules above. Its findings' outcomes are
`unknown`: the controller confirms each by reading the code and files a ticket, which this row does
not join. `report` gives it its own row and counts its PRs under `audited PRs`.

A row type the ledger does not know stops every reader and writer with a non-zero exit naming it: a
skipped row would read as a review that never ran. `migrate` is the one-time move of the retired pass's
rows (every ARCHIVED_PREFIX type) into an archive beside the ledger, each line byte for byte;
a second run moves nothing and writes nothing.

Mutation rows (#1270) come only from `append`, one per mutation id: the outcome (`red`, `green`
or `unknown`) and the mutation's wall clock, no findings and no tokens (a reviewer's tokens stay
with its correctness row). A status file holds one of the words `red`, `green`, `unknown` (the witness
recipe writes them and owns the exit-status mapping); anything else is `unknown`, never red or green. `report` gives a mutation type its red rate
over the mutations whose outcome is known, and counts the `unknown` ones beside it.

A wall clock over one day (86,400s) is a timestamp written as a duration (#2113): `append --seconds`
refuses it, and `read_ledger` serves an already-written one as `unknown` with the reason, never summed.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import sys
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "docs" / "research"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
# review_cache sits beside this file: a load by path (importlib) has no script directory on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import shellcmd
from review_cache import (
    REVIEWS_ROOT,
    CacheDirError,
    cache_dir_for,
    fold_repo,
    repo_for_checkout,
)
from tally_review_axes import (
    ALL_AXES,
    OUTCOME_DETAIL_FIELD,
    find_gemini_records,
    find_sidecar_files,
    load_jsonl,
)

DEFAULT_LEDGER = REVIEWS_ROOT / "ledger.jsonl"

DEFAULT_TRANSCRIPTS = Path.home() / ".claude" / "projects"
TOKEN_KINDS = ("input", "output", "cache_write", "cache_read")
_USAGE_FIELDS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_write": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
}

# Report order. Mutation rows come from `append` only.
REVIEW_TYPES = (
    "standards",
    "spec",
    "correctness",
    "over-engineering",
    "verification",
    "witness-mutation",
    "call-site-mutation",
    "gemini-gate",
    "gemini-audit",
    "worker-mutation",
)
MUTATION_TYPES = ("witness-mutation", "call-site-mutation", "worker-mutation")
GATE_TYPE = "gemini-gate"
AUDIT_TYPE = "gemini-audit"
# What `migrate` moves out: the family of the pass this one replaced.
ARCHIVED_PREFIX = "codex-"
ARCHIVED_NAME = ARCHIVED_PREFIX.rstrip("-").title()


def is_gemini(row_type) -> bool:
    """Whether a row type is a Gemini run: the pass or the audit. The one test of the family, so a
    Gemini type is never a Claude reviewer in one place and Gemini in another."""
    return str(row_type).startswith("gemini-")


DEFAULT_WEIGHTS = {"hard": 3, "judgement": 1, "high": 3, "medium": 2, "low": 1}
VALUE_OUTCOMES = ("fixed", "filed", "moved")
# Drifted label -> canonical outcome, plus whether it flags a partial fix.
PARTIAL_LABELS = {"partial": "fixed", "fixed-partial": "fixed"}
NOT_FIXED_LABELS = ("not-fixed", "not_fixed")
# A not-fixed row is a dispute when its own words say the finding was wrong,
# and a leftover when they say the fix did not land; no words at all is unknown.
DISPUTE_MARKERS = (
    "dispute",
    "false positive",
    "unreachable",
    "not a bug",
    "by design",
    "wontfix",
)

# Two findings on one ticket are the same finding when their files are equal
# and the word sets of their normalised titles overlap at least this much.
TITLE_MATCH_JACCARD = 0.5

# Every findings and dispositions sidecar name the harvest reads: beyond the
# plain `findings-<axis>-<n>` and `dispositions-<n>`, the verification axis, a
# multi-ticket clump (`975-983`) and a round suffix (`-r2`, `-round1`). A name
# matching neither is listed, never dropped.
_FINDINGS_NAME_RE = re.compile(
    rf"^findings-({'|'.join(ALL_AXES)}|verify|verification)-(\d+(?:-\d+)*?)(?:-(?:r|round)(\d+))?\.jsonl$"
)
_DISPOSITIONS_NAME_RE = re.compile(r"^dispositions-(\d+(?:-\d+)*)\.jsonl$")
_OE_ID_RE = re.compile(r"^(?:r\d+-)?OE\d")
_ROUND_ID_RE = re.compile(r"^r(\d+)-")

_NOT_APPLICABLE = {
    "status": "not-applicable",
    "reason": "Gemini only; this is a Claude reviewer",
}
_INSIDE_STANDARDS = {
    "status": "inside-standards",
    "reason": "over-engineering is written by the standards run; its cost is in that row",
}


_GEMINI_TOKENS = {
    "status": "not-applicable",
    "reason": "Gemini is costed in wall clock and usage share",
}


def not_launched_cost(what: str) -> dict:
    """The cost of a Gemini run that never started: zero wall clock and a known zero usage change."""
    return {
        "tokens": dict(_GEMINI_TOKENS),
        "wall_clock": {"status": "known", "seconds": 0},
        "usage_delta": {
            "status": "known",
            "delta": 0,
            "reason": f"the {what} was not launched",
        },
    }


def unknown_cost(reason: str) -> dict:
    return {
        "tokens": {"status": "unknown", "reason": reason},
        "wall_clock": {"status": "unknown", "reason": reason},
        "usage_delta": dict(_NOT_APPLICABLE),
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


def sidecar_digest(path: Path | str) -> str:
    """The sha256 of a findings sidecar's bytes: what an appended axis row records as
    `sidecar_sha256`, and what `implement/fix_check.py` matches against the file on
    disk."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _norm_repo(name: str) -> str:
    """Claude Code writes `_` and `.` in a path as `-`, so a project directory cannot tell them apart."""
    return re.sub(r"[_.]", "-", name)


def new_row(
    row_id,
    repo,
    tickets,
    row_type,
    rnd,
    run_id,
    findings,
    findings_status,
    sources,
    *,
    model=None,
    cost=None,
    mappings=(),
    origin="harvest",
    own_keys=None,
) -> dict:
    """A ledger row: the one place its shape is written. `own_keys` holds the keys only one kind
    of row carries (a mutation row's `mutation_id` and `outcome`)."""
    return {
        "row_id": row_id,
        "origin": origin,
        "repo": repo,
        "pr": None,
        "ticket": tickets[0] if tickets else None,
        "tickets": tickets,
        "type": row_type,
        "round": rnd,
        "run_id": run_id,
        "model": model,
        "findings": findings,
        "cost": cost,
        "status": {
            "fields": {
                "pr": {
                    "status": "unknown",
                    "reason": "not in the sidecars or the transcripts",
                },
                "model": {"status": "known"}
                if model
                else {
                    "status": "unknown",
                    "reason": "not in the sidecars or the transcripts",
                },
                "findings": findings_status,
            },
            "sources": sources,
            "mappings": [{"from": m.source, "to": m.to} for m in mappings],
        },
        **(own_keys or {}),
    }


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


def _dict_line(raw: str):
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _read_sidecar(path: Path, skipped: list) -> tuple[list[dict], int]:
    """(dict lines, number of unreadable lines); the loss is recorded in `skipped`."""
    rows = load_jsonl(path, _dict_line)
    nonblank = sum(
        1 for line in path.read_text(errors="replace").splitlines() if line.strip()
    )
    lost = nonblank - len(rows)
    if lost:
        skipped.append(f"{path.parent.name}/{path.name}: {lost} unreadable line(s)")
    return rows, lost


class Mapping(NamedTuple):
    """A label the harvest rewrote: what it read and what it took it for."""

    source: str
    to: str


class Joined(NamedTuple):
    """One finding's joined outcome, with the mapping that produced it, if any."""

    outcome: str
    partial: bool
    status: dict
    mapping: Mapping | None = None

    @classmethod
    def unknown(cls, reason: str, mapping: Mapping | None = None) -> Joined:
        return cls("unknown", False, {"status": "unknown", "reason": reason}, mapping)


def normalise_outcome(disp: dict) -> Joined:
    """The joined outcome of one dispositions line."""
    label = disp.get("outcome")
    if not isinstance(label, str):
        return Joined.unknown(
            f"unmapped outcome {label!r}", Mapping(repr(label), "unknown")
        )
    if label in OUTCOME_DETAIL_FIELD:
        return Joined(label, False, {"status": "known"})
    if label in PARTIAL_LABELS:
        return Joined(
            PARTIAL_LABELS[label],
            True,
            {"status": "known"},
            Mapping(label, "fixed+partial"),
        )
    if label in NOT_FIXED_LABELS:
        words = " ".join(str(disp.get(k) or "") for k in ("reason", "text")).lower()
        if not words.strip():
            return Joined.unknown(
                f"{label!r} carries no reason or text to read",
                Mapping(label, "unknown"),
            )
        to = "disputed" if any(m in words for m in DISPUTE_MARKERS) else "leftover"
        return Joined(to, False, {"status": "known"}, Mapping(label, to))
    return Joined.unknown(f"unmapped outcome {label!r}", Mapping(label, "unknown"))


def _tokens(title: str) -> frozenset:
    return frozenset(re.findall(r"[a-z0-9]+", title.lower()))


def _same_file(a: str, b: str) -> bool:
    return a.removeprefix("./") == b.removeprefix("./")


def titles_match(a: dict, b: dict) -> bool:
    ta, tb = _tokens(a["title"]), _tokens(b["title"])
    if not (ta and tb and _same_file(a["file"], b["file"])):
        return False
    return len(ta & tb) / len(ta | tb) >= TITLE_MATCH_JACCARD


def _reviewer(row_type: str) -> str:
    """The reviewer that wrote a row: OE findings come from the standards run, and a Gemini
    pass and the audit are one reviewer."""
    return (
        "standards"
        if row_type == "over-engineering"
        else "gemini"
        if is_gemini(row_type)
        else row_type
    )


class MatchSide(NamedTuple):
    """One finding of an overlap match, with the review type that raised it."""

    type: str
    id: str
    title: str


def mark_overlap(
    rows: list[dict], matches: list[dict], restatements: list[dict]
) -> None:
    """Set overlap/k on every finding; append each cross-reviewer match to `matches`. Findings
    group by (repo, ticket), because harvested rows carry no PR number. The verification pass is
    not a reviewer here: it never shares a round-1 finding's credit. A verification finding that
    matches a finding of another reviewer is a restatement (`overlap: restated`, no credit,
    listed in `restatements`) and leaves the round-1 finding unique; one it raises new is
    unique."""
    by_ticket: dict[tuple, list[tuple[dict, dict]]] = {}
    for row in rows:
        for f in row["findings"]:
            by_ticket.setdefault((row["repo"], row["ticket"]), []).append((row, f))
    for (repo, ticket), items in sorted(by_ticket.items()):
        parent = list(range(len(items)))

        def find(i, parent=parent):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        restated = set()
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                (ri, fi), (rj, fj) = items[i], items[j]
                if _reviewer(ri["type"]) == _reviewer(rj["type"]) or not titles_match(
                    fi, fj
                ):
                    continue
                pair = {
                    "repo": repo,
                    "ticket": ticket,
                    "file": fi["file"],
                    "a": MatchSide(ri["type"], fi["id"], fi["title"]),
                    "b": MatchSide(rj["type"], fj["id"], fj["title"]),
                }
                if "verification" in (ri["type"], rj["type"]):
                    restated.add(i if ri["type"] == "verification" else j)
                    restatements.append(pair)
                else:
                    parent[find(i)] = find(j)
                    matches.append(pair)
        clusters: dict[int, set] = {}
        for i, (row, _) in enumerate(items):
            if row["type"] != "verification":
                clusters.setdefault(find(i), set()).add(_reviewer(row["type"]))
        for i, (row, f) in enumerate(items):
            if row["type"] == "verification":
                f["overlap"], f["k"] = ("restated" if i in restated else "unique"), 1
            else:
                k = len(clusters[find(i)])
                f["overlap"], f["k"] = ("shared" if k > 1 else "unique"), k


def findings_name(name: str):
    """(axis, ticket group, round from the name) or None."""
    m = _FINDINGS_NAME_RE.match(name)
    return (m.group(1), m.group(2), int(m.group(3) or 1)) if m else None


def _dispositions_group(name: str) -> str | None:
    m = _DISPOSITIONS_NAME_RE.match(name)
    return m.group(1) if m else None


def _name_tickets(name: str) -> list[int]:
    """The tickets a findings or dispositions file name covers; none when the name is off-pattern."""
    found = findings_name(name)
    group = found[1] if found else _dispositions_group(name)
    return [int(t) for t in group.split("-")] if group else []


# A Gemini pass record is `gemini-adversarial-<n>-<phase>.json`; only the `gate` phase has a review
# type.
_GEMINI_PHASE = "gate"
_GEMINI_FINDING_RE = re.compile(r"^- \[(\w+)\] (.+)$")
_GEMINI_FILE_RE = re.compile(r"^(.*?) \(([^()\s]+?)(?::\d[\d,\-\u2013]*)?\)$")


def parse_gemini_out(text: str) -> tuple[list[dict] | None, str]:
    """(findings, why) from a Gemini `.out`: `- [severity] title (file:lines)` lines under
    `Findings:`. `[]` only when the output says `No material findings`; anything the parser
    cannot read is (None, why), never an empty list."""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.strip() == "Findings:"), None
    )
    if start is None:
        if any(line.startswith("No material findings") for line in lines):
            return [], ""
        return (
            None,
            "no Findings section and no 'No material findings' line in the .out",
        )
    found, bad = [], 0
    for line in lines[start + 1 :]:
        if line.strip() == "Next steps:":
            break
        if not line.startswith("- "):
            continue
        m = _GEMINI_FINDING_RE.match(line)
        if not m:
            bad += 1
            continue
        title, file = m.group(2), ""
        fm = _GEMINI_FILE_RE.match(title)
        if fm:
            title, file = fm.group(1), fm.group(2)
        found.append({"severity": m.group(1), "file": file, "title": title})
    if bad or not found:
        return None, (
            f"{bad} finding line(s) in the .out do not read as '- [severity] title'"
            if bad
            else "the Findings section holds no '- [severity] title' line"
        )
    return found, ""


def _gemini_labels(findings: list[dict]) -> list[list[str]]:
    """The labels each finding may be recorded under in a dispositions sidecar: its 1-based
    position, and its severity's initial with its 1-based position among that severity."""
    seen: Counter = Counter()
    out = []
    for n, f in enumerate(findings, 1):
        seen[f["severity"]] += 1
        out.append([str(n), f"{f['severity'][:1].upper()}{seen[f['severity']]}"])
    return out


def _gemini_wall(rec: dict) -> dict:
    try:
        lo, hi = (datetime.fromisoformat(rec[k]) for k in ("started", "completed"))
        lo, hi = (t if t.tzinfo else t.replace(tzinfo=UTC) for t in (lo, hi))
    except (KeyError, TypeError, ValueError):
        return {
            "status": "unknown",
            "reason": "record has no parseable started and completed",
        }
    if hi < lo:
        return {"status": "unknown", "reason": "record completed before it started"}
    return {
        "status": "known",
        "start": rec["started"],
        "end": rec["completed"],
        "seconds": round((hi - lo).total_seconds(), 3),
    }


def _session_tokens(rec: dict) -> dict:
    """The row key of a Gemini record's token totals, as the record holds them; none for a
    record from before they were kept."""
    return {"session_tokens": rec["tokens"]} if "tokens" in rec else {}


def _gemini_run_status(
    status: object, out: str | None
) -> tuple[list[dict] | None, dict]:
    """(the findings, or None; the findings status) of one Gemini run, from its record's exit
    `status` and its `.out` text (None when there is none). A status that is not an int is unknown
    whether it finished; a non-zero one is a refusal: no findings, never a pass that found nothing."""
    if not isinstance(status, int) or isinstance(status, bool):
        return None, {
            "status": "refused",
            "reason": "the record has no status, or one that is not an integer: whether the run finished is unknown",
        }
    if status != 0:
        err = re.search(r"Gemini error: (.*)", out or "")
        detail = (
            err.group(1).strip()[:200]
            if err
            else (
                "no .out beside the record"
                if out is None
                else "no error line in the .out"
            )
        )
        return None, {"status": "refused", "reason": f"exit status {status}: {detail}"}
    if out is None:
        return None, {"status": "unknown", "reason": "record has no .out beside it"}
    parsed, why = parse_gemini_out(out)
    return parsed, {"status": "unknown", "reason": why} if parsed is None else {
        "status": "known"
    }


def _ticket_groups(dispositions: dict[str, dict], ticket: int) -> list[str]:
    """The dispositions groups (`1016`, `975-983`) that cover a ticket."""
    return [g for g in sorted(dispositions) if str(ticket) in g.split("-")]


@dataclass
class HarvestFacts:
    """What a harvest lists in the review file beside its rows; every harvester adds to one."""

    mappings: Counter = field(default_factory=Counter)
    unmapped: Counter = field(default_factory=Counter)
    skipped: list = field(default_factory=list)
    unharvested: list = field(default_factory=list)

    def tally(self, mapping: Mapping | None, row_mappings: list) -> None:
        """Count a label the harvest rewrote, in the review file and in its row's own list."""
        if mapping:
            (self.unmapped if mapping.to == "unknown" else self.mappings)[mapping] += 1
            row_mappings.append(mapping)


@dataclass
class _RepoHarvest:
    """One cache directory's harvest state, shared by its findings files and its Gemini records:
    the dispositions read in pass 1, the (group, id) pairs a finding has joined, the finding ids
    already harvested, and the review-file facts every harvester adds to."""

    dispositions: dict[str, dict[str, dict]]
    facts: HarvestFacts
    joined: set[tuple[str, str]] = field(default_factory=set)
    seen_finding_ids: set[tuple[str, str]] = field(default_factory=set)


def _split_outcome(fid: str, table: dict[str, dict]) -> Joined:
    """The outcome of a Gemini finding disposed as two ids, `<id>a` and `<id>b`: one ruling that
    divides it. Halves that agree give their outcome; one valued half (fixed, filed, moved) beside
    another readable one gives that one as a partial; anything else, a missing or unreadable half
    included, is unknown. An unreadable half's mapping is the one returned, so its label is listed
    unmapped (the first one only, when both are unreadable)."""
    halves = [(h, table.get(h)) for h in (fid + "a", fid + "b")]
    missing = [h for h, d in halves if d is None]
    if missing:
        return Joined.unknown(
            f"{missing[0]} is missing: a split disposition needs both halves"
        )
    (a_id, a), (b_id, b) = ((h, normalise_outcome(d)) for h, d in halves)
    unread = [(h, j) for h, j in ((a_id, a), (b_id, b)) if j.outcome == "unknown"]
    if unread:
        why = "; ".join(f"{h}: {j.status['reason']}" for h, j in unread)
        return Joined.unknown(
            f"a split half is unreadable ({why})", unread[0][1].mapping
        )
    if a.outcome == b.outcome:
        joined = Joined(a.outcome, a.partial or b.partial, {"status": "known"})
    elif valued := [j for j in (a, b) if j.outcome in VALUE_OUTCOMES]:
        joined = Joined(valued[0].outcome, True, {"status": "known"})
    else:
        return Joined.unknown(
            f"{a_id} and {b_id} are {a.outcome} and {b.outcome}: no one outcome"
        )
    return joined._replace(
        mapping=Mapping(
            "gemini split <id>a + <id>b",
            joined.outcome + ("+partial" if joined.partial else ""),
        )
    )


def _finding_entry(fid, severity, joined: Joined, file, title) -> dict:
    return {
        "id": fid,
        "severity": severity,
        "severity_status": {"status": "known"},
        "outcome": joined.outcome,
        "outcome_status": joined.status,
        "partial": joined.partial,
        "file": file,
        "title": title,
    }


def _read_gemini_record(path: Path, ticket: int, phase: str) -> dict | None:
    """The record at `path` when it is readable and agrees with its file name's ticket and phase
    and carries an int exit status, else None."""
    try:
        rec = json.loads(path.read_text())
    except (ValueError, OSError):
        return None
    if (
        isinstance(rec, dict)
        and isinstance(rec.get("status"), int)
        and not isinstance(rec["status"], bool)
        and rec.get("ticket") == ticket
        and rec.get("phase") == phase
    ):
        return rec
    return None


def _join_gemini_finding(
    labels: tuple,
    groups: list[str],
    state: _RepoHarvest,
    credited: dict[tuple, str],
    stem: str,
    row_mappings: list[Mapping],
) -> Joined:
    """The outcome one Gemini finding takes from the dispositions: a whole `gemini-gate-<label>` id
    or its two halves, credited to this record alone. No line, two labels naming it, or a line
    another finding already took is `unknown`."""
    # (label, group, the dispositions ids it takes): a whole id, or the two halves of a split one.
    hits = []
    for label in labels:
        fid = f"{GATE_TYPE}-{label}"
        for g in groups:
            if fid in state.dispositions[g]:
                hits.append((label, g, (fid,)))
            elif (
                fid + "a" in state.dispositions[g] or fid + "b" in state.dispositions[g]
            ):
                hits.append((label, g, (fid + "a", fid + "b")))
    if not hits:
        return Joined.unknown(
            f"no dispositions line {GATE_TYPE}-{labels[0]} or -{labels[1]}"
        )
    if len(hits) > 1:
        return Joined.unknown(
            f"labels {' and '.join(h[0] for h in hits)} both name this finding"
        )
    label, g, ids = hits[0]
    taken = [i for i in ids if (g, i) in credited]
    if taken:
        return Joined.unknown(f"{taken[0]} already credits {credited[(g, taken[0])]}")
    credited.update({(g, i): stem for i in ids})
    state.joined.update((g, i) for i in ids)
    outcome = (
        normalise_outcome(state.dispositions[g][ids[0]])
        if len(ids) == 1
        else _split_outcome(f"{GATE_TYPE}-{label}", state.dispositions[g])
    )
    if not label.isdigit():
        state.facts.tally(
            Mapping(f"gemini label {label[0]}<k>", "k-th finding of that severity"),
            row_mappings,
        )
    state.facts.tally(outcome.mapping, row_mappings)
    return outcome


def harvest_gemini(
    repo_dir: Path, repo: str, names: list[str], state: _RepoHarvest
) -> list[dict]:
    """One row per `gemini-adversarial-<n>-<phase>.json` in a repo's cache directory. Findings
    come from the `.out`, outcomes from `gemini-gate-<label>` lines of the ticket's own
    dispositions sidecar, or from its two halves `<id>a` and `<id>b` (`_split_outcome`); the PR
    body's prose is not read. A finding with no such line is `unknown`. A line credits one
    finding: a second claimant is `unknown`. A record with a non-zero status is a refusal: no
    findings, never a pass that found nothing."""
    rows = []
    credited: dict[tuple, str] = {}
    for name in sorted(names):
        m = re.fullmatch(r"gemini-adversarial-(\d+)-(.+)\.json", name)
        if not m:
            continue
        where = f"{repo_dir.name}/{name}"
        rec = _read_gemini_record(repo_dir / name, int(m.group(1)), m.group(2))
        if rec is None:
            state.facts.skipped.append(
                f"{where}: record is unreadable or disagrees with its file name"
            )
            continue
        if rec["phase"] != _GEMINI_PHASE:
            state.facts.unharvested.append(
                f"{where} (phase {rec['phase']!r} has no review type)"
            )
            continue
        row_mappings: list[Mapping] = []
        ticket, stem = rec["ticket"], name.removesuffix(".json")
        out_path = repo_dir / (stem + ".out")
        out = out_path.read_text(errors="replace") if out_path.exists() else None
        sources = [where] + ([f"{repo_dir.name}/{stem}.out"] if out is not None else [])
        own_keys = {"exit_status": rec["status"], **_session_tokens(rec)}
        findings: list[dict] = []
        parsed, fstatus = _gemini_run_status(rec["status"], out)
        if fstatus["status"] == "refused":
            own_keys["refusal"] = fstatus["reason"]
        else:
            groups = _ticket_groups(state.dispositions, ticket)
            for k, (f, labels) in enumerate(
                zip(parsed or [], _gemini_labels(parsed or []), strict=True), 1
            ):
                joined_outcome = _join_gemini_finding(
                    labels, groups, state, credited, stem, row_mappings
                )
                findings.append(
                    _finding_entry(
                        f"{GATE_TYPE}-{k}",
                        f["severity"],
                        joined_outcome,
                        f["file"],
                        f["title"],
                    )
                )
            if findings:
                sources += [f"{repo_dir.name}/dispositions-{g}.jsonl" for g in groups]
        rows.append(
            new_row(
                f"{repo}/{ticket}/{GATE_TYPE}/1/{stem}",
                repo,
                [ticket],
                GATE_TYPE,
                1,
                stem,
                findings,
                fstatus,
                sources,
                cost={
                    "tokens": dict(_GEMINI_TOKENS),
                    "wall_clock": _gemini_wall(rec),
                    "usage_delta": _usage_delta(
                        rec.get("usage_before"), rec.get("usage_after")
                    ),
                },
                mappings=row_mappings,
                own_keys=own_keys,
            )
        )
    return rows


def _claim_row_id(
    seen: set[str],
    repo_dir: str,
    repo: str,
    ticket,
    row_type: str,
    rnd: int,
    run_id: str,
) -> tuple[str, str]:
    """(row id, run id) of a new row, claimed in `seen`. Two cache directories the alias fold
    puts on one repo can name one run alike: the later one's run id carries its directory."""
    row_id = f"{repo}/{ticket}/{row_type}/{rnd}/{run_id}"
    if row_id in seen:
        run_id = f"{repo_dir}:{run_id}"
        row_id = f"{repo}/{ticket}/{row_type}/{rnd}/{run_id}"
    seen.add(row_id)
    return row_id, run_id


def _select_pairs(cache: Path, only: tuple[str, int] | None) -> list[tuple[str, str]]:
    """Every (cache directory, file name) a harvest reads; `only` narrows to one repo's ticket."""
    pairs = find_sidecar_files(cache)  # FileNotFoundError when the cache is missing
    gemini_pairs = find_gemini_records(cache)
    if only:
        gemini_pairs = [
            (d, n)
            for d, n in gemini_pairs
            if fold_repo(d) == fold_repo(only[0])
            and re.fullmatch(rf"gemini-adversarial-{only[1]}-.+\.json", n)
        ]
    if not pairs and not gemini_pairs:
        raise ValueError(
            f"no findings or dispositions sidecars or Gemini records under {cache}"
        )
    if only:  # a cache directory name is literal; only a transcript's project directory loses `_` and `.`
        pairs = [
            (d, n)
            for d, n in pairs
            if fold_repo(d) == fold_repo(only[0]) and only[1] in _name_tickets(n)
        ]
    return pairs + gemini_pairs


def _read_dispositions(
    cache: Path, repo_dir: str, names: list[str], facts: HarvestFacts
) -> dict[str, dict[str, dict]]:
    """Pass 1: each `dispositions-<group>.jsonl` of one cache directory, as {group: {id: line}}."""
    dispositions: dict[str, dict[str, dict]] = {}
    for name in sorted(names):
        if not name.startswith("dispositions-"):
            continue
        group = _dispositions_group(name)
        if group is None:
            facts.unharvested.append(f"{repo_dir}/{name}")
            continue
        table: dict[str, dict] = {}
        for d in _read_sidecar(cache / repo_dir / name, facts.skipped)[0]:
            if not isinstance(d.get("id"), str):
                facts.skipped.append(
                    f"{repo_dir}/{name}: disposition without a string id"
                )
            elif d["id"] in table:
                facts.skipped.append(
                    f"{repo_dir}/{name}: duplicate disposition id {d['id']} (the later line wins)"
                )
                table[d["id"]] = d
            else:
                table[d["id"]] = d
        dispositions[group] = table
    return dispositions


def _findings_file_status(raw_findings: list, lost: int) -> dict:
    if lost:
        return {
            "status": "unknown",
            "reason": f"{lost} unreadable line(s) in the sidecar",
        }
    if not raw_findings:
        return {
            "status": "unknown",
            "reason": "sidecar is empty: nothing found, or nothing written",
        }
    return {"status": "known"}


def _harvest_findings_file(
    cache: Path,
    repo_dir: str,
    repo: str,
    name: str,
    parsed: tuple,
    state: _RepoHarvest,
    seen_ids: set[str],
) -> list[dict]:
    """Pass 2: the rows of one `findings-*` sidecar, one per (type, round) its finding ids name,
    each finding joined to its disposition."""
    axis, group, name_round = parsed
    tickets = [int(t) for t in group.split("-")]
    # A mapping the file name carries is every row's of this file, and counted once.
    file_mappings = (
        [Mapping("verify", "verification (axis in filename)")]
        if axis == "verify"
        else []
    )
    state.facts.mappings.update(file_mappings)
    base = "verification" if axis in ("verify", "verification") else axis
    path = cache / repo_dir / name
    raw_findings, lost = _read_sidecar(path, state.facts.skipped)
    by_type: dict[tuple[str, int], list] = {(base, name_round): []}
    file_dispositions = state.dispositions.get(group)
    row_mappings: dict[tuple[str, int], list] = {}
    for raw in raw_findings:
        if not all(
            isinstance(raw.get(k), str) and raw[k]
            for k in ("id", "severity", "file", "title")
        ):
            state.facts.skipped.append(
                f"{repo_dir}/{name}: finding without id/severity/file/title"
            )
            lost += 1
            continue
        if (group, raw["id"]) in state.seen_finding_ids:
            state.facts.skipped.append(
                f"{repo_dir}/{name}: duplicate finding id {raw['id']} for ticket {group} "
                "(both kept; they join the same disposition)"
            )
        state.seen_finding_ids.add((group, raw["id"]))
        row_type = (
            "over-engineering"
            if base == "standards" and _OE_ID_RE.match(raw["id"])
            else base
        )
        rm = _ROUND_ID_RE.match(raw["id"])
        key = (row_type, int(rm.group(1)) if rm else name_round)
        if file_dispositions is None:
            joined_outcome = Joined.unknown(f"no dispositions file for ticket {group}")
        elif raw["id"] not in file_dispositions:
            joined_outcome = Joined.unknown(f"no disposition line for {raw['id']}")
        else:
            state.joined.add((group, raw["id"]))
            joined_outcome = normalise_outcome(file_dispositions[raw["id"]])
        state.facts.tally(joined_outcome.mapping, row_mappings.setdefault(key, []))
        by_type.setdefault(key, []).append(
            _finding_entry(
                raw["id"], raw["severity"], joined_outcome, raw["file"], raw["title"]
            )
        )
    # A file named for round 1 whose every id says round 2 holds no round-1 run.
    base_key = (base, name_round)
    other_rounds = [row_key[1] for row_key in by_type if row_key != base_key]
    if not by_type[base_key] and other_rounds and name_round not in other_rounds:
        del by_type[base_key]
    findings_status = _findings_file_status(raw_findings, lost)
    rows = []
    for (row_type, rnd), findings in by_type.items():
        row_id, run_id = _claim_row_id(
            seen_ids, repo_dir, repo, tickets[0], row_type, rnd, path.stem
        )
        sources = [f"{repo_dir}/{name}"]
        if file_dispositions is not None:
            sources.append(f"{repo_dir}/dispositions-{group}.jsonl")
        rows.append(
            new_row(
                row_id,
                repo,
                tickets,
                row_type,
                rnd,
                run_id,
                findings,
                findings_status,
                sources,
                mappings=file_mappings + row_mappings.get((row_type, rnd), []),
            )
        )
    return rows


def harvest_cache(
    cache: Path,
    transcripts: Path | None,
    missing: str | None = None,
    only: tuple[str, int] | None = None,
    held: dict[str, str] | None = None,
) -> tuple[list[dict], dict]:
    """(rows, review-file facts) for a whole cache tree. `transcripts` is the tree the
    Claude reviewers' cost is read from; None means there is none, for the reason `missing`.
    `only` is (repo, ticket): harvest just that ticket's sidecars and transcripts, which is
    what `append` does, so its rows are the ones a full harvest writes. `held` maps each
    transcript an appended row already counts to that row's id: no other row is costed from it
    Three passes per cache directory: dispositions, findings files, Gemini records; then the
    transcripts cost the rows."""
    pairs = _select_pairs(cache, only)
    by_repo: dict[str, list[str]] = {}
    for repo_dir, name in pairs:
        by_repo.setdefault(repo_dir, []).append(name)
    rows: list[dict] = []
    gemini_rows: list[
        dict
    ] = []  # costed from their own records, so kept out of the transcript join
    seen_ids: set[str] = set()
    facts = HarvestFacts()
    orphans: list[str] = []
    for repo_dir in sorted(by_repo):
        repo = fold_repo(repo_dir)
        dispositions = _read_dispositions(cache, repo_dir, by_repo[repo_dir], facts)
        state = _RepoHarvest(dispositions, facts)
        for name in sorted(by_repo[repo_dir]):
            if not name.startswith("findings-"):
                continue
            parsed = findings_name(name)
            if parsed is None:
                facts.unharvested.append(f"{repo_dir}/{name}")
                continue
            rows += _harvest_findings_file(
                cache, repo_dir, repo, name, parsed, state, seen_ids
            )
        for r in harvest_gemini(cache / repo_dir, repo, by_repo[repo_dir], state):
            r["row_id"], r["run_id"] = _claim_row_id(
                seen_ids,
                repo_dir,
                repo,
                r["ticket"],
                r["type"],
                r["round"],
                r["run_id"],
            )
            gemini_rows.append(r)
        for group, table in sorted(dispositions.items()):
            orphans.extend(
                f"{repo_dir} #{group} `{fid}` ({table[fid].get('outcome')})"
                for fid in sorted(table)
                if (group, fid) not in state.joined
            )
    wanted = {t for r in rows for t in r["tickets"]} if only else None
    runs, unattributed, ignored = (
        read_transcripts(transcripts, wanted) if transcripts else ([], [], 0)
    )
    if only:  # a ticket number repeats across repos
        runs = [
            r
            for r in runs
            if _norm_repo(fold_repo(r["repo"])) == _norm_repo(fold_repo(only[0]))
        ]
    new_rows, listed = attach_costs(rows, runs, missing, held)
    rows += new_rows + gemini_rows
    rows.sort(key=lambda r: r["row_id"])
    matches: list[dict] = []
    restatements: list[dict] = []
    mark_overlap(rows, matches, restatements)
    return rows, {
        **listed,
        "restatements": restatements,
        "unattributed": sorted(unattributed),
        "ignored": ignored,
        "mappings": facts.mappings,
        "unmapped": facts.unmapped,
        "matches": matches,
        "orphans": sorted(set(orphans)),
        "skipped": sorted(set(facts.skipped)),
        "unharvested": sorted(facts.unharvested),
    }


def review_file_text(facts: dict) -> str:
    def table(counter):
        return (
            "\n".join(
                f"- `{k.source}` -> {k.to}: {n}" for k, n in sorted(counter.items())
            )
            or "- none"
        )

    def bullets(items):
        return "\n".join(f"- {i}" for i in items) or "- none"

    def match_lines(found):
        return (
            "\n".join(
                f'- {m["repo"]} #{m["ticket"]} `{m["file"]}`: {m["a"].type} {m["a"].id} "{m["a"].title}"'
                f' = {m["b"].type} {m["b"].id} "{m["b"].title}"'
                for m in sorted(
                    found, key=lambda m: (m["repo"], m["ticket"], m["a"], m["b"])
                )
            )
            or "- none"
        )

    matches = match_lines(facts["matches"])
    return "\n".join(
        [
            "# Review ledger harvest: review file",
            "",
            "## Label mappings applied",
            table(facts["mappings"]),
            "",
            "## Unmapped values",
            table(facts["unmapped"]),
            "",
            f"## Overlap matches ({len(facts['matches'])})",
            f"Rule: same file, and the word sets of the two normalised titles overlap by at least "
            f"{TITLE_MATCH_JACCARD} (Jaccard); matches chain transitively; findings group by ticket.",
            matches,
            "",
            f"## Verification restatements ({len(facts['restatements'])})",
            "A verification finding matching another reviewer's finding (same rule) is a restatement: it earns no "
            "credit and leaves that finding unique (ruling 8).",
            match_lines(facts["restatements"]),
            "",
            "## Dispositions with no finding",
            bullets(facts["orphans"]),
            "",
            "## Sidecars not harvested (file name off the harvested patterns)",
            bullets(facts["unharvested"]),
            "",
            "## Skipped lines and duplicates",
            bullets(facts["skipped"]),
            "",
            "## Rows with more than one transcript",
            "Summed. Two or more can be a retried reviewer, or a transcript joined to the wrong row.",
            bullets(facts["multi"]),
            "",
            "## Transcripts behind a key several sidecar rows share",
            "Not summed into any row: which sidecar row a transcript belongs to cannot be told.",
            bullets(facts["shared"]),
            "",
            "## Transcripts not attributed",
            f"{facts['ignored']} transcript(s) of other agent types were out of scope and are not listed.",
            bullets(facts["unattributed"]),
            "",
        ]
    )


CORRECTION_TYPE = "correction"


def check_row_type(row: dict, where: str) -> None:
    """Raise ValueError naming a row type this reader does not know: skipped, the row would read
    as a review that never ran."""
    row_type = row.get("type")
    if row_type in (*REVIEW_TYPES, CORRECTION_TYPE, DISPOSITION_TYPE):
        return
    hint = (
        f" (a {ARCHIVED_NAME} row: `review_ledger.py migrate` archives it)"
        if str(row_type).startswith(ARCHIVED_PREFIX)
        else ""
    )
    raise ValueError(f"{where}: unknown row type {row_type!r}{hint}")


def read_ledger_raw(path: Path) -> list[dict]:
    """Every line of a ledger as written, correction rows included; a line that is not a JSON
    object fails loud, since the ledger also holds rows no harvest can rebuild. Only the writer
    (`update_ledger`) and `correct` read this; every other reader wants `read_ledger`."""
    rows = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}:{n}: not valid JSON ({e})") from e
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{n}: not a JSON object")
        check_row_type(row, f"{path}:{n}")
        rows.append(row)
    return rows


def row_digest(row: dict) -> str:
    """The sha256 of a row as written: what a correction is made against."""
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def check_correctable(target: dict | None, row_id: str) -> None:
    """Raise ValueError unless `target` is a mutation row: the one rule of what a correction can
    name, shared by the writer (`cmd_correct`) and the reader (`fold_corrections`)."""
    if target is None:
        raise ValueError(f"no row {row_id} in the ledger")
    if target.get("type") not in MUTATION_TYPES:
        raise ValueError(
            f"{row_id} is a {target.get('type')} row; only a mutation row's outcome is corrected"
        )


def fold_corrections(rows: list[dict]) -> list[dict]:
    """The ledger as every reader sees it, worker dispositions folded in too: a
    `worker-disposition` row becomes its worker-mutation row's `disposition` (the
    highest-numbered wins), and one naming anything else raises ValueError, never dropped.
    Each `correction` row supersedes the mutation row
    it names by id, the highest-numbered correction of a row winning. The superseded row's
    outcome is replaced and the row keeps a `corrected` note; the correction rows themselves are
    not returned. A correction applies only to the row as it stood when it was written
    (`target_sha256`): a mutation re-run under the same id replaces that row, and a correction
    made against the old one is listed in the new row's `stale_corrections` and changes nothing,
    since the new run's outcome is the newer fact. A correction whose target is absent, is not a
    mutation row or carries an outcome no mutation has raises ValueError, never reads as nothing:
    the false row would then stand unnoticed."""
    held = {
        r.get("row_id"): r
        for r in rows
        if r.get("type") not in (CORRECTION_TYPE, DISPOSITION_TYPE)
    }
    latest: dict[str, dict] = {}
    stale: dict[str, list[str]] = {}
    for c in rows:
        if c.get("type") != CORRECTION_TYPE:
            continue
        try:
            check_correctable(held.get(c.get("corrects")), c.get("corrects"))
        except ValueError as e:
            raise ValueError(f"correction {c.get('row_id')}: {e}") from None
        if c.get("outcome") not in MUTATION_OUTCOMES:
            raise ValueError(
                f"correction {c.get('row_id')} has outcome {c.get('outcome')!r}, "
                f"not one of {', '.join(MUTATION_OUTCOMES)}"
            )
        if c.get("target_sha256") != row_digest(held[c["corrects"]]):
            stale.setdefault(c["corrects"], []).append(c["row_id"])
        elif c["corrects"] not in latest or c.get("seq", 0) >= latest[
            c["corrects"]
        ].get("seq", 0):
            latest[c["corrects"]] = c
    disposed: dict[str, dict] = {}
    for d in rows:
        if (
            d.get("type") == DISPOSITION_TYPE
            and (held.get(d.get("disposes")) or {}).get("type") != "worker-mutation"
        ):
            raise ValueError(
                f"disposition {d.get('row_id')} names {d.get('disposes')!r}, which is not a worker-mutation row"
            )
        if d.get("type") == DISPOSITION_TYPE and (
            d["disposes"] not in disposed
            or d.get("seq", 0) >= disposed[d["disposes"]].get("seq", 0)
        ):
            disposed[d["disposes"]] = d
    folded = []
    for r in rows:
        if r.get("type") in (CORRECTION_TYPE, DISPOSITION_TYPE):
            continue
        if d := disposed.get(r.get("row_id")):
            r = {
                **r,
                "disposition": {
                    "status": "known",
                    "disposition": d["disposition"],
                    "reason": d["reason"],
                    "sha": d.get("sha"),
                },
            }
        won = latest.get(r.get("row_id"))
        if won:
            r = {
                **r,
                "outcome": won["outcome"],
                "corrected": {
                    "from": r.get("outcome"),
                    "by": won["row_id"],
                    "reason": won.get("reason"),
                },
                "failing_test": _unknown_field(
                    f"the outcome was corrected to {won['outcome']} after the row was written"
                ),
            }
        if r.get("row_id") in stale:
            r = {**r, "stale_corrections": stale[r["row_id"]]}
        folded.append(r)
    return folded


MAX_WALL_SECONDS = 86_400  # one day: no review or mutation runs that long (#2113)


def bound_wall_clock(rows: list[dict]) -> list[dict]:
    """`rows` with any known wall clock over `MAX_WALL_SECONDS` served as `unknown`, with the
    reason: a value that large is a timestamp written where a duration belongs (#2113), and a
    sum over it is wrong. The ledger file is not edited (#1658)."""
    bounded = []
    for r in rows:
        wall = (r.get("cost") or {}).get("wall_clock")
        if (
            isinstance(wall, dict)
            and wall.get("status") == "known"
            and isinstance(wall.get("seconds"), (int, float))
            and wall["seconds"] > MAX_WALL_SECONDS
        ):
            why = (
                f"recorded {wall['seconds']}s, over the {MAX_WALL_SECONDS}s bound: "
                "likely a timestamp written as a duration; not summed"
            )
            r = {
                **r,
                "cost": {
                    **r["cost"],
                    "wall_clock": {"status": "unknown", "reason": why},
                },
            }
        bounded.append(r)
    return bounded


def read_ledger(path: Path) -> list[dict]:
    """The rows every reader of the ledger sees: `read_ledger_raw` with corrections folded in
    (`fold_corrections`) and an over-bound wall clock served as unknown (`bound_wall_clock`)."""
    return [
        with_mutation_fields(r)
        for r in bound_wall_clock(fold_corrections(read_ledger_raw(path)))
    ]


@contextmanager
def _ledger_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _replace(path: Path, data: bytes) -> None:
    """Put `data` at `path` whole: a reader sees the old file or the new one."""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def update_ledger(path: Path, change) -> None:
    """The one writer of rows: `change` edits {row_id: row} in place, under a lock, and the
    result replaces the file whole. `harvest` and `append` both come through here because three
    reviewers finish together and a harvest can overlap them; two plain read-modify-writes lose a row.
    A ledger that is not valid JSON, or holds an unknown row type, raises ValueError and is left
    as found."""
    with _ledger_lock(path):
        rows = {r["row_id"]: r for r in read_ledger_raw(path)} if path.exists() else {}
        change(rows)
        _replace(
            path,
            "".join(
                json.dumps(rows[k], sort_keys=True) + "\n" for k in sorted(rows)
            ).encode(),
        )


def archive_retired_rows(path: Path) -> tuple[int, Path]:
    """Move every ARCHIVED_PREFIX line of the ledger at `path` into the archive beside it, as the bytes
    it holds, under the writer's lock; (lines moved, archive). The archive is written first, so a
    run that dies between the two writes loses nothing, and its rerun adds no line the archive
    already holds. A line that is not a JSON object raises ValueError with nothing written."""
    archive = path.with_name(f"{path.stem}.{ARCHIVED_PREFIX}archive{path.suffix}")
    with _ledger_lock(path):
        kept, moved = [], []
        for n, line in enumerate(io.BytesIO(path.read_bytes()), 1):
            if not line.strip():
                kept.append(line)
                continue
            try:
                row = json.loads(line)
            except ValueError as e:
                raise ValueError(f"{path}:{n}: not valid JSON ({e})") from e
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{n}: not a JSON object")
            old = str(row.get("type")).startswith(ARCHIVED_PREFIX)
            (moved if old else kept).append(line)
        if moved:
            held = archive.read_bytes() if archive.exists() else b""
            if held and not held.endswith(b"\n"):
                held += b"\n"
            seen = {line.rstrip(b"\n") for line in io.BytesIO(held)}
            new = [m.rstrip(b"\n") for m in moved]
            _replace(archive, held + b"".join(m + b"\n" for m in new if m not in seen))
            _replace(path, b"".join(kept))
    return len(moved), archive


def cmd_migrate(args) -> int:
    try:
        if not args.ledger.exists():
            raise ValueError(f"no ledger at {args.ledger}")
        moved, archive = archive_retired_rows(args.ledger)
    except (OSError, ValueError) as e:
        print(f"review_ledger migrate: {e}", file=sys.stderr)
        return 2
    print(f"moved {moved} {ARCHIVED_NAME} row(s) from {args.ledger} to {archive}")
    return 0


def rescore(ledger: dict, ticket: tuple, matches: list | None = None) -> None:
    """Re-split overlap credit across every reviewer row of one (repo, ticket) in the ledger,
    appending each cross-reviewer match to `matches`. Only rows of reviewer types, Gemini
    included: a mutation row is not ours to re-score."""
    mark_overlap(
        [
            r
            for r in ledger.values()
            if (r.get("repo"), r.get("ticket")) == ticket
            and (r.get("type") in REVIEWER_TYPES or is_gemini(r.get("type")))
        ],
        [] if matches is None else matches,
        [],
    )


def _known(field) -> bool:
    return isinstance(field, dict) and field.get("status") == "known"


def _keep_known(old: dict, new: dict) -> dict:
    """`new`, a harvest's rebuild of the row `old` that `append` wrote, kept `append`. When the
    rebuild read every source `old` counted, its known cost fields and model win, since it may
    also hold a retry or a transcript that grew after the append; otherwise `old`'s known
    ones win. `old`'s findings, or a finding's outcome with the label mappings, fill in what `new`
    reads as unknown."""
    complete = set(old["status"]["sources"]) <= set(new["status"]["sources"])
    status = {
        **new["status"],
        "fields": dict(new["status"]["fields"]),
        "sources": list(
            dict.fromkeys(new["status"]["sources"] + old["status"]["sources"])
        ),
    }
    if _known(_findings_field(old)) and not _known(_findings_field(new)):
        # The findings source itself is gone (a Gemini `.out` pruned before its record): keep them whole.
        findings = old["findings"]
        status["fields"]["findings"], status["mappings"] = (
            _findings_field(old),
            old["status"]["mappings"],
        )
    else:
        known_outcomes = {
            f["id"]: f for f in old.get("findings", []) if f.get("outcome") != "unknown"
        }
        findings = [
            {
                **f,
                **{
                    k: known_outcomes[f["id"]][k]
                    for k in ("outcome", "outcome_status", "partial")
                },
            }
            if f["outcome"] == "unknown" and f["id"] in known_outcomes
            else f
            for f in new["findings"]
        ]
        if findings != new["findings"]:
            # One dispositions sidecar serves the whole ticket, so a restored outcome means the rebuild
            # joined none and mapped no label: the labels mapped are the ones `old` recorded.
            status["mappings"] = old["status"]["mappings"]
    # A rebuild can read fewer transcripts than append summed, or one from a round whose sidecar is gone.
    kept_cost = {
        k: v
        for k, v in (old.get("cost") or {}).items()
        if _known(v) and not (complete and _known(new["cost"].get(k)))
    }
    row = {
        **new,
        "origin": "append",
        "status": status,
        "findings": findings,
        "cost": {**new["cost"], **kept_cost},
    }
    # The hash dates the row to the sidecar `append` read; a rebuild must not re-date it to a rewritten one.
    if old.get("sidecar_sha256"):
        row["sidecar_sha256"] = old["sidecar_sha256"]
    if old.get("model") and not (complete and new.get("model")):
        row["model"], status["fields"]["model"] = (
            old["model"],
            old["status"]["fields"]["model"],
        )
    return row


def merge_harvest(ledger: dict, rows: list[dict]) -> tuple[int, list[dict]]:
    """Replace every earlier harvest row with `rows`, never losing a row `append` wrote: the
    review cache is pruned after 14 days, so a later harvest may have nothing to rebuild it
    from. A rebuilt appended row stays `append`, so that later harvest keeps it, re-splitting only
    its overlap credit. Returns (rows written, the overlap matches of every ticket an appended row is on)."""
    for k in [k for k, r in ledger.items() if r.get("origin") == "harvest"]:
        del ledger[k]
    written, matches = 0, []
    for r in rows:
        old = ledger.get(r["row_id"])
        if old and old.get("origin") == "append":
            # A refusal is the controller's ruling on a run, which the record alone does not say: keep it.
            if not old.get("refusal"):
                ledger[r["row_id"]], written = _keep_known(old, r), written + 1
        else:
            ledger[r["row_id"]], written = r, written + 1
    # A ticket's harvested findings were scored without its appended rows the harvest could not rebuild.
    for ticket in {
        (r.get("repo"), r.get("ticket"))
        for r in ledger.values()
        if r.get("origin") == "append"
    }:
        rescore(ledger, ticket, matches)
    return written, matches


def _match_key(m: dict) -> tuple:
    """One overlap match, whichever of its two findings `mark_overlap` met first."""
    return m["repo"], m["ticket"], frozenset((m["a"], m["b"]))


def cmd_harvest(args) -> int:
    try:
        transcripts, missing = args.transcripts, None
        if transcripts is None:
            transcripts = DEFAULT_TRANSCRIPTS
            if not transcripts.is_dir():
                transcripts, missing = (
                    None,
                    f"transcripts tree not found: {DEFAULT_TRANSCRIPTS}",
                )
        elif not transcripts.is_dir():
            raise FileNotFoundError(f"transcripts tree not found: {transcripts}")
        merged = []

        def harvest_into(ledger: dict) -> None:
            # Under the ledger's lock, so no append lands between reading what is held and the merge.
            # A transcript an appended row holds is counted there, whichever row it would join here.
            held = {
                s: r["row_id"]
                for r in ledger.values()
                if r.get("origin") == "append"
                for s in r.get("status", {}).get("sources", [])
            }
            rows, facts = harvest_cache(args.cache, transcripts, missing, held=held)
            merged.append((facts, *merge_harvest(ledger, rows)))

        update_ledger(args.ledger, harvest_into)
        facts, written, rescored = merged[0]
        seen = {_match_key(m) for m in facts["matches"]}
        for m in rescored:  # a match with an appended row the harvest could not rebuild
            if _match_key(m) not in seen:
                seen.add(_match_key(m))
                facts["matches"].append(m)
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger: {e}", file=sys.stderr)
        return 2
    review = args.review_file or args.ledger.with_suffix(".review.md")
    review.write_text(review_file_text(facts))
    print(
        f"harvested {written} rows into {args.ledger}; {sum(facts['unmapped'].values())} unmapped values, "
        f"{len(facts['matches'])} overlap matches, {len(facts['unharvested'])} sidecars not harvested, "
        f"{len(facts['skipped'])} skipped lines or duplicates, "
        f"{len(facts['unattributed'])} transcripts not attributed, listed in {review}"
    )
    return 0


APPEND_TYPES = ("standards", "spec", "correctness", "verification")
# The reviews a caller may switch off and record as skipped (the ablation): the axes, not the
# verification pass, which no worker runs any more.
SKIPPABLE_AXES = ("standards", "spec", "correctness")
# The reviews whose row is kept when its cost cannot be attributed.
AXIS_TYPES = ("standards", "spec", "correctness")
REVIEWER_TYPES = (*APPEND_TYPES, "over-engineering")
MUTATION_OUTCOMES = ("red", "green", "unknown")
# A mutant killed at its time limit (#1854): the status file says `red (timeout)`; the row's
# outcome is `red`, and `timeout: true` records why.
TIMEOUT_WORD = "red (timeout)"
_MUTATION_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
# What a worker does with a green of its own mutation (#2114), and the row type that records it.
DISPOSITION_TYPE = "worker-disposition"
DISPOSITIONS = ("strengthened", "rewrote", "accepted")
_PREDATES = "row written before #2114 recorded this"
_NO_DISPOSITION = "no disposition recorded for this green"
# A red whose output says the module never loaded (defect class 3): not the assertion.
# Wider than witness-check.sh's Python pattern on purpose (its header says why).
_LOAD_FAILURE_RE = re.compile(
    r"ERROR collecting|ModuleNotFoundError|ImportError|SyntaxError|ERR_MODULE_NOT_FOUND|Cannot find (?:module|package)"
)
# One pattern per runner whose failing-test line the repo's suites print; the first match wins.
_FAILING_TEST_RES = (
    re.compile(r"^FAILED (\S+)", re.M),  # pytest
    re.compile(r"^not ok \d+ - (.+)$", re.M),  # TAP
    re.compile(r"^\s*[\u2716\u2718] (.+?)(?: \(\d.*)?$", re.M),  # node:test
    re.compile(r"^--- FAIL: (\S+)", re.M),  # go test
    re.compile(r"^test (\S+) \.\.\. FAILED$", re.M),  # cargo
    re.compile(r"^FAIL: (.+)$", re.M),  # this repo's shell suites
)


def _unknown_field(reason: str) -> dict:
    return {"status": "unknown", "reason": reason}


def failing_test_of(output: str | None, timed_out: bool = False) -> dict:
    """The failing test a red mutation's captured output names, as a status record: its `name`,
    or `unknown` with the reason. A red from a module that failed to load is told apart from an
    assertion by its reason, so it never reads as a test that caught the mutation."""
    if output is None:
        return _unknown_field("no --output-file was given")
    # A load failure anywhere in the output wins over a test line: a module that failed to load
    # makes every test in it fail, and that red says nothing about the test's own assertion.
    if _LOAD_FAILURE_RE.search(output):
        return _unknown_field(
            "import or collection error in the output, not an assertion"
        )
    for pat in _FAILING_TEST_RES:
        if m := pat.search(output):
            return {"status": "known", "name": m.group(1).strip()}
    if timed_out:
        return _unknown_field("killed at the time limit before any test named itself")
    return _unknown_field("the output names no failing test")


def _failing_test_field(outcome: str, output: str | None, timed_out: bool) -> dict:
    """A new mutation row's `failing_test`: read from the output for a red, not-applicable for
    a green, unknown when the outcome is."""
    if outcome == "red":
        return failing_test_of(output, timed_out)
    if outcome == "green":
        return {"status": "not-applicable", "reason": "only a red names a failing test"}
    return _unknown_field("the mutation's outcome is unknown")


def _tokens_arg(text: str | None, row_type: str) -> dict:
    """A mutation row's token cost. Only a worker's mutation pass has its own (the others stay
    with the correctness reviewer); a worker row given none is `unknown`, never zero."""
    if row_type != "worker-mutation":
        return {
            "status": "not-applicable",
            "reason": "a mutation's tokens stay with the correctness reviewer, or with the worker for worker-mutation",
        }
    if text is None:
        return _unknown_field(
            "no --tokens reading was given for the worker's mutation pass"
        )
    parts = text.split(",")
    if len(parts) != len(TOKEN_KINDS) or not all(p.strip().isdigit() for p in parts):
        raise ValueError(
            f"--tokens takes {','.join(TOKEN_KINDS)} as {len(TOKEN_KINDS)} whole numbers, got {text!r}"
        )
    return {
        "status": "known",
        **{k: int(p) for k, p in zip(TOKEN_KINDS, parts, strict=True)},
    }


def with_mutation_fields(row: dict) -> dict:
    """A mutation row with the #2114 fields present: one written before them reads each as
    `unknown`, never empty or zero. A worker green with no disposition recorded reads `unknown`."""
    if row.get("type") not in MUTATION_TYPES:
        return row
    row = dict(row)
    predates = "target" not in row
    for f in ("target", "failing_test", "disposition"):
        row.setdefault(f, _unknown_field(_PREDATES))
    if predates and row["type"] == "worker-mutation":
        row["cost"] = {**row.get("cost", {}), "tokens": _unknown_field(_PREDATES)}
    if (
        row["type"] == "worker-mutation"
        and row.get("outcome") == "green"
        and row["disposition"].get("status") == "not-applicable"
    ):
        row["disposition"] = _unknown_field(_NO_DISPOSITION)
    return row


def _unknown_cost_why(row: dict) -> str | None:
    """Why a row cannot be appended: the cost source it was read from is missing or unreadable.
    A review axis is appended anyway with that cost `unknown` and its reason: the review ran,
    and `report` counts it beside the known costs, never as zero; dropping the row would hide
    the review. (An over-engineering row's cost is always inside its standards row's, so it
    is never unknown.)"""
    if row["type"] in AXIS_TYPES:
        return None
    for cost_field in ("tokens", "wall_clock"):
        c = row["cost"][cost_field]
        if c["status"] == "unknown":
            return f"cost source missing ({cost_field}): {c['reason']}"
    return None


def decode_status(text: str) -> str:
    """A status file's outcome: one of the words `red`, `green`, `unknown`. The witness-check
    recipe writes the word, the one home of the exit-status mapping; anything else, an empty
    file and a raw exit status included, is `unknown`, never a pass or a red."""
    word = text.strip()
    return word if word in MUTATION_OUTCOMES else "unknown"


def read_status(text: str) -> tuple[str, bool]:
    """A status file's (outcome, timed_out): the witness check writes `red (timeout)` for a
    mutant killed at its time limit (#1854), which is outcome `red` with `timeout: true`."""
    if text.strip() == TIMEOUT_WORD:
        return "red", True
    return decode_status(text), False


def cmd_append_mutation(args) -> int:
    """Write the one row of a mutation that just ran. Its outcome comes from a status file and
    nothing else (#1969: no hand-written outcome), its wall clock from `--seconds`; there is no
    cache or transcript to read."""
    try:
        if not args.mutation_id or not _MUTATION_ID_RE.fullmatch(args.mutation_id):
            raise ValueError(
                "a mutation row needs --mutation-id made of letters, digits, . - _"
            )
        if args.status_file is None:
            raise ValueError(
                "a mutation row needs --status-file, the witness check's status file for the id"
            )
        seconds = _finite_nonneg(args.seconds)
        if seconds is None:
            raise ValueError(
                "a mutation row needs --seconds, its wall clock as a finite number of seconds"
            )
        if seconds > MAX_WALL_SECONDS:
            raise ValueError(
                f"--seconds {args.seconds} is over the {MAX_WALL_SECONDS}s (one day) bound: "
                "it looks like a timestamp, not a duration; pass the run's elapsed seconds"
            )
        outcome, timed_out = read_status(args.status_file.read_text())
        if (args.mutated_file is None) != (args.old_sha256 is None):
            raise ValueError("--mutated-file and --old-sha256 go together")
        if args.old_sha256 is not None and not re.fullmatch(
            r"[0-9a-f]{64}", args.old_sha256
        ):
            raise ValueError(
                "--old-sha256 is the 64 hex digits of the --old text's sha256"
            )
        output = (
            args.output_file.read_text(errors="replace")
            if args.output_file is not None
            else None
        )
        if args.tokens is not None and args.type != "worker-mutation":
            raise ValueError("--tokens is for worker-mutation rows only")
        tokens = _tokens_arg(args.tokens, args.type)
    except (OSError, ValueError) as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    seconds = int(seconds) if seconds == int(seconds) else seconds
    repo = fold_repo(args.repo)
    row_id = f"{repo}/{args.ticket}/{args.type}/{args.round}/{args.mutation_id}"
    row = new_row(
        row_id,
        repo,
        [args.ticket],
        args.type,
        args.round,
        args.mutation_id,
        [],
        {"status": "not-applicable", "reason": "a mutation row holds no findings"},
        [],
        cost={
            "tokens": tokens,
            "wall_clock": {"status": "known", "seconds": seconds},
        },
        origin="append",
        own_keys={
            "mutation_id": args.mutation_id,
            "outcome": outcome,
            "target": (
                {
                    "status": "known",
                    "file": args.mutated_file,
                    "old_sha256": args.old_sha256,
                }
                if args.mutated_file is not None
                else _unknown_field(
                    "the mutation was given as a patch, or no target was passed"
                )
            ),
            "failing_test": _failing_test_field(outcome, output, timed_out),
            "disposition": (
                _unknown_field(_NO_DISPOSITION)
                if args.type == "worker-mutation" and outcome == "green"
                else {
                    "status": "not-applicable",
                    "reason": "only a worker's green is disposed",
                }
            ),
            **({"timeout": True} if timed_out else {}),
        },
    )
    try:
        update_ledger(args.ledger, lambda ledger: ledger.update({row_id: row}))
    except ValueError as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    print(f"appended 1 row to {args.ledger}: {row_id} ({outcome})")
    return 0


def _finite_nonneg(text) -> float | None:
    """`text` as a finite number of at least zero, or None."""
    try:
        x = float(text)
    except (TypeError, ValueError):
        return None
    return x if 0 <= x < float("inf") else None


def _parse_usage(text) -> tuple[tuple[float, int] | None, str]:
    """((percent, window reset time), why not) from one usage reading as `gemini-usage-gate.py
    --percent` prints it: `<percent> <resetsAt>`. The reset time names the window, so two
    readings of different windows are never subtracted."""
    parts = text.split() if isinstance(text, str) else []
    pct = _finite_nonneg(parts[0]) if len(parts) == 2 else None
    resets = _finite_nonneg(parts[1]) if len(parts) == 2 else None
    if pct is None or resets is None:
        return None, "missing" if text is None else f"unreadable {text!r}"
    return (pct, int(resets)), ""


def _usage_delta(before_text, after_text) -> dict:
    """The usage change of a pass in percentage points of the window both readings name, or
    `unknown` with the reason: a missing or failed reading on either side is never a zero, and
    neither is a pair from two windows, or a window that reset under the pass. A 0% before-reading
    names no window and is compared by percent alone."""
    (before, bwhy), (after, awhy) = _parse_usage(before_text), _parse_usage(after_text)
    if before is None or after is None:
        return {
            "status": "unknown",
            "reason": "; ".join(
                f"{name} reading {why}"
                for name, why in (("before", bwhy), ("after", awhy))
                if why
            ),
        }
    # A reading at 0% names no started window, so its `resetsAt` moves with the clock (#1552): it is
    # no evidence of a different window, and the pass's cost is what the after-reading shows.
    if before[0] > 0 and before[1] != after[1]:
        return {
            "status": "unknown",
            "before": before[0],
            "after": after[0],
            "reason": "the readings name different windows: the worst window changed or reset during the pass",
        }
    if after[0] < before[0]:
        return {
            "status": "unknown",
            "before": before[0],
            "after": after[0],
            "reason": f"usage fell from {before[0]:g} to {after[0]:g} within one window",
        }
    return {
        "status": "known",
        "before": before[0],
        "after": after[0],
        "delta": round(after[0] - before[0], 4),
    }


def cmd_append_gate(args) -> int:
    """Write the row of the Gemini pass that just ran, or of one that was skipped. A pass's row is
    what `harvest` writes for its record, usage change included: the record carries the two
    readings `implement/gemini-gate-run.py` took around the pass. `--refusal` marks a run the gate refused
    (raced, stale): it cost usage but its findings describe a diff the PR no longer has."""
    repo = fold_repo(args.repo)
    if args.skip_reason is not None:
        if (
            not args.skip_reason.strip()
            or args.refusal is not None
            or args.cache is not None
        ):
            print(
                "review_ledger append: --skip-reason is a non-empty reason, alone: a pass not launched has "
                "no record to read",
                file=sys.stderr,
            )
            return 2
        stem = f"gemini-skipped-{args.ticket}-{_GEMINI_PHASE}"
        mine = [
            new_row(
                f"{repo}/{args.ticket}/{args.type}/1/{stem}",
                repo,
                [args.ticket],
                args.type,
                1,
                stem,
                [],
                {"status": "skipped", "reason": args.skip_reason},
                [],
                cost=not_launched_cost("pass"),
                own_keys={"skip_reason": args.skip_reason},
            )
        ]
    else:
        try:
            rows, _ = harvest_cache(
                args.cache or REVIEWS_ROOT, None, only=(args.repo, args.ticket)
            )
        except (FileNotFoundError, ValueError) as e:
            print(f"review_ledger append: {e}", file=sys.stderr)
            return 2
        mine = [
            r
            for r in rows
            if r["type"] == args.type
            and r["run_id"].endswith(
                f"gemini-adversarial-{args.ticket}-{_GEMINI_PHASE}"
            )
        ]
        if len(mine) != 1:
            print(
                f"review_ledger append: {len(mine)} Gemini record(s) for {args.type} of {args.repo} #{args.ticket} "
                f"under {args.cache or REVIEWS_ROOT}: expected exactly one",
                file=sys.stderr,
            )
            return 2
        if args.refusal is not None:
            if not args.refusal.strip():
                print(
                    "review_ledger append: --refusal needs the reason", file=sys.stderr
                )
                return 2
            row = mine[0]
            row["findings"] = []
            _set_findings_field(row, {"status": "refused", "reason": args.refusal})
            row["refusal"] = args.refusal
    return _write_appended(args, mine)


def cmd_append_axis_skip(args) -> int:
    """Write the row of a review axis that was switched off for this PR (the ablation), so the
    escape measure can attribute a later bug to the missing review. It reads no cache and costs
    nothing: the run never started."""
    if not args.skip_reason.strip() or args.cache is not None or args.round != 1:
        print(
            "review_ledger append: --skip-reason is a non-empty reason, alone, round 1: an axis not run "
            "has no sidecar to read",
            file=sys.stderr,
        )
        return 2
    repo = fold_repo(args.repo)
    stem = f"axis-skipped-{args.ticket}-{args.type}"
    row = new_row(
        f"{repo}/{args.ticket}/{args.type}/1/{stem}",
        repo,
        [args.ticket],
        args.type,
        1,
        stem,
        [],
        {"status": "skipped", "reason": args.skip_reason},
        [],
        cost=not_launched_cost("review"),
        own_keys={"skip_reason": args.skip_reason},
    )
    return _write_appended(args, [row])


def cmd_append_audit(args) -> int:
    """Write the row of the weekly Gemini audit that just ran, or of one not launched. It covers many
    PRs and no one ticket, so it carries `prs` and `range` from its record in place of a ticket."""

    def refuse(why: str) -> int:
        print(f"review_ledger append: {AUDIT_TYPE}: {why}", file=sys.stderr)
        return 2

    if (args.record is None) == (args.skip_reason is None):
        return refuse("give exactly one of --record and --skip-reason")
    repo = fold_repo(args.repo)
    if args.skip_reason is not None:
        if not args.skip_reason.strip() or args.refusal is not None:
            return refuse(
                "--skip-reason is a non-empty reason, alone: an audit not launched has no record"
            )
        stem = f"gemini-audit-skipped-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}"
        row = new_row(
            f"{repo}/audit/{AUDIT_TYPE}/1/{stem}",
            repo,
            [],
            AUDIT_TYPE,
            1,
            stem,
            [],
            {"status": "skipped", "reason": args.skip_reason},
            [],
            cost=not_launched_cost("audit"),
            origin="append",
            own_keys={"skip_reason": args.skip_reason, "prs": [], "range": None},
        )
    else:
        try:
            rec = json.loads(args.record.read_text())
        except (OSError, ValueError) as e:
            return refuse(f"record {args.record}: {e}")
        if (
            not isinstance(rec, dict)
            or not isinstance(rec.get("prs"), list)
            or not all(isinstance(n, int) for n in rec["prs"])
            or not isinstance(rec.get("range"), str)
        ):
            return refuse(
                f"record {args.record} needs `prs`, a list of PR numbers, and `range`, a string"
            )
        findings = []
        out = args.record.with_suffix(".out")
        parsed, fstatus = _gemini_run_status(
            rec.get("status"),
            out.read_text(errors="replace") if out.is_file() else None,
        )
        if fstatus["status"] != "refused" and args.refusal is not None:
            if not args.refusal.strip():
                return refuse("--refusal needs the reason")
            parsed, fstatus = None, {"status": "refused", "reason": args.refusal}
        unconfirmed = Joined.unknown(
            "the controller confirms an audit finding by reading the code; not joined here"
        )
        for k, f in enumerate(parsed or [], 1):
            findings.append(
                {
                    **_finding_entry(
                        f"{AUDIT_TYPE}-{k}",
                        f["severity"],
                        unconfirmed,
                        f["file"],
                        f["title"],
                    ),
                    "overlap": "unique",
                    "k": 1,
                }
            )
        stem = args.record.stem
        row = new_row(
            f"{repo}/audit/{AUDIT_TYPE}/1/{stem}",
            repo,
            [],
            AUDIT_TYPE,
            1,
            stem,
            findings,
            fstatus,
            [str(args.record)],
            cost={
                "tokens": dict(_GEMINI_TOKENS),
                "wall_clock": _gemini_wall(rec),
                "usage_delta": _usage_delta(
                    rec.get("usage_before"), rec.get("usage_after")
                ),
            },
            origin="append",
            own_keys={
                "prs": rec["prs"],
                "range": rec["range"],
                **_session_tokens(rec),
                **({"refusal": args.refusal} if args.refusal else {}),
            },
        )
    try:
        update_ledger(args.ledger, lambda ledger: ledger.update({row["row_id"]: row}))
    except ValueError as e:
        return refuse(str(e))
    print(f"appended 1 row to {args.ledger}: {row['row_id']}")
    return 0


def _write_appended(args, mine: list[dict], refresh: list[dict] = ()) -> int:
    """Write `mine` whole. Each `refresh` row is a rebuild of the ledger row it shares a row id
    with, merged into it by `_keep_known` as a harvest would, and only into a row `append`
    wrote: the axis rows a verification pass finds already appended, whose outcomes were
    `unknown` until its dispositions existed."""
    ticket = (mine[0]["repo"], mine[0]["ticket"])

    def add_rows(ledger: dict) -> None:
        ledger.update({r["row_id"]: {**r, "origin": "append"} for r in mine})
        for r in refresh:
            old = ledger.get(r["row_id"])
            if old and old.get("origin") == "append":
                ledger[r["row_id"]] = _keep_known(old, r)
        # The ticket's other reviewers may have appended already: re-split credit across all of them.
        rescore(ledger, ticket)

    try:
        update_ledger(args.ledger, add_rows)
    except ValueError as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    print(
        f"appended {len(mine)} row(s) to {args.ledger}: {', '.join(r['row_id'] for r in mine)}"
    )
    return 0


def _harvest_for_append(args) -> list[dict]:
    """The rows a harvest writes for `args.repo` #`args.ticket`; FileNotFoundError when the
    transcripts tree is missing."""
    transcripts = args.transcripts or DEFAULT_TRANSCRIPTS
    if not transcripts.is_dir():
        raise FileNotFoundError(f"transcripts tree not found: {transcripts}")
    return harvest_cache(args.cache, transcripts, only=(args.repo, args.ticket))[0]


def _findings_source(row: dict) -> str | None:
    """The findings sidecar a row was harvested from, None when it has none."""
    return next(
        (x for x in row["status"]["sources"] if Path(x).name.startswith("findings-")),
        None,
    )


def _stamp_appended_rows(cache: Path, mine: list[dict]) -> str | None:
    """Refuse (return why) a row whose cost is unknown for a verification row; otherwise date each
    row to the sidecar it was appended for (#1555), so a later dispatch's gate can tell this wave's
    row from an earlier one's. None when every row is stamped."""
    for r in mine:
        if why := _unknown_cost_why(r):
            return f"{r['row_id']}: {why}"
        source = _findings_source(r)
        if source:
            try:
                r["sidecar_sha256"] = sidecar_digest(cache / source)
            except OSError as e:
                return f"{source} is unreadable: {e}"
    return None


def cmd_append(args) -> int:
    """Write the rows of one review that just ran: what `harvest` would write for that
    ticket's sidecars and transcripts, selected by type and round. A review's own cost or
    findings sidecar being absent is a refusal. An unattributable cost is a refusal for a
    verification row; for an axis row it is an `unknown` cost with its reason, never zero. An
    axis review ends before its dispositions exist, so its findings' outcomes are `unknown` until
    `harvest` joins them from the dispositions sidecar. (In a legacy run a verification pass's
    own `append --type verification` refilled them; the type is still accepted, for that
    history.)"""
    family = append_family(args.type)
    if family == "audit":
        return cmd_append_audit(args)
    if family == "axis" and args.skip_reason is not None:
        return cmd_append_axis_skip(args)
    if family == "mutation":
        return cmd_append_mutation(args)
    if family == "gate":
        return cmd_append_gate(args)
    args.cache = args.cache or REVIEWS_ROOT
    try:
        rows = _harvest_for_append(args)
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    want = {args.type} | ({"over-engineering"} if args.type == "standards" else set())
    mine = [r for r in rows if r["type"] in want and r["round"] == args.round]
    if not any(r["type"] == args.type and _findings_source(r) for r in mine):
        print(
            f"review_ledger append: no findings sidecar for {args.type} round {args.round} of "
            f"{args.repo} #{args.ticket} under {args.cache}",
            file=sys.stderr,
        )
        return 2
    if failed := _stamp_appended_rows(args.cache, mine):
        print(f"review_ledger append: {failed}", file=sys.stderr)
        return 2
    refresh = [
        r
        for r in rows
        if args.type == "verification"
        and r["round"] == args.round
        and r["type"] in REVIEWER_TYPES
        and r["type"] != "verification"
    ]
    return _write_appended(args, mine, refresh)


def cmd_correct(args) -> int:
    """Append a `correction` row that supersedes one mutation row's outcome. Nothing is rewritten
    or deleted: the false row stays, and `read_ledger` serves the correction in its place. The
    named row must exist, belong to `--repo` and `--ticket`, and be a mutation row."""
    if not args.reason.strip():
        print(
            "review_ledger correct: --reason must say why the row was wrong",
            file=sys.stderr,
        )
        return 2
    repo = fold_repo(args.repo)
    made: list[str] = []

    def add(ledger: dict) -> None:
        target = ledger.get(args.row)
        check_correctable(target, args.row)
        if target.get("repo") != repo or target.get("ticket") != args.ticket:
            raise ValueError(
                f"{args.row} belongs to {target.get('repo')} #{target.get('ticket')}, "
                f"not {repo} #{args.ticket}"
            )
        seq = 1 + max(
            (
                r.get("seq", 0)
                for r in ledger.values()
                if r.get("type") == CORRECTION_TYPE and r.get("corrects") == args.row
            ),
            default=0,
        )
        row_id = f"{args.row}/correction/{seq}"
        ledger[row_id] = {
            "row_id": row_id,
            "origin": "append",
            "type": CORRECTION_TYPE,
            "repo": repo,
            "ticket": args.ticket,
            "tickets": [args.ticket],
            "corrects": args.row,
            "seq": seq,
            "outcome": args.outcome,
            "reason": args.reason.strip(),
            "target_sha256": row_digest(target),
        }
        made.append(row_id)

    try:
        if not args.ledger.exists():
            raise ValueError(f"no ledger at {args.ledger}")
        update_ledger(args.ledger, add)
    except ValueError as e:
        print(f"review_ledger correct: {e}", file=sys.stderr)
        return 2
    print(f"appended 1 row to {args.ledger}: {made[0]} ({args.row} -> {args.outcome})")
    return 0


def cmd_disposition(args) -> int:
    """Append a `worker-disposition` row: what the worker did with one green of its own mutation
    (strengthened the test, rewrote it, or accepted the green) and why, with the fixing commit's
    sha for the first two. Nothing is rewritten; `read_ledger` serves it on the row. The row must
    be a worker-mutation row of `--repo` and `--ticket` whose outcome is green."""
    reason = args.reason.strip()
    if not reason:
        print("review_ledger disposition: --reason must say why", file=sys.stderr)
        return 2
    if args.disposition == "accepted" and (args.sha or "").strip():
        print(
            "review_ledger disposition: accepted fixed nothing, so it takes no --sha",
            file=sys.stderr,
        )
        return 2
    if args.disposition != "accepted" and not (args.sha or "").strip():
        print(
            f"review_ledger disposition: {args.disposition} needs --sha, the commit that fixed the test",
            file=sys.stderr,
        )
        return 2
    repo = fold_repo(args.repo)
    made: list[str] = []

    def add(ledger: dict) -> None:
        target = ledger.get(args.row)
        if target is None:
            raise ValueError(f"no row {args.row} in the ledger")
        # The outcome a reader sees, corrections applied, not the one first written.
        seen = next(
            (
                r
                for r in fold_corrections(list(ledger.values()))
                if r["row_id"] == args.row
            ),
            target,
        )
        if target.get("type") != "worker-mutation" or seen.get("outcome") != "green":
            raise ValueError(
                f"{args.row} is not a green worker-mutation row; only a worker's green is disposed"
            )
        if target.get("repo") != repo or target.get("ticket") != args.ticket:
            raise ValueError(
                f"{args.row} belongs to {target.get('repo')} #{target.get('ticket')}, "
                f"not {repo} #{args.ticket}"
            )
        seq = 1 + max(
            (
                r.get("seq", 0)
                for r in ledger.values()
                if r.get("type") == DISPOSITION_TYPE and r.get("disposes") == args.row
            ),
            default=0,
        )
        row_id = f"{args.row}/disposition/{seq}"
        ledger[row_id] = {
            "row_id": row_id,
            "origin": "append",
            "type": DISPOSITION_TYPE,
            "repo": repo,
            "ticket": args.ticket,
            "tickets": [args.ticket],
            "disposes": args.row,
            "seq": seq,
            "disposition": args.disposition,
            "reason": reason,
            "sha": (args.sha or "").strip() or None,
        }
        made.append(row_id)

    try:
        if not args.ledger.exists():
            raise ValueError(f"no ledger at {args.ledger}")
        update_ledger(args.ledger, add)
    except ValueError as e:
        print(f"review_ledger disposition: {e}", file=sys.stderr)
        return 2
    print(
        f"appended 1 row to {args.ledger}: {made[0]} ({args.row} -> {args.disposition})"
    )
    return 0


def _row_value(row: dict, weights: dict, split: str) -> tuple[float, int]:
    """(weighted value, findings whose severity has no weight) of one row."""
    value, unweighted = 0.0, 0
    for f in row["findings"]:
        if f["outcome"] not in VALUE_OUTCOMES or f["overlap"] == "restated":
            continue
        weight = weights.get(f["severity"])
        if weight is None:
            unweighted += 1
            continue
        value += weight / (f["k"] if split == "1/k" else 1)
    return value, unweighted


def _row_dollars(row: dict, prices: dict | None) -> float | None:
    """Dollars of one row from its token kinds and its model's price per million tokens, or
    None when the tokens are unknown or the model has no price."""
    tokens = row["cost"].get("tokens", {})
    price = (prices or {}).get(row.get("model"))
    if (
        tokens.get("status") != "known"
        or not isinstance(price, dict)
        or not all(isinstance(price.get(k), (int, float)) for k in TOKEN_KINDS)
    ):
        return None
    return sum(tokens[k] * price[k] for k in TOKEN_KINDS) / 1_000_000


def _findings_field(row: dict) -> dict | None:
    """The row's status record for its findings: `_keep_known`, `summarise` and the escapes count
    read it by this name, and `_set_findings_field` is its one writer outside `_keep_known`'s merge."""
    return row["status"]["fields"].get("findings")


def _set_findings_field(row: dict, record: dict) -> None:
    row["status"]["fields"]["findings"] = record


def _findings_state(row: dict) -> str:
    return _findings_field(row)["status"]


# The report's columns, in output order, with the value a family that does not carry the column
# reports. A family's builder returns only the columns that apply to it; `summarise` lays them over
# these defaults, so a column is absent from its builder, never computed and then nulled.
_TYPE_DEFAULTS = {
    "type": None,
    "rows": None,
    "findings": None,
    "value": None,
    "unique_share": None,
    "leftover_rate": None,
    "dispute_rate": None,
    "unknown_outcomes": None,
    "unweighted": None,
    "unknown_finding_rows": 0,
    "skipped_rows": None,
    "usage_percent": None,
    "unknown_usage_rows": None,
    "audited_prs": None,
    "refused_rows": 0,
    "clean_rows": None,
    "unknown_cost_rows": 0,
    "red_rate": None,
    "unknown_mutations": None,
    "cost_note": None,
    "tokens": None,
    "wall_clock_seconds": None,
    "dollars": None,
    "unpriced_rows": 0,
    "value_per_dollar": None,
}


def _review_columns(mine: list[dict], per_row: list) -> dict:
    """Every type that holds findings: their count, value, shares and rates."""
    findings = [f for r in mine for f in r["findings"]]
    value, unweighted = (
        sum(v for _, v, _, _ in per_row),
        sum(u for _, _, u, _ in per_row),
    )
    known = [f for f in findings if f["outcome"] != "unknown"]
    rate = lambda outcome: (
        (sum(f["outcome"] == outcome for f in known) / len(known)) if known else None
    )
    return {
        "findings": len(findings),
        "value": round(value, 4),
        "unique_share": (
            sum(f["overlap"] == "unique" for f in findings) / len(findings)
        )
        if findings
        else None,
        "leftover_rate": rate("leftover"),
        "dispute_rate": rate("disputed"),
        "unknown_outcomes": len(findings) - len(known),
        "unweighted": unweighted,
    }


def _mutation_columns(mine: list[dict]) -> dict:
    # The red rate leaves the `unknown` outcomes out, like the finding rates; they are counted beside it.
    outcomes = Counter(r.get("outcome") for r in mine)
    known_outcomes = outcomes["red"] + outcomes["green"]
    return {
        "red_rate": outcomes["red"] / known_outcomes if known_outcomes else None,
        "unknown_mutations": len(mine) - known_outcomes,
    }


def _gemini_columns(mine: list[dict]) -> dict:
    usage = [r["cost"].get("usage_delta", {}) for r in mine]
    known_usage = [u["delta"] for u in usage if u["status"] == "known"]
    return {
        # Usage change in percentage points over the passes whose change is known; the rest are
        # counted beside it, never added as zero.
        "usage_percent": sum(known_usage) if known_usage else None,
        "unknown_usage_rows": sum(u["status"] == "unknown" for u in usage),
        # A refused Gemini pass (usage limit, failed run) found nothing because it reviewed nothing:
        # counted in `refused_rows`, never here, which holds only Gemini passes that read the diff and
        # found no finding; a Claude row's empty sidecar is `unknown`, so that column is n/a for them.
        "clean_rows": sum(
            _findings_state(r) == "known" and not r["findings"] for r in mine
        ),
    }


def _cost_columns(t: str, mine: list[dict], per_row: list, oe_value: dict) -> dict:
    costs = [r["cost"] for r in mine]
    token_rows = [
        c["tokens"] for c in costs if c.get("tokens", {}).get("status") == "known"
    ]
    wall_rows = [
        c["wall_clock"]
        for c in costs
        if c.get("wall_clock", {}).get("status") == "known"
    ]
    priced = [(r, v, d) for r, v, _, d in per_row if d is not None]
    # Value per dollar divides only the value of rows whose cost and findings are both
    # known by those rows' dollars: an unknown row is left out, never counted as free.
    rated = []
    for r, v, d in priced:
        if _findings_state(r) == "known":
            # Over-engineering cost is inside its standards row's dollars, so its value joins the numerator.
            oe = (
                oe_value.pop((r["repo"], r["ticket"], r["round"]), 0.0)
                if t == "standards"
                else 0.0
            )
            rated.append((v + oe, d))
    rated_dollars = sum(d for _, d in rated)
    return {
        "unknown_cost_rows": sum(
            any(
                c.get(f, {}).get("status") not in ("known", "not-applicable")
                for f in ("tokens", "wall_clock")
            )
            for c in costs
        ),
        "tokens": {k: sum(c[k] for c in token_rows) for k in TOKEN_KINDS}
        if token_rows
        else None,
        "wall_clock_seconds": sum(c["seconds"] for c in wall_rows)
        if wall_rows
        else None,
        "dollars": round(sum(d for _, _, d in priced), 4) if priced else None,
        "unpriced_rows": sum(
            1
            for r, _, _, d in per_row
            if r["cost"].get("tokens", {}).get("status") == "known" and d is None
        ),
        "value_per_dollar": round(sum(v for v, _ in rated) / rated_dollars, 4)
        if rated_dollars
        else None,
    }


def _type_columns(t: str, mine: list[dict], per_row: list, oe_value: dict) -> dict:
    """One type's report row: the columns of its family laid over the defaults."""
    skipped = sum(_findings_state(r) == "skipped" for r in mine)
    cols = {
        "type": t,
        "rows": len(mine),
        "unknown_finding_rows": sum(
            _findings_state(r) not in ("known", "not-applicable", "refused", "skipped")
            for r in mine
        ),
        "refused_rows": sum(_findings_state(r) == "refused" for r in mine),
    }
    if skipped or is_gemini(t):
        cols["skipped_rows"] = skipped
    if t in MUTATION_TYPES:
        cols.update(_mutation_columns(mine))
    else:
        cols.update(_review_columns(mine, per_row))
    if is_gemini(t):
        cols.update(_gemini_columns(mine))
    if t == AUDIT_TYPE:
        cols["audited_prs"] = sum(len(r.get("prs") or []) for r in mine)
    if t == "over-engineering":
        cols["cost_note"] = "inside standards"
    else:
        cols.update(_cost_columns(t, mine, per_row, oe_value))
    return {**_TYPE_DEFAULTS, **cols}


def worker_join(rows: list[dict]) -> dict:
    """Reviewer greens (witness and call-site mutations) joined to the worker's reds by target,
    (repo, ticket, file, sha256 of `--old`): a reviewer green at a target the worker already showed red is the
    one a worker mutation did not prevent. A green with no known target is counted apart, never
    joined by guess."""

    def key(r):
        return (r["repo"], r["ticket"], r["target"]["file"], r["target"]["old_sha256"])

    worker_red = {
        key(r)
        for r in rows
        if r["type"] == "worker-mutation"
        and r.get("outcome") == "red"
        and r["target"]["status"] == "known"
    }
    at_red = elsewhere = untargeted = 0
    for r in rows:
        if (
            r["type"] not in ("witness-mutation", "call-site-mutation")
            or r.get("outcome") != "green"
        ):
            continue
        t = r["target"]
        if t["status"] != "known":
            untargeted += 1
        elif key(r) in worker_red:
            at_red += 1
        else:
            elsewhere += 1
    return {
        "worker_red_targets": len(worker_red),
        "reviewer_greens_at_worker_red": at_red,
        "reviewer_greens_elsewhere": elsewhere,
        "reviewer_greens_untargeted": untargeted,
    }


def rounds_split(rows: list[dict]) -> dict:
    """Review rounds per ticket (the highest round of its axis rows that ran), split by whether
    the ticket has any worker-mutation row. A mean over no tickets is None, not zero."""
    rounds: dict[tuple, int] = {}
    for r in rows:
        if r["type"] in AXIS_TYPES and _findings_state(r) != "skipped":
            k = (r["repo"], r["ticket"])
            rounds[k] = max(rounds.get(k, 0), r["round"])
    worked = {(r["repo"], r["ticket"]) for r in rows if r["type"] == "worker-mutation"}

    def side(keys) -> dict:
        n, total = len(keys), sum(rounds[k] for k in keys)
        return {"tickets": n, "rounds": total, "mean": total / n if n else None}

    return {
        "with_worker_mutations": side([k for k in rounds if k in worked]),
        "without_worker_mutations": side([k for k in rounds if k not in worked]),
    }


def summarise(
    rows: list[dict], weights: dict, split: str, prices: dict | None = None
) -> dict:
    types = []
    oe_value: dict[tuple, float] = {}
    for r in rows:
        if r["type"] == "over-engineering":
            key = (r["repo"], r["ticket"], r["round"])
            oe_value[key] = oe_value.get(key, 0.0) + _row_value(r, weights, split)[0]
    present = {r["type"] for r in rows}
    for t in [t for t in REVIEW_TYPES if t in present]:
        mine = [r for r in rows if r["type"] == t]
        per_row = [
            (r, *_row_value(r, weights, split), _row_dollars(r, prices)) for r in mine
        ]
        types.append(_type_columns(t, mine, per_row, oe_value))
    notes = []
    notes.append(
        "Reviews before #1270 carry no mutation data: a review run earlier has no mutation rows, "
        "so a mutation type's counts start at that change and a type with no rows is left out, not shown as zero."
        + (
            ""
            if present & set(MUTATION_TYPES)
            else " No mutation rows are in this ledger yet."
        )
    )
    notes.extend(
        f"{t['type']}: {t['unpriced_rows']} row(s) have tokens but no price for their model; "
        "left out of dollars and value per dollar, not counted as free."
        for t in types
        if prices is not None and t["unpriced_rows"]
    )
    if prices is None:
        notes.append(
            "No price table: dollars and value per dollar are n/a, not zero (pass --prices)."
        )
    return {
        "types": types,
        "notes": notes,
        "worker_join": worker_join(rows),
        "rounds_split": rounds_split(rows),
    }


def _cell(x, spec=""):
    """A count or value cell; n/a when the type has none (a mutation type holds no findings)."""
    return "n/a" if x is None else format(x, spec)


def _pct(x):
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _cost_cells(t: dict) -> list[str]:
    if t["cost_note"]:
        return [t["cost_note"]] * 3 + ["n/a"]
    tokens = "n/a" if t["tokens"] is None else f"{sum(t['tokens'].values()):,}"
    wall = (
        "n/a" if t["wall_clock_seconds"] is None else f"{t['wall_clock_seconds']:.0f}s"
    )
    dollars = "n/a" if t["dollars"] is None else f"${t['dollars']:.2f}"
    vpd = "n/a" if t["value_per_dollar"] is None else f"{t['value_per_dollar']:.4f}"
    return [tokens, wall, dollars, vpd]


# --- Escapes (#1401, ADR 0005) -----------------------------------------------------------------------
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
                int(ts) - landed_at > days * 86400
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


def cmd_report(args) -> int:
    try:
        rows = read_ledger(args.ledger)
        prices = json.loads(args.prices.read_text()) if args.prices else None
        if prices is not None and not isinstance(prices, dict):
            raise ValueError(
                f"{args.prices}: a price table is a JSON object of model -> prices"
            )
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger: {e}", file=sys.stderr)
        return 2
    weights = json.loads(args.weights.read_text()) if args.weights else DEFAULT_WEIGHTS
    result = summarise(rows, weights, args.split, prices)
    if args.format == "json":
        print(json.dumps(result, indent=2))
        return 0
    print(
        "| type | rows | findings | value | unique share | leftover rate | dispute rate "
        "| unknown outcomes | unweighted | unknown-findings rows | unknown-cost rows "
        "| refused | skipped | clean passes | audited PRs | usage % | unknown usage | tokens | wall clock | dollars | value per dollar | red rate | unknown mutations |"
    )
    print(
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    for t in result["types"]:
        print(
            f"| {t['type']} | {t['rows']} | {_cell(t['findings'])} | {_cell(t['value'], '.2f')} | {_pct(t['unique_share'])} "
            f"| {_pct(t['leftover_rate'])} | {_pct(t['dispute_rate'])} | {_cell(t['unknown_outcomes'])} "
            f"| {_cell(t['unweighted'])} | {t['unknown_finding_rows']} | {t['unknown_cost_rows']} "
            f"| {t['refused_rows']} | {_cell(t['skipped_rows'])} | {_cell(t['clean_rows'])} | {_cell(t['audited_prs'])} "
            f"| {_cell(t['usage_percent'], 'g')} | {_cell(t['unknown_usage_rows'])} "
            f"| {' | '.join(_cost_cells(t))} | {_pct(t['red_rate'])} | {_cell(t['unknown_mutations'])} |"
        )
    print()
    j, sp = result["worker_join"], result["rounds_split"]
    print(
        f"worker-red targets: {j['worker_red_targets']}; reviewer greens at a worker-red target: "
        f"{j['reviewer_greens_at_worker_red']}, at another target: {j['reviewer_greens_elsewhere']}, "
        f"with no recorded target (rows before #2114 included): {j['reviewer_greens_untargeted']}"
    )
    for label, key in (
        ("with", "with_worker_mutations"),
        ("without", "without_worker_mutations"),
    ):
        side = sp[key]
        mean = "n/a" if side["mean"] is None else f"{side['mean']:.2f}"
        print(
            f"review rounds per ticket {label} worker mutations: {mean} "
            f"({side['rounds']} rounds over {side['tickets']} tickets)"
        )
    print()
    for note in result["notes"]:
        print(note)
    return 0


def cmd_cache_dir(args) -> int:
    try:
        print(
            REVIEWS_ROOT / fold_repo(args.repo)
            if args.repo
            else cache_dir_for(Path.cwd())
        )
    except CacheDirError as e:
        print(f"review_ledger cache-dir: {e}", file=sys.stderr)
        return 2
    return 0


def append_family(row_type: str) -> str:
    """Which `append` writer a type goes to, and so which flags it takes (`_APPEND_FLAGS`)."""
    if row_type in MUTATION_TYPES:
        return "mutation"
    if row_type == AUDIT_TYPE:
        return "audit"
    if row_type == GATE_TYPE:
        return "gate"
    return "axis" if row_type in SKIPPABLE_AXES else "verification"


# Each `append` flag, and the families that take it beside --repo, --type and --ledger. A type's
# parser holds only its family's flags, so argparse refuses any other by name.
_APPEND_ARGS = {
    "--ticket": (
        {"type": int, "required": True},
        ("axis", "verification", "mutation", "gate"),
    ),
    "--round": ({"type": int, "default": 1}, ("axis", "verification", "mutation")),
    "--cache": (
        {"type": Path, "help": f"default {REVIEWS_ROOT}"},
        ("axis", "verification", "gate"),
    ),
    "--transcripts": (
        {"type": Path, "help": f"default {DEFAULT_TRANSCRIPTS}"},
        ("axis", "verification"),
    ),
    "--mutation-id": ({"help": "the id the mutation is reported by"}, ("mutation",)),
    "--status-file": (
        {"type": Path, "help": "the witness check's status file for the id"},
        ("mutation",),
    ),
    "--seconds": ({"type": float, "help": "the mutation's wall clock"}, ("mutation",)),
    "--mutated-file": ({"help": "the file the mutation changed"}, ("mutation",)),
    "--old-sha256": (
        {
            "help": "sha256 of the --old text, so a reviewer's green at the same target joins"
        },
        ("mutation",),
    ),
    "--output-file": (
        {
            "type": Path,
            "help": "the covering command's captured output; a red's failing test is read from it",
        },
        ("mutation",),
    ),
    "--tokens": (
        {"help": f"a worker's mutation-pass tokens: {','.join(TOKEN_KINDS)}"},
        ("mutation",),
    ),
    "--refusal": (
        {"help": "the run was refused (raced, stale), and why; its usage still counts"},
        ("gate", "audit"),
    ),
    "--skip-reason": (
        {"help": "the run was not launched, and why; nothing is read"},
        ("axis", "gate", "audit"),
    ),
    "--record": (
        {"type": Path, "help": "the audit run's record; its .out sits beside it"},
        ("audit",),
    ),
}
APPEND_CHOICES = APPEND_TYPES + MUTATION_TYPES + (GATE_TYPE, AUDIT_TYPE)


def parse_append(argv: list[str]) -> argparse.Namespace:
    """`append`'s arguments, read by the parser of the one type `--type` names. A flag of
    another family is refused by argparse; an absent one reads as None (`--round` as 1)."""
    pre = argparse.ArgumentParser(prog="review_ledger.py append", add_help=False)
    pre.add_argument("--type", choices=APPEND_CHOICES, required=True)
    row_type = pre.parse_known_args(argv)[0].type
    family = append_family(row_type)
    p = argparse.ArgumentParser(prog=f"review_ledger.py append --type {row_type}")
    p.add_argument(
        "--repo", required=True, help="the review cache's repo directory name"
    )
    p.add_argument("--type", choices=APPEND_CHOICES, required=True)
    p.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    for flag, (kwargs, families) in _APPEND_ARGS.items():
        if family in families:
            p.add_argument(flag, **kwargs)
    absent = {flag.lstrip("-").replace("-", "_"): None for flag in _APPEND_ARGS}
    return p.parse_args(argv, namespace=argparse.Namespace(**{**absent, "round": 1}))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else [str(a) for a in argv]
    if argv[:1] == ["append"]:
        return cmd_append(parse_append(argv[1:]))
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("harvest")
    h.add_argument("--cache", type=Path, default=REVIEWS_ROOT)
    h.add_argument("--transcripts", type=Path, help=f"default {DEFAULT_TRANSCRIPTS}")
    h.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    h.add_argument("--review-file", type=Path)
    h.set_defaults(func=cmd_harvest)
    c = sub.add_parser(
        "cache-dir",
        help="print this repo's review cache directory, folded by fold_repo (#1527)",
    )
    c.add_argument(
        "--repo",
        help="a repo name to fold, for a caller with no checkout; default: the repo of the "
        "current directory",
    )
    c.set_defaults(func=cmd_cache_dir)
    # Read by `parse_append`, never here: listed so the usage names it.
    sub.add_parser(
        "append", help="`append --type T --help` lists the flags type T takes"
    )
    e = sub.add_parser(
        "escapes",
        help="bugs fixed on the default branch within days of a reviewed PR landing, "
        "on lines it wrote, by skipped review component (#1401)",
    )
    e.add_argument(
        "--repo-dir", type=Path, required=True, help="a checkout of the reviewed repo"
    )
    e.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    e.add_argument("--days", type=int, default=ESCAPE_DAYS)
    e.add_argument(
        "--fix-pattern",
        default=FIX_PATTERN,
        help="regex a fix commit's subject must match",
    )
    e.add_argument(
        "--no-fetch",
        action="store_true",
        help="read origin as it stands, without `git fetch origin`",
    )
    e.add_argument("--format", choices=("md", "json"), default="md")
    e.set_defaults(func=cmd_escapes)
    k = sub.add_parser(
        "correct",
        help="append a row superseding one mutation row's outcome; nothing is rewritten (#1658)",
    )
    k.add_argument("--repo", required=True)
    k.add_argument("--ticket", type=int, required=True)
    k.add_argument(
        "--row", required=True, help="the row_id of the mutation row that is wrong"
    )
    k.add_argument(
        "--outcome",
        choices=MUTATION_OUTCOMES,
        required=True,
        help="what it should read",
    )
    k.add_argument("--reason", required=True, help="why the row was wrong")
    k.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    k.set_defaults(func=cmd_correct)
    d = sub.add_parser(
        "disposition",
        help="record what the worker did with one green of its own mutation (#2114)",
    )
    d.add_argument("--repo", required=True)
    d.add_argument("--ticket", type=int, required=True)
    d.add_argument(
        "--row", required=True, help="the row_id of the worker-mutation green"
    )
    d.add_argument("--disposition", choices=DISPOSITIONS, required=True)
    d.add_argument("--reason", required=True)
    d.add_argument(
        "--sha", help="the commit that fixed the test (strengthened, rewrote)"
    )
    d.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    d.set_defaults(func=cmd_disposition)
    m = sub.add_parser(
        "migrate",
        help=f"move the retired {ARCHIVED_NAME} rows into an archive beside the ledger (#2244)",
    )
    m.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    m.set_defaults(func=cmd_migrate)
    r = sub.add_parser("report")
    r.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    r.add_argument("--weights", type=Path)
    r.add_argument(
        "--prices",
        type=Path,
        help="JSON: model -> {input, output, cache_write, cache_read} "
        "dollars per million tokens",
    )
    r.add_argument("--split", choices=("1/k", "none"), default="1/k")
    r.add_argument("--format", choices=("md", "json"), default="md")
    r.set_defaults(func=cmd_report)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
