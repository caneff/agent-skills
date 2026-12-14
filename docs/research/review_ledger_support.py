"""Fixture builders and command runners shared by the review_ledger and
tally_review_axes suites. Each suite reads what a subcommand prints on a
fixture tree, with HOME in a temp dir so nothing reaches the real ~/.cache or
~/.claude."""
# test-only: the review_ledger suites'

import json
import os
import subprocess
import sys
from pathlib import Path

import review_ledger_transcript_support as layer

SCRIPT = (
    Path(__file__).resolve().parent.parent.parent
    / "multi-axis-code-review"
    / "review_ledger.py"
)


def build_cache(root: Path) -> None:
    """The harvest fixture. Ticket 100 is one PR with three axes, an OE finding,
    two reviewers raising the same finding, every drifted outcome label and a
    disposition with no severity. 101 has a findings sidecar and no dispositions
    file. 102 is a verification pass. 103 sits under the alias repo directory."""
    skills = root / "skills"
    layer.write_jsonl(
        skills / "findings-standards-100.jsonl",
        [
            layer.finding("S1", "hard", "a.py", "Duplicated helper loader"),
            layer.finding("S2", "judgement", "b.py", "Long function"),
            layer.finding("OE1", "judgement", "c.py", "Unneeded wrapper class"),
        ],
    )
    layer.write_jsonl(
        skills / "findings-spec-100.jsonl",
        [
            layer.finding(
                "P1", "hard", "./a.py", "duplicated loader helper", axis="spec"
            ),
            layer.finding("P2", "judgement", "d.py", "Missing test", axis="spec"),
        ],
    )
    layer.write_jsonl(
        skills / "findings-correctness-100.jsonl",
        [
            layer.finding(
                "C1", "hard", "e.py", "Crash on empty input", axis="correctness"
            ),
            layer.finding(
                "C2", "judgement", "f.py", "Stale docstring", axis="correctness"
            ),
            layer.finding(
                "C3", "judgement", "f.py", "Overflow moved", axis="correctness"
            ),
            layer.finding(
                "C4", "judgement", "f.py", "Second drift one", axis="correctness"
            ),
            layer.finding(
                "C5", "judgement", "f.py", "Second drift two", axis="correctness"
            ),
            layer.finding(
                "C6", "judgement", "f.py", "Second drift three", axis="correctness"
            ),
            layer.finding(
                "C7", "judgement", "f.py", "Second drift four", axis="correctness"
            ),
            layer.finding(
                "C8", "judgement", "f.py", "Second drift five", axis="correctness"
            ),
        ],
    )
    layer.write_jsonl(
        skills / "dispositions-100.jsonl",
        [
            {"id": "S1", "outcome": "fixed", "sha": "aaa1111"},
            {"id": "S2", "outcome": "partial", "sha": "bbb2222"},
            {
                "id": "OE1",
                "outcome": "leftover",
                "file": "c.py",
                "title": "x",
                "severity": "judgement, PLAUSIBLE",
                "text": "kept",
            },
            {"id": "P1", "outcome": "fixed", "sha": "aaa1111"},
            {
                "id": "P2",
                "outcome": "not-fixed",
                "reason": "disputed: unreachable here",
            },
            {"id": "C1", "outcome": "fixed-with-regression", "sha": "ccc3333"},
            {"id": "C2", "outcome": "not_fixed", "text": "left for the sweep"},
            {
                "id": "C3",
                "outcome": "not-fixed",
                "reason": "rewrap moved the overflow rather than removing it",
            },
            {"id": "C4", "outcome": "regression"},
            {"id": "C5", "outcome": "contested"},
            {"id": "C6", "outcome": "open"},
            {"id": "C7", "outcome": "new"},
            {"id": "C8", "outcome": ["fixed"]},
            {
                "id": "gemini-gate-1",
                "outcome": "leftover",
                "file": "z.py",
                "title": "t",
                "severity": "medium",
                "text": "gemini leftover",
            },
        ],
    )
    layer.write_jsonl(
        skills / "findings-standards-101.jsonl",
        [
            layer.finding("S1", "hard", "g.py", "No dispositions file for this one"),
        ],
    )
    layer.write_jsonl(
        skills / "findings-verify-102.jsonl",
        [
            layer.finding("V1", "judgement", "h.py", "Hollow witness", axis="verify"),
        ],
    )
    layer.write_jsonl(
        skills / "dispositions-102.jsonl",
        [
            {"id": "V1", "outcome": "not-fixed"},
        ],
    )
    layer.write_jsonl(
        root / "agent-skills" / "findings-spec-103.jsonl",
        [
            layer.finding("P1", "judgement", "i.py", "Wrong flag", axis="spec"),
        ],
    )
    layer.write_jsonl(
        root / "agent-skills" / "dispositions-103.jsonl",
        [
            {"id": "P1", "outcome": "fixed-partial", "sha": "ddd4444"},
        ],
    )
    # 104: an OE finding whose file and title match a standards finding of its own run.
    layer.write_jsonl(
        skills / "findings-standards-104.jsonl",
        [
            layer.finding("S1", "judgement", "x.py", "Dead branch"),
            layer.finding("OE1", "judgement", "x.py", "dead branch"),
        ],
    )
    layer.write_jsonl(
        skills / "dispositions-104.jsonl",
        [
            {"id": "S1", "outcome": "fixed", "sha": "e"},
            {"id": "OE1", "outcome": "fixed", "sha": "e"},
        ],
    )
    # 105: same title, different files: not the same finding.
    layer.write_jsonl(
        skills / "findings-standards-105.jsonl",
        [layer.finding("S1", "judgement", "y.py", "Same title here")],
    )
    layer.write_jsonl(
        skills / "findings-spec-105.jsonl",
        [layer.finding("P1", "judgement", "z.py", "Same title here", axis="spec")],
    )
    layer.write_jsonl(
        skills / "dispositions-105.jsonl",
        [
            {"id": "S1", "outcome": "fixed", "sha": "e"},
            {"id": "P1", "outcome": "fixed", "sha": "e"},
        ],
    )
    # 106: a round-2 file, its ids round-prefixed, one of them an OE.
    layer.write_jsonl(
        skills / "findings-standards-106-r2.jsonl",
        [
            layer.finding("r2-S1", "judgement", "k.py", "Round two thing"),
            layer.finding("r2-OE1", "judgement", "k.py", "Round two cut"),
        ],
    )
    layer.write_jsonl(
        skills / "dispositions-106.jsonl",
        [
            {"id": "r2-S1", "outcome": "fixed", "sha": "e"},
            {"id": "r2-OE1", "outcome": "fixed", "sha": "e"},
        ],
    )
    # 107-108: a multi-ticket clump, dispositions named for the whole clump.
    layer.write_jsonl(
        skills / "findings-spec-107-108.jsonl",
        [layer.finding("P1", "hard", "m.py", "Clump finding", axis="spec")],
    )
    layer.write_jsonl(
        skills / "dispositions-107-108.jsonl",
        [{"id": "P1", "outcome": "fixed", "sha": "e"}],
    )
    # 109: off-pattern names, listed and not harvested.
    layer.write_jsonl(
        skills / "findings-spec2-109.jsonl",
        [layer.finding("P1", "hard", "n.py", "Misnamed", axis="spec")],
    )
    layer.write_jsonl(
        skills / "dispositions-109-v2.jsonl",
        [{"id": "P1", "outcome": "fixed", "sha": "e"}],
    )
    # 110: an empty sidecar. 111: one good line and one truncated line.
    (skills / "findings-correctness-110.jsonl").write_text("")
    (skills / "findings-spec-111.jsonl").write_text(
        json.dumps(
            layer.finding("P1", "judgement", "q.py", "Half written", axis="spec")
        )
        + '\n{"id": "P2", "sev'
    )
    layer.write_jsonl(
        skills / "dispositions-111.jsonl",
        [{"id": "P1", "outcome": "fixed", "sha": "e"}],
    )
    # 112: a plainly named file whose every id is round 2 holds no round-1 run.
    layer.write_jsonl(
        skills / "findings-spec-112.jsonl",
        [layer.finding("r2-P1", "judgement", "w.py", "Later round", axis="spec")],
    )
    layer.write_jsonl(
        skills / "dispositions-112.jsonl",
        [{"id": "r2-P1", "outcome": "fixed", "sha": "e"}],
    )
    # A scratch directory is not a review directory.
    layer.write_jsonl(
        root / "scratch-9" / "findings-spec-999.jsonl",
        [
            layer.finding("P1", "hard", "x.py", "scratch", axis="spec"),
        ],
    )


