"""End-to-end test for rationing the Gemini pass by PR size, with a weekly audit of the PRs that
skipped it.

One repo's week, driven through every command the spec's slices built, in the order a controller
uses them. Each step reads what the step before it wrote; every expected number is worked by hand
from the fixture, never read back from the module:

  1. The Gemini pass (`gemini-gate-run.py`) on four PRs, each measured from its own branch against
     `main` and then squash merged (#1358, #1359, #2247):
       PR #101, ticket 11: 120 counted lines beside 600 lines of tests and Markdown, usage 40%
         -> `skipped: under size threshold (120 < 300)`, a `gemini-gate` skip row, reason `size`.
       PR #102, ticket 12: 50 counted lines, ticket labelled `needs-gemini`, usage 40%
         -> `ran, 1 findings`: the label forces the pass past the size check, and `agy` reviews it.
       PR #103, ticket 13: exactly 300 counted lines, usage 75%
         -> `skipped: usage 75% at or above reserve ceiling 70%`, a skip row, reason `ceiling`.
       PR #104, ticket 14: 50 counted lines, labelled `needs-gemini`, usage 75%
         -> skipped at the ceiling: the label lifts the size check only. A skip row, `ceiling`.
     With the kill switch present the gate answers 20 for every PR, before the size check.
  2. The retired pass's types are gone (#2244): `review_ledger.py append --type <RETIRED>-gate`
     is refused, and writes nothing.
  3. The weekly audit (#1361, #1362), usage still 75%: `--audit` lifts the ceiling, the range is the
     three skipped PRs and not #102 (which had its pass), the dry run's finding is attributed to the
     audited PR that touched its file, one `gemini-audit` ledger row lists the three PRs, and the
     `next:` line names the newest merge.
  4. `mark` moves the audit mark to that sha; the next run finds nothing and stops with 3, recording
     a `gemini-audit` skip row with reason `empty`. At 100% usage the audit stops at the gate with 20,
     recording a skip row with the gate's cap line: `--audit` lifts the ceiling, never the cap.
  5. `review_ledger.py report --format json` counts what the week wrote: four `gemini-gate` rows,
     three skipped and #102's one pass; three `gemini-audit` rows, two skipped, three audited PRs.

Seam: `bash tests/all.sh`. HOME, the ledger, the review cache and
the trial doc are temporary, `gh` and `agy` are fakes on PATH, and the audit
runs its own `--dry-run`, so nothing reaches the real kill switch, `~/.cache`,
GitHub or the Gemini quota.

Blind to: anything a human reads rather than a test asserts: whether a model follows a skill's
prose, whether a present `SKILL.md` instruction is also unambiguous, and the harness behaviours
around them (a hook denying a step, a worker spinning on no-op tool calls, a pane closing before a
question is answered, #925). So a green run here does not show that a worker at `implement/
SKILL.md` § The Gemini pass launches the pass with every ticket of its clump; that the real `agy`
answers as the stub does; or that the controller running the audit confirms and files its
findings. No real `agy` run is made.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "implement"))
import gemini_gate_fixtures
from gemini_audit_fixtures import AuditEnv
from gemini_audit_test import FINDINGS_OUT
from gemini_usage_fixtures import buckets, reply

GATE = ROOT / "implement" / "gemini-usage-gate.py"
PASS = ROOT / "implement" / "gemini-gate-run.py"
AUDIT = ROOT / "implement" / "gemini-audit.py"
LEDGER_CLI = ROOT / "multi-axis-code-review" / "review_ledger.py"
WEEK = "2026-09-2{}T12:00:00+00:00"
# The pass this one replaced: its ledger types are refused.
RETIRED = "codex"


FINDING = [
    {"severity": "low", "title": "A name", "file": "lib/b.py", "lines": "1", "body": ""}
]


def lines(n, tag):
    return "".join(f"{tag} line {i}\n" for i in range(n))


class Week(AuditEnv):
    def pr(self, pr, ticket, files, labels=(), day=1):
        """Open PR `pr` for `ticket` on its own branch with `files` ({path: line count}), run the
        Gemini pass on it from there as § Review does, then squash-merge it onto main.
        Returns (the pass's PR-body line, merge sha)."""
        self.issues[str(ticket)] = {
            "body": f"Ticket {ticket}.",
            "comments": [],
            "labels": [{"name": n} for n in labels],
        }
        self.git("checkout", "-q", "-b", f"pr-{pr}", "main")
        for path, n in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(lines(n, path))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"work for {ticket}", date=WEEK.format(day))
        body = self.tmp / "body.md"
        body.write_text(f"Ticket {ticket}.")
        ran = self.run_cli(
            PASS,
            *("--ticket", ticket, "--body-file", body, "--base", "main"),
            *("--ledger", self.ledger),
        )
        assert ran.returncode == 0, ran.stdout + ran.stderr
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", f"pr-{pr}")
        self.git(
            "commit",
            "-q",
            "-m",
            f"Work for {ticket} (#{pr})\n\nCloses #{ticket}\n",
            date=WEEK.format(day),
        )
        self.git("branch", "-q", "-D", f"pr-{pr}")
        return ran.stdout.strip().splitlines()[-1], self.git("rev-parse", "HEAD")

    def run_cli(self, script, *args):
        env = {
            **self.env,
            "FAKE_ISSUES": json.dumps(self.issues),
            # `agy` reads what the cache the audit's gate reads holds.
            "FAKE_AGY": json.dumps(reply(buckets(weekly=self.weekly))),
            "FAKE_REVIEW": json.dumps(FINDING),
        }
        return subprocess.run(
            [sys.executable, script, *map(str, args)],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
        )

    def append(self, *args):
        return self.run_cli(
            LEDGER_CLI, "append", "--repo", "skills", "--ledger", self.ledger, *args
        )

    def set_usage(self, pct):
        self.weekly = pct
        super().set_usage(pct)

    def skip_reasons(self):
        return [(r["ticket"], r.get("skip_reason")) for r in self.rows("gemini-gate")]


