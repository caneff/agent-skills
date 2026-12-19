"""Gemini review records for the review_ledger suites."""
# test-only: the review_ledger suites'

import json

from review_ledger_transcript_support import finding, write_jsonl

OUT_TWO = """[gemini] Starting Gemini task thread.
# Gemini Adversarial Review

Target: branch diff against origin/main
Verdict: needs-attention

No ship.

Findings:
- [high] Guard breaks first pushes (flow/guard.sh:34-42)
  Body of the first finding (with parens).
  Recommendation: fix it.
- [medium] Prefix match swallows a conflict (flow/install.sh:70)
  Body.

Next steps:
- Fix both.
"""

OUT_CLEAN = """# Gemini Adversarial Review

Verdict: approve

Ship.

No material findings.
"""

OUT_REFUSED = """[gemini] Turn started (x).
[gemini] Gemini error: You've hit your usage limit. Try again at Oct 3rd.
[gemini] Turn failed.
# Gemini Adversarial Review

Gemini did not return valid structured JSON.

- Parse error: You've hit your usage limit.
"""

OUT_UNPARSED = """# Gemini Adversarial Review

Verdict: needs-attention

Findings:
  something the parser cannot read
"""


def record(ticket, phase, started, completed, status=0):
    return {
        "ticket": ticket,
        "phase": phase,
        "status": status,
        "launch_sha": "a",
        "completion_sha": "a",
        "body_sha256": "b",
        "started": started,
        "completed": completed,
    }


def put(repo_dir, ticket, phase, started, completed, out, status=0):
    stem = repo_dir / f"gemini-adversarial-{ticket}-{phase}"
    repo_dir.mkdir(parents=True, exist_ok=True)
    stem.with_suffix(".json").write_text(
        json.dumps(record(ticket, phase, started, completed, status)) + "\n"
    )
    if out is not None:
        stem.with_suffix(".out").write_text(out)


def build_gemini_cache(root):
    skills = root / "skills"
    # 200: two findings, joined to dispositions by number.
    put(
        skills,
        200,
        "gate",
        "2026-09-22T09:00:00-04:00",
        "2026-09-22T09:02:30-04:00",
        OUT_TWO,
    )
    # 208: two findings, joined by severity letter.
    put(
        skills,
        208,
        "gate",
        "2026-09-22T09:10:00-04:00",
        "2026-09-22T09:11:00-04:00",
        OUT_TWO,
    )
    write_jsonl(
        skills / "dispositions-208.jsonl",
        [
            {"id": "gemini-gate-H1", "outcome": "disputed", "reason": "unreachable"},
            {"id": "gemini-gate-M1", "outcome": "filed", "ticket": 9},
        ],
    )
    write_jsonl(
        skills / "dispositions-200.jsonl",
        [
            {"id": "gemini-gate-1", "outcome": "fixed", "sha": "abc"},
            {
                "id": "gemini-gate-2",
                "outcome": "leftover",
                "file": "flow/install.sh",
                "title": "t",
                "severity": "medium",
                "text": "kept",
            },
            {"id": "gemini-gate-9", "outcome": "fixed", "sha": "z"},
        ],
    )
    # 201: refused at the usage limit.
    put(
        skills,
        201,
        "gate",
        "2026-09-27T14:10:35-04:00",
        "2026-09-27T14:10:38-04:00",
        OUT_REFUSED,
        status=1,
    )
    # 202: findings the parser cannot read; 203: a record with no .out at all.
    put(
        skills,
        202,
        "gate",
        "2026-09-22T10:00:00-04:00",
        "2026-09-22T10:01:00-04:00",
        OUT_UNPARSED,
    )
    put(
        skills,
        203,
        "gate",
        "2026-09-22T11:00:00-04:00",
        "2026-09-22T11:01:00-04:00",
        None,
    )
    # 204: a retried gate, an early launch (not one of the three types), and a record
    # whose timestamps do not parse.
    put(
        skills,
        204,
        "gate-retry",
        "2026-09-22T12:00:00-04:00",
        "2026-09-22T12:00:10-04:00",
        OUT_CLEAN,
    )
    put(
        skills,
        204,
        "early",
        "2026-09-22T12:10:00-04:00",
        "2026-09-22T12:10:10-04:00",
        OUT_CLEAN,
    )
    put(skills, 205, "gate", "not a time", "2026-09-22T12:10:10-04:00", OUT_CLEAN)
    # 206: a Claude finding matching Gemini's first finding: shared credit.
    write_jsonl(
        skills / "findings-spec-206.jsonl",
        [
            finding(
                "P1", "hard", "flow/guard.sh", "guard breaks first pushes", axis="spec"
            )
        ],
    )
    write_jsonl(
        skills / "dispositions-206.jsonl",
        [
            {"id": "P1", "outcome": "fixed", "sha": "e"},
            {"id": "gemini-gate-1", "outcome": "fixed", "sha": "f"},
        ],
    )
    put(
        skills,
        206,
        "gate",
        "2026-09-22T13:00:00-04:00",
        "2026-09-22T13:01:00-04:00",
        OUT_TWO,
    )
    # 207: a dispositions line for a Gemini pass that has no record in this ticket: stays an orphan
    # although other tickets join the same `gemini-gate-1` id.
    write_jsonl(
        skills / "dispositions-207.jsonl",
        [{"id": "gemini-gate-1", "outcome": "fixed", "sha": "q"}],
    )
    # A scratch directory is not a review directory.
    put(
        root / "scratch-9",
        999,
        "gate",
        "2026-09-22T09:00:00-04:00",
        "2026-09-22T09:01:00-04:00",
        OUT_TWO,
    )
    # A repo whose cache holds only Gemini records.
    put(
        root / "other",
        300,
        "gate",
        "2026-09-22T09:00:00-04:00",
        "2026-09-22T09:01:00-04:00",
        OUT_CLEAN,
    )