def run(*args, home: Path):
    env = dict(os.environ, HOME=str(home))
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        env=env,
    )


def section(text: str, heading: str) -> str:
    """The body of one `## <heading>` section of the review file."""
    return text.split(f"## {heading}")[1].split("\n## ")[0]


class Env:
    """One test's temp tree: its HOME, the ledger and review file the commands write."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.home = tmp / "home"
        self.home.mkdir()
        self.ledger = tmp / "ledger.jsonl"
        self.review = tmp / "review.md"

    def run(self, *args):
        return run(*args, home=self.home)

    def harvest(self, cache: Path):
        result = self.run(
            "harvest",
            "--cache",
            cache,
            "--ledger",
            self.ledger,
            "--review-file",
            self.review,
        )
        assert result.returncode == 0, result.stderr
        return result

    def rows(self):
        """The ledger's rows by row id; none when no command has written it yet."""
        return (
            {
                r["row_id"]: r
                for r in map(json.loads, self.ledger.read_text().splitlines())
            }
            if self.ledger.exists()
            else {}
        )


def build_cost_fixture(root: Path) -> tuple[Path, Path]:
    cache, tr = root / "cache", root / "projects"
    skills, other = cache / "skills", cache / "otherrepo"
    for n in (401, 402):
        layer.write_jsonl(
            skills / f"findings-standards-{n}.jsonl",
            [layer.finding("S1", "hard", "a.py", f"Thing {n}")],
        )
        layer.write_jsonl(
            skills / f"dispositions-{n}.jsonl",
            [{"id": "S1", "outcome": "fixed", "sha": "e"}],
        )
    layer.write_jsonl(
        skills / "findings-spec-405.jsonl",
        [layer.finding("P1", "hard", "a.py", "Thing 405", axis="spec")],
    )
    layer.write_jsonl(
        skills / "dispositions-405.jsonl",
        [{"id": "P1", "outcome": "fixed", "sha": "e"}],
    )
    layer.write_jsonl(
        skills / "findings-standards-400.jsonl",
        [
            layer.finding("S1", "hard", "a.py", "Thing 400"),
            layer.finding("OE1", "judgement", "c.py", "Wrapper"),
        ],
    )
    layer.write_jsonl(
        skills / "findings-spec-400.jsonl",
        [layer.finding("P1", "judgement", "d.py", "Spec thing", axis="spec")],
    )
    layer.write_jsonl(
        skills / "findings-correctness-400.jsonl",
        [layer.finding("C1", "judgement", "e.py", "Corr thing", axis="correctness")],
    )
    layer.write_jsonl(
        skills / "dispositions-400.jsonl",
        [{"id": i, "outcome": "fixed", "sha": "e"} for i in ("S1", "OE1", "P1", "C1")],
    )
    layer.write_jsonl(
        skills / "findings-verify-403.jsonl",
        [layer.finding("V1", "judgement", "v.py", "Hollow", axis="verify")],
    )
    layer.write_jsonl(
        skills / "dispositions-403.jsonl",
        [{"id": "V1", "outcome": "fixed", "sha": "e"}],
    )
    layer.write_jsonl(
        skills / "findings-standards-404-r2.jsonl",
        [layer.finding("r2-S1", "hard", "r.py", "Round two")],
    )
    layer.write_jsonl(
        skills / "dispositions-404.jsonl",
        [{"id": "r2-S1", "outcome": "fixed", "sha": "e"}],
    )
    layer.write_jsonl(
        other / "findings-standards-400.jsonl",
        [layer.finding("S1", "hard", "o.py", "Other repo")],
    )
    layer.write_jsonl(
        other / "dispositions-400.jsonl", [{"id": "S1", "outcome": "fixed", "sha": "e"}]
    )
    p400 = layer.wt(layer.SKILLS_PROJ, 400)
    # Standards: one streamed message (two lines, the second final) and one more; 330 s.
    layer.transcript(
        tr,
        p400,
        "std",
        "Standards axis review of #400 diff",
        "Axis: **Standards**. Repo: x",
        [
            ("2026-09-20T10:00:00.000Z", "m1", layer.usage(2, 1, 100, 10)),
            ("2026-09-20T10:00:05.000Z", "m1", layer.usage(2, 50, 100, 10)),
            ("2026-09-20T10:05:30.000Z", "m2", layer.usage(3, 70, 20, 200)),
        ],
    )
    layer.transcript(
        tr,
        p400,
        "spec",
        "Spec review #400",
        "Repo: x",
        [
            ("2026-09-20T10:00:00.000Z", "m1", layer.usage(10, 20, 30, 40)),
            ("2026-09-20T10:01:00.000Z", "m2", layer.usage(0, 0, 0, 0)),
        ],
    )
    # A generic description: the axis comes from the first message.
    layer.transcript(
        tr,
        p400,
        "cor",
        "Reviewer",
        "Axis: correctness. Repo: x",
        [("2026-09-20T10:00:00.000Z", "m1", layer.usage(1, 2, 3, 4))],
    )
    layer.transcript(
        tr,
        layer.wt(layer.OTHER_PROJ, 400),
        "oth",
        "Standards review #400",
        "Repo: y",
        [("2026-09-21T09:00:00.000Z", "m1", layer.usage(7, 7, 7, 7))],
    )
    layer.transcript(
        tr,
        layer.wt(layer.SKILLS_PROJ, 402),
        "nou",
        "Standards review #402",
        "Repo: x",
        [
            ("2026-09-20T11:00:00.000Z", "m1", None),
            ("2026-09-20T11:02:00.000Z", "m2", None),
        ],
    )
    layer.transcript(
        tr,
        layer.wt(layer.SKILLS_PROJ, 403),
        "ver",
        "Verification pass",
        "Verification of round 1",
        [("2026-09-20T12:00:00.000Z", "m1", layer.usage(5, 5, 5, 5))],
    )
    layer.transcript(
        tr,
        layer.wt(layer.SKILLS_PROJ, 404),
        "rnd",
        "Standards review round-2 #404",
        "Repo: x",
        [("2026-09-20T13:00:00.000Z", "m1", layer.usage(6, 6, 6, 6))],
    )
    layer.transcript(
        tr,
        layer.wt(layer.SKILLS_PROJ, 405),
        "sp1",
        "Spec review #405",
        "Repo: x",
        [("2026-09-20T14:00:00.000Z", "m1", layer.usage(1, 1, 1, 1))],
    )
    layer.transcript(
        tr,
        layer.wt(layer.SKILLS_PROJ, 405),
        "sp2",
        "Spec review #405 retry",
        "Repo: x",
        [("2026-09-20T14:10:00.000Z", "m1", layer.usage(2, 2, 2, 2))],
        session="s2",
    )
    # A verification pass whose findings sidecar was never written: still a run.
    layer.transcript(
        tr,
        layer.wt(layer.SKILLS_PROJ, 406),
        "vno",
        "Verify dispositions #406",
        "Repo: x",
        [("2026-09-20T15:00:00.000Z", "m1", layer.usage(9, 9, 9, 9))],
    )
    # Not attributable: no ticket anywhere.
    layer.transcript(
        tr,
        layer.SKILLS_PROJ,
        "lost",
        "Standards review",
        "Repo: x",
        [("2026-09-20T16:00:00.000Z", "m1", layer.usage(99, 99, 99, 99))],
    )
    # Not a diff-reviewer: ignored.
    layer.transcript(
        tr,
        p400,
        "gp",
        "Standards review #400",
        "Repo: x",
        [("2026-09-20T16:00:00.000Z", "m1", layer.usage(500, 500, 500, 500))],
        agent_type="general-purpose",
    )
    (tr / p400 / "s1" / "subagents" / "agent-bad.meta.json").write_text("")
    layer.add_edge_cases(cache, tr)
    return cache, tr


