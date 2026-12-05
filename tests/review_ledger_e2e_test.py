"""End-to-end test for the review ledger.

One review cache and one transcripts tree, driven through every subcommand the
spec's slices built, in the order the ledger is used. Each step reads what the
step before it wrote; every expected number below is worked by hand from the
fixture, never read back from the module:

  1. `harvest` backfills PR 700 from its sidecars and transcripts: three Claude
     axes, an over-engineering finding inside the standards report, a Gemini gate
     pass, a finding two axes both raised (marked shared on both, worth 1/2 each),
     a disputed finding, a leftover, and each axis's tokens and wall clock (#1265,
     #1266, #1267). The ledger already holds one row of the retired pass, so
     the harvest refuses it by name until `migrate` has archived it (#2244).
  2. `append` writes the forward rows a review step writes when it ends: a spec
     axis (702), a verification pass (701), a Gemini pass with its usage change
     (701), a Gemini pass skipped at the limit (702), the weekly Gemini audit, and
     every mutation type (#1268, #1269, #1270). An `append` whose cost source is missing exits non-zero and
     leaves the ledger as it was.
  3. `harvest` over the finished cache and every `append` a second time leave the
     same rows: a run is keyed, so it cannot count twice.
  4. `report` prints the per-type table: weighted value, the 1/k overlap split,
     leftover and dispute rates, unknown counts, dollars from the price table, value
     per dollar, the Gemini usage change, skipped passes, and mutation red rates (#1265).

Seam: `bash tests/all.sh`, which runs this file. HOME is a temp dir and every path
is passed explicitly, so nothing reads the real `~/.cache` or `~/.claude/projects`.

Blind to: anything a human reads rather than a test asserts: whether a model
follows a skill's prose, whether a present `SKILL.md` instruction is also
unambiguous, and the harness behaviours around them (a hook denying a step, a
worker spinning on no-op tool calls, a pane closing before a question is answered,
#925). So a green run here does not show that a diff-reviewer axis or the
verification pass actually ends by running `append`, that a controller writes one
`gemini-gate` row per pass at merge, or that a worker and the correctness
reviewer record their mutations: only that every command those steps name does
what the step relies on. The rest is the closing ticket's
three opens of the real thing, read off `~/.cache/agent-reviews/ledger.jsonl`.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RESEARCH = ROOT / "docs" / "research"
sys.path.insert(0, str(RESEARCH))
from review_ledger_support import (
    OUT_TWO,
    SKILLS_PROJ,
    Env,
    finding,
    put,
    transcript,
    usage,
    write_jsonl,
    wt,
)

MODEL = "claude-opus-5-5"
# The pass the Gemini one replaced: a ledger still holding its rows needs `migrate`.
RETIRED = "codex"
# Dollars per million tokens: input, output, cache write, cache read.
PRICES = {MODEL: {"input": 10, "output": 50, "cache_write": 12.5, "cache_read": 1}}
WINDOW = 1790000000
STARTED, COMPLETED = "2026-09-30T09:00:00-04:00", "2026-09-30T09:02:30-04:00"


def leftover(fid, file, title):
    return {
        "id": fid,
        "outcome": "leftover",
        "file": file,
        "title": title,
        "severity": "judgement",
        "text": "kept",
    }


def fixed(fid):
    return {"id": fid, "outcome": "fixed", "sha": "abc1234"}


class LedgerEndToEnd(Env):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.cache, self.tr = self.tmp / "cache", self.tmp / "projects"
        self.skills = self.cache / "skills"
        self.prices = self.tmp / "prices.json"
        self.prices.write_text(json.dumps(PRICES))

    def ok(self, *args):
        r = self.run(*args)
        assert r.returncode == 0, r.stderr
        return r

    def append(self, *args):
        """Each type takes only the sources it reads: transcripts for a Claude review, the cache for a
        Claude or Gemini review, neither for a mutation or a skipped pass."""
        rtype = args[args.index("--type") + 1]
        sources = []
        if not rtype.endswith("mutation") and "--skip-reason" not in args:
            sources += ["--cache", self.cache]
        if rtype in ("spec", "standards", "correctness", "verification"):
            sources += ["--transcripts", self.tr]
        return self.run(
            "append", "--repo", "skills", "--ledger", self.ledger, *sources, *args
        )

    def build_pr_700(self):
        """One PR: S1 and P1 are the same finding, raised by two axes."""
        s = self.skills
        write_jsonl(
            s / "findings-standards-700.jsonl",
            [
                finding("S1", "hard", "a.py", "Duplicated helper loader"),
                finding("OE1", "judgement", "c.py", "Unneeded wrapper class"),
            ],
        )
        write_jsonl(
            s / "findings-spec-700.jsonl",
            [
                finding("P1", "hard", "a.py", "duplicated loader helper", axis="spec"),
                finding("P2", "judgement", "d.py", "Missing test", axis="spec"),
            ],
        )
        write_jsonl(
            s / "findings-correctness-700.jsonl",
            [
                finding(
                    "C1", "hard", "e.py", "Crash on empty input", axis="correctness"
                ),
                finding(
                    "C2", "judgement", "f.py", "Stale docstring", axis="correctness"
                ),
            ],
        )
        write_jsonl(
            s / "dispositions-700.jsonl",
            [
                fixed("S1"),
                fixed("OE1"),
                fixed("P1"),
                {"id": "P2", "outcome": "disputed", "reason": "unreachable here"},
                fixed("C1"),
                leftover("C2", "f.py", "Stale docstring"),
                fixed("gemini-gate-1"),
                leftover("gemini-gate-2", "flow/install.sh", "Prefix match"),
            ],
        )
        put(s, 700, "gate", STARTED, COMPLETED, OUT_TWO)
        p700 = wt(SKILLS_PROJ, 700)
        transcript(
            self.tr,
            p700,
            "std",
            "Standards axis review of #700 diff",
            "Axis: **Standards**. Repo: x",
            [
                ("2026-09-30T08:00:00.000Z", "m1", usage(1000, 500, 2000, 10000)),
                ("2026-09-30T08:05:00.000Z", "m2", usage(0, 0, 0, 0)),
            ],
        )
        transcript(
            self.tr,
            p700,
            "spec",
            "Spec review #700",
            "Repo: x",
            [
                ("2026-09-30T08:00:00.000Z", "m1", usage(2000, 1000, 0, 0)),
                ("2026-09-30T08:01:00.000Z", "m2", usage(0, 0, 0, 0)),
            ],
        )
        transcript(
            self.tr,
            p700,
            "cor",
            "Reviewer",
            "Axis: correctness. Repo: x",
            [
                ("2026-09-30T08:00:00.000Z", "m1", usage(1000, 500, 0, 0)),
                ("2026-09-30T08:02:00.000Z", "m2", usage(0, 0, 0, 0)),
            ],
        )

    def build_forward_files(self):
        """What PRs 701 and 702 leave in the cache before their steps append."""
        s = self.skills
        write_jsonl(
            s / "findings-spec-702.jsonl",
            [finding("P1", "hard", "g.py", "Forward spec finding", axis="spec")],
        )
        write_jsonl(s / "dispositions-702.jsonl", [fixed("P1")])
        transcript(
            self.tr,
            wt(SKILLS_PROJ, 702),
            "fwd",
            "Spec review #702",
            "Repo: x",
            [
                ("2026-09-30T10:00:00.000Z", "m1", usage(1000, 1000, 0, 0)),
                ("2026-09-30T10:00:30.000Z", "m2", usage(0, 0, 0, 0)),
            ],
        )
        write_jsonl(
            s / "findings-verify-701.jsonl",
            [finding("V1", "judgement", "h.py", "Hollow witness", axis="verify")],
        )
        write_jsonl(
            s / "dispositions-701.jsonl",
            [
                fixed("V1"),
                fixed("gemini-gate-1"),
                {
                    "id": "gemini-gate-2",
                    "outcome": "disputed",
                    "reason": "unreachable",
                },
            ],
        )
        transcript(
            self.tr,
            wt(SKILLS_PROJ, 701),
            "ver",
            "Verification pass",
            "Verification of round 1",
            [
                ("2026-09-30T09:00:00.000Z", "m1", usage(1000, 0, 0, 0)),
                ("2026-09-30T09:00:10.000Z", "m2", usage(0, 0, 0, 0)),
            ],
        )
        put(s, 701, "gate", STARTED, COMPLETED, OUT_TWO)
        rec = s / "gemini-adversarial-701-gate.json"
        body = json.loads(rec.read_text())
        body.update(usage_before=f"10 {WINDOW}", usage_after=f"12.5 {WINDOW}")
        rec.write_text(json.dumps(body) + "\n")
        # The weekly audit's record: one finding, 90 s, usage 20 -> 23.
        audit = self.tmp / "gemini-audit-1.json"
        audit.write_text(
            json.dumps(
                {
                    "prs": [703, 704],
                    "range": "aaa..bbb",
                    "status": 0,
                    "started": "2026-10-01T09:00:00-04:00",
                    "completed": "2026-10-01T09:01:30-04:00",
                    "usage_before": f"20 {WINDOW}",
                    "usage_after": f"23 {WINDOW}",
                }
            )
        )
        audit.with_suffix(".out").write_text("Findings:\n- [low] Stale flag (i.py:3)\n")
        (self.tmp / "status").mkdir()
        for mid, text in (
            ("m1", "red\n"),
            ("m2", "green\n"),
            ("w1", "red\n"),
            ("w2", "unknown\n"),
            ("c1", "green\n"),
        ):
            (self.tmp / "status" / mid).write_text(text)

    def append_forward_rows(self):
        st = self.tmp / "status"
        return [
            self.append("--ticket", 702, "--type", "spec"),
            self.append("--ticket", 701, "--type", "verification"),
            self.append("--ticket", 701, "--type", "gemini-gate"),
            self.append(
                "--ticket",
                702,
                "--type",
                "gemini-gate",
                "--skip-reason",
                "usage capped until 2026-10-03",
            ),
            self.run(
                "append",
                "--repo",
                "skills",
                "--ledger",
                self.ledger,
                "--type",
                "gemini-audit",
                "--record",
                self.tmp / "gemini-audit-1.json",
            ),
            self.append(
                "--ticket",
                701,
                "--type",
                "worker-mutation",
                "--mutation-id",
                "m1",
                "--status-file",
                st / "m1",
                "--seconds",
                20,
            ),
            self.append(
                "--ticket",
                701,
                "--type",
                "worker-mutation",
                "--mutation-id",
                "m2",
                "--status-file",
                st / "m2",
                "--seconds",
                10,
            ),
            self.append(
                "--ticket",
                701,
                "--type",
                "witness-mutation",
                "--mutation-id",
                "w1",
                "--status-file",
                st / "w1",
                "--seconds",
                30,
            ),
            self.append(
                "--ticket",
                701,
                "--type",
                "witness-mutation",
                "--mutation-id",
                "w2",
                "--status-file",
                st / "w2",
                "--seconds",
                5,
            ),
            self.append(
                "--ticket",
                701,
                "--type",
                "call-site-mutation",
                "--mutation-id",
                "c1",
                "--status-file",
                st / "c1",
                "--seconds",
                15,
            ),
        ]


@pytest.fixture
def e2e(tmp_path):
    return LedgerEndToEnd(tmp_path)


def test_backfill_then_forward_rows_then_report(e2e):
    e2e.build_pr_700()
    review = e2e.tmp / "review.md"
    old = f'{{"type": "{RETIRED}-gate",  "row_id": "skills/600/{RETIRED}-gate/1/x"}}\n'.encode()
    e2e.ledger.write_bytes(old)
    for args in (
        ["report"],
        ["harvest", "--cache", e2e.cache, "--transcripts", e2e.tr],
    ):
        refused = e2e.run(*args, "--ledger", e2e.ledger)
        assert refused.returncode != 0, args
        assert f"unknown row type '{RETIRED}-gate'" in refused.stderr, args
        assert e2e.ledger.read_bytes() == old
    e2e.ok("migrate", "--ledger", e2e.ledger)
    assert (e2e.tmp / f"ledger.{RETIRED}-archive.jsonl").read_bytes() == old

    e2e.ok(
        "harvest",
        "--cache",
        e2e.cache,
        "--transcripts",
        e2e.tr,
        "--ledger",
        e2e.ledger,
        "--review-file",
        review,
    )

    rows = e2e.rows()
    assert sorted(r["type"] for r in rows.values()) == [
        "correctness",
        "gemini-gate",
        "over-engineering",
        "spec",
        "standards",
    ]
    shared = {
        f["id"]: f["overlap"]
        for r in rows.values()
        for f in r["findings"]
        if f["id"] in ("S1", "P1", "P2")
    }
    assert shared["S1"] == shared["P1"]
    assert shared["P1"] != "unique"
    assert shared["P2"] == "unique"
    spec_tokens = rows["skills/700/spec/1/findings-spec-700"]["cost"]["tokens"]
    assert (spec_tokens["status"], spec_tokens["input"], spec_tokens["output"]) == (
        "known",
        2000,
        1000,
    )
    # a record with no readings is unknown, never zero
    assert (
        rows["skills/700/gemini-gate/1/gemini-adversarial-700-gate"]["cost"][
            "usage_delta"
        ]["status"]
        == "unknown"
    )

    e2e.build_forward_files()
    before = e2e.ledger.read_text()
    missing = e2e.append("--ticket", 799, "--type", "spec")
    assert missing.returncode != 0
    assert e2e.ledger.read_text() == before, "a refused append must write nothing"
    for r in e2e.append_forward_rows():
        assert r.returncode == 0, r.stderr
    rows = e2e.rows()
    assert len(rows) == 5 + 10
    passed = rows["skills/701/gemini-gate/1/gemini-adversarial-701-gate"]["cost"][
        "usage_delta"
    ]
    assert (passed["status"], passed["delta"]) == ("known", 2.5)
    assert {r["outcome"] for r in rows.values() if r["type"] == "witness-mutation"} == {
        "red",
        "unknown",
    }

    for r in e2e.append_forward_rows():
        assert r.returncode == 0, r.stderr
    e2e.ok(
        "harvest",
        "--cache",
        e2e.cache,
        "--transcripts",
        e2e.tr,
        "--ledger",
        e2e.ledger,
        "--review-file",
        review,
    )
    # (A row append wrote stays `append` through a harvest: nothing may differ, origin included.)
    again = e2e.rows()
    assert set(again) == set(rows)
    for row_id, row in rows.items():
        assert again[row_id] == row, row_id

    # 4. The report, every figure worked by hand (default weights: hard 3, judgement 1,
    #    Gemini high 3, medium 2, low 1; overlap split 1/k).
    table = json.loads(
        e2e.ok(
            "report", "--ledger", e2e.ledger, "--prices", e2e.prices, "--format", "json"
        ).stdout
    )["types"]
    got = {t["type"]: t for t in table}
    assert sorted(got) == [
        "call-site-mutation",
        "correctness",
        "gemini-audit",
        "gemini-gate",
        "over-engineering",
        "spec",
        "standards",
        "verification",
        "witness-mutation",
        "worker-mutation",
    ]

    def check(type_, **want):
        for key, value in want.items():
            assert got[type_][key] == value, f"{type_}.{key}"

    # standards: S1 hard shared with P1 -> 3/2. Cost 1000*10 + 500*50 + 2000*12.5 + 10000*1 = $0.07, 300 s.
    # Its over-engineering finding (judgement, fixed, unique) is worth 1 and costs "inside standards".
    check(
        "standards",
        rows=1,
        findings=1,
        value=1.5,
        unique_share=0.0,
        dollars=0.07,
        wall_clock_seconds=300,
        value_per_dollar=round((1.5 + 1.0) / 0.07, 4),
        unknown_cost_rows=0,
    )
    check(
        "over-engineering", rows=1, findings=1, value=1.0, cost_note="inside standards"
    )
    # spec 700: P1 3/2 and P2 disputed 0; spec 702: P1 hard unique 3. Cost $0.07 + $0.06, 60 s + 30 s.
    check(
        "spec",
        rows=2,
        findings=3,
        value=4.5,
        dispute_rate=1 / 3,
        leftover_rate=0.0,
        dollars=0.13,
        wall_clock_seconds=90,
        value_per_dollar=round(4.5 / 0.13, 4),
    )
    assert got["spec"]["unique_share"] == pytest.approx(2 / 3)
    # correctness: C1 hard 3, C2 leftover 0 and its own rate. Cost 1000*10 + 500*50 = $0.035.
    check(
        "correctness",
        rows=1,
        findings=2,
        value=3.0,
        leftover_rate=0.5,
        dispute_rate=0.0,
        dollars=0.035,
        value_per_dollar=round(3 / 0.035, 4),
    )
    # verification: V1 judgement 1, $0.01.
    check(
        "verification",
        rows=1,
        findings=1,
        value=1.0,
        dollars=0.01,
        value_per_dollar=100.0,
    )
    # Gemini pass: #700's high is fixed (3) and its medium left over; #701's high is fixed (3) and its
    # medium disputed, at 12.5 - 10 points of usage; #700's record has no readings. #702's pass was
    # skipped: a known zero, not a clean pass.
    check(
        "gemini-gate",
        rows=3,
        skipped_rows=1,
        refused_rows=0,
        clean_rows=0,
        findings=4,
        value=6.0,
        leftover_rate=0.25,
        dispute_rate=0.25,
        usage_percent=2.5,
        unknown_usage_rows=1,
        wall_clock_seconds=300,
    )
    # The audit: one finding the controller has still to confirm, so no value; 23 - 20 points, 90 s.
    check(
        "gemini-audit",
        rows=1,
        findings=1,
        value=0.0,
        unknown_outcomes=1,
        audited_prs=2,
        usage_percent=3.0,
        wall_clock_seconds=90,
    )
    # Mutations: red rate leaves unknown out and counts it beside.
    check("worker-mutation", rows=2, red_rate=0.5, unknown_mutations=0)
    check("witness-mutation", rows=2, red_rate=1.0, unknown_mutations=1)
    check("call-site-mutation", rows=1, red_rate=0.0, unknown_mutations=0)

    md = e2e.ok("report", "--ledger", e2e.ledger, "--prices", e2e.prices).stdout
    assert "| standards | 1 | 1 | 1.50 |" in md
    assert "| over-engineering | 1 | 1 | 1.00 |" in md
    # The markdown row of the pass: 1 skipped, no clean pass, usage 2.5 with one reading unknown.
    gate = next(line for line in md.splitlines() if line.startswith("| gemini-gate "))
    cells = [c.strip() for c in gate.strip("|").split("|")]
    assert cells[11:17] == ["0", "1", "0", "n/a", "2.5", "1"]
    assert "inside standards" in md