@pytest.fixture
def week(tmp_path):
    w = Week(tmp_path)
    gemini_gate_fixtures.install(w.bin)
    return w


def test_a_week_of_rationed_gates_then_the_audit_of_what_they_skipped(week):
    w = week
    line, _ = w.pr(
        101,
        11,
        {"lib/a.py": 120, "lib/a_test.py": 200, "tests/t.sh": 200, "docs/a.md": 200},
    )
    assert line == "Gemini pass: skipped: under size threshold (120 < 300)"

    line, _ = w.pr(102, 12, {"lib/b.py": 50}, labels=["needs-gemini"], day=2)
    assert line == "Gemini pass: ran, 1 findings"

    w.set_usage(75)
    line, _ = w.pr(103, 13, {"lib/c.py": 300}, day=3)
    assert line.startswith(
        "Gemini pass: skipped: usage 75% at or above reserve ceiling 70%, resets "
    ), line

    line, m104 = w.pr(104, 14, {"lib/d.py": 50}, labels=["needs-gemini"], day=4)
    assert "reserve ceiling 70%" in line
    assert w.skip_reasons() == [
        (11, "size"),
        (12, None),
        (13, "ceiling"),
        (14, "ceiling"),
    ]

    # The kill switch answers before the size check: even a small PR reads 20, never 40.
    w.git("checkout", "-q", "-b", "pr-105", "main")
    (w.repo / "lib" / "e.py").write_text(lines(10, "e"))
    w.git("add", "-A")
    w.git("commit", "-q", "-m", "small")
    w.issues["15"] = {"body": "", "comments": [], "labels": []}
    w.kill_switch()
    r = w.run_cli(GATE, "--base", "main", "--tickets", "15")
    assert r.returncode == 20, r.stdout
    assert "gemini reviews off" in r.stdout
    (w.tmp / ".config" / "agent-skills" / "gemini-reviews-off").unlink()
    w.git("checkout", "-q", "main")
    w.git("branch", "-q", "-D", "pr-105")

    before = w.ledger.read_bytes()
    r = w.append(
        "--ticket", 12, "--type", f"{RETIRED}-gate", "--skip-reason", "ceiling"
    )
    assert r.returncode == 2
    assert f"invalid choice: '{RETIRED}-gate'" in r.stderr
    assert w.ledger.read_bytes() == before

    # The weekly audit, still at 75%: the ceiling is lifted for it, and it reviews exactly the
    # three PRs that skipped their gate.
    out = w.tmp / "findings.out"
    out.write_text(FINDINGS_OUT.replace("(a:3-9)", "(lib/c.py:3-9)"))
    r = w.run_cli(
        AUDIT,
        "run",
        "--base",
        "main",
        "--ledger",
        w.ledger,
        "--cache",
        w.cache,
        "--trial",
        w.trial,
        "--dry-run",
        "--simulate-out",
        out,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"audit range {w.root}..{m104}: PR #101, PR #103, PR #104\n" in r.stdout
    assert "PR #102" not in r.stdout
    assert (
        "finding 1 [high] The gate reads an absent answer as a pass (lib/c.py) — "
        "PR #103 ticket #13"
    ) in r.stdout
    assert (
        f"next: confirm and file each finding (implement/gemini-audit.md), then "
        f"`gemini-audit.py mark --sha {m104}`"
    ) in r.stdout
    [audit] = w.rows("gemini-audit")
    assert audit["prs"] == [101, 103, 104]
    assert audit["range"] == f"{w.root}..{m104}"
    brief = next(w.cache.glob("gemini-audit-*-brief.md")).read_text()
    for pr, ticket, reason in (
        (101, 11, "size"),
        (103, 13, "ceiling"),
        (104, 14, "ceiling"),
    ):
        assert f"- PR #{pr} (ticket #{ticket}, skipped for {reason})" in brief

    r = w.run_cli(
        AUDIT, "mark", "--sha", m104, "--date", "2026-09-25", "--trial", w.trial
    )
    assert r.returncode == 0, r.stderr
    assert f"- skills: 2026-09-25 {m104}" in w.trial.read_text()
    r = w.run_cli(
        AUDIT,
        "run",
        "--base",
        "main",
        "--ledger",
        w.ledger,
        "--cache",
        w.cache,
        "--trial",
        w.trial,
        "--dry-run",
    )
    assert r.returncode == 3, r.stdout + r.stderr
    assert "nothing to audit" in r.stdout
    assert [a["skip_reason"] for a in w.rows("gemini-audit")[1:]] == ["empty"]
    w.set_usage(100)
    r = w.run_cli(
        AUDIT,
        "run",
        "--base",
        "main",
        "--ledger",
        w.ledger,
        "--cache",
        w.cache,
        "--trial",
        w.trial,
        "--dry-run",
    )
    assert r.returncode == 20, r.stdout + r.stderr
    assert "gemini usage 100% — capped" in r.stdout
    assert "gemini usage 100% — capped" in w.rows("gemini-audit")[2]["skip_reason"]

    r = w.run_cli(LEDGER_CLI, "report", "--ledger", w.ledger, "--format", "json")
    assert r.returncode == 0, r.stderr
    by_type = {t["type"]: t for t in json.loads(r.stdout)["types"]}
    assert (by_type["gemini-gate"]["rows"], by_type["gemini-gate"]["skipped_rows"]) == (
        4,
        3,
    )
    assert (
        by_type["gemini-audit"]["rows"],
        by_type["gemini-audit"]["skipped_rows"],
        by_type["gemini-audit"]["audited_prs"],
    ) == (3, 2, 3)