def report_rows():
    def f(fid, sev, outcome, overlap="unique", k=1):
        return {
            "id": fid,
            "severity": sev,
            "outcome": outcome,
            "partial": False,
            "overlap": overlap,
            "k": k,
        }

    def row(rid, typ, findings, findings_status="known"):
        return {
            "row_id": rid,
            "repo": "skills",
            "ticket": 1,
            "type": typ,
            "round": 1,
            "findings": findings,
            "status": {"fields": {"findings": {"status": findings_status}}},
            "cost": {"tokens": {"status": "unknown", "reason": "n/a"}},
        }

    return [
        row(
            "r1",
            "standards",
            [
                f("a", "hard", "fixed"),
                f("b", "judgement", "filed", "shared", 2),
                f("c", "hard", "leftover"),
                f("d", "judgement", "disputed"),
                f("e", "judgement", "unknown"),
            ],
            "unknown",
        ),
        row(
            "r2",
            "spec",
            [
                f("f", "hard", "fixed", "shared", 2),
                f("g", "weird", "fixed"),
            ],
        ),
    ]


def cost_rows():
    """Rows with cost, computed by hand in CostReportTest. Prices are per million tokens."""

    def fnd(fid, sev, outcome="fixed", overlap="unique", k=1):
        return {
            "id": fid,
            "severity": sev,
            "outcome": outcome,
            "partial": False,
            "overlap": overlap,
            "k": k,
        }

    def row(rid, typ, model, tokens, secs, findings, findings_status="known", ticket=1):
        tk = {"status": "known", **tokens} if isinstance(tokens, dict) else tokens
        wall = (
            {"status": "known", "seconds": secs}
            if secs is not None
            else {"status": "unknown", "reason": "x"}
        )
        return {
            "row_id": rid,
            "repo": "skills",
            "ticket": ticket,
            "type": typ,
            "round": 1,
            "model": model,
            "findings": findings,
            "status": {"fields": {"findings": {"status": findings_status}}},
            "cost": {"tokens": tk, "wall_clock": wall},
        }

    def tok(i=0, o=0, cw=0, cr=0):
        return {"input": i, "output": o, "cache_write": cw, "cache_read": cr}

    inside = {"status": "inside-standards", "reason": "in standards"}
    return [
        row(
            "A",
            "standards",
            "m-opus",
            tok(1_000_000, 100_000, 200_000, 3_000_000),
            100,
            [fnd("a", "hard")],
        ),
        row(
            "B",
            "standards",
            "m-opus",
            tok(2_000_000),
            50,
            [fnd("b", "judgement")],
            ticket=2,
        ),
        row(
            "C",
            "standards",
            "m-opus",
            {"status": "unknown", "reason": "transcript has no usage block"},
            None,
            [fnd("c", "hard")],
            ticket=3,
        ),
        row("D", "standards", "m-unpriced", tok(10), 5, [fnd("d", "hard")], ticket=4),
        row(
            "E", "over-engineering", None, inside, None, [fnd("e", "judgement")]
        ),  # A's ticket
        row(
            "E3", "over-engineering", None, inside, None, [fnd("e3", "hard")], ticket=3
        ),  # C's: cost unknown
        row(
            "E4", "over-engineering", None, inside, None, [fnd("e4", "hard")], ticket=4
        ),  # D's: unpriced
        dict(
            row("E2", "over-engineering", None, inside, None, []),
            cost={"tokens": inside, "wall_clock": inside},
        ),
        row(
            "F",
            "spec",
            "m-sonnet",
            tok(1_000_000, 1_000_000),
            60,
            [fnd("f", "hard", "fixed", "shared", 2)],
        ),
        row(
            "G",
            "spec",
            "m-sonnet",
            {"status": "unknown", "reason": "no transcript"},
            None,
            [],
            "unknown",
        ),
        # H: a priced run whose sidecar was never written; its $3 must stay out of value per dollar.
        row("H", "spec", "m-sonnet", tok(1_000_000), 10, [], "unknown"),
    ]


PRICES = {
    "m-opus": {"input": 15, "output": 75, "cache_write": 18.75, "cache_read": 1.5},
    "m-sonnet": {"input": 3, "output": 15, "cache_write": 3.75, "cache_read": 0.3},
}
