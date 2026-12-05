"""Closing end-to-end test of spec #2241: Gemini in the review roles the retired engine held.

Drives the spec's acceptance through the commands a controller, a worker or Claude runs, against
a stub `agy` first on PATH (recorded `/usage` JSON and canned findings), a fake `gh`, a real git
repo and HOME a temp dir. Every expected value is worked by hand from the fixture below:

  * the usage gate: proceed, size skip, reserve ceiling, kill switch, missing fraction, 1970 reset;
  * the Gemini pass: its ledger row and PR-body line, and `agy`'s "quota reached" as a capped skip;
  * the weekly audit: its range over the PRs that skipped, and its `gemini-audit` row;
  * the ledger: the strict reader refusing the retired rows and an unknown type, and `migrate`;
  * the status-line cell, read off the cache one gate run wrote;
  * `fresh-eyes`: the 30 % floor and the research note it writes.

Seam: `bash tests/all.sh`.

Blind to: anything a human reads rather than a test asserts: whether a model follows a skill's
prose, whether a present `SKILL.md` instruction is also unambiguous, and the harness behaviours
around them (a hook denying a step, a worker spinning on no-op tool calls, a pane closing before a
question is answered, #925)
"""

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "implement"))
import gemini_gate_fixtures
from gemini_audit_fixtures import AuditEnv

GATE = ROOT / "implement" / "gemini-usage-gate.py"
PASS = ROOT / "implement" / "gemini-gate-run.py"
AUDIT = ROOT / "implement" / "gemini-audit.py"
LEDGER = ROOT / "multi-axis-code-review" / "review_ledger.py"
CELL = ROOT / "flow" / "ccstatusline-table" / "helpers" / "gemini-usage.py"
FRESH = ROOT / "fresh-eyes" / "fresh_eyes.py"
RETIRED = "co" + "dex"

NOW = int(time.time())
WEEK_RESET = NOW + 6 * 86400 + 600  # 6 days 10 minutes out: the cell says `6d`
FIVE_RESET = NOW + 3 * 3600


def iso(epoch):
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def usage(weekly_left=0.875, five_left=0.97, week_reset=None, drop=None):
    """`agy -p /usage --output-format json` as the real one answers, Gemini group first."""
    weekly = {
        "id": "gemini-weekly",
        "remaining_fraction": weekly_left,
        "reset_time": week_reset or iso(WEEK_RESET),
    }
    if drop:
        del weekly[drop]
    five = {
        "id": "gemini-5h",
        "remaining_fraction": five_left,
        "reset_time": iso(FIVE_RESET),
    }
    other = [
        {
            "id": "3p-weekly",
            "remaining_fraction": 1,
            "reset_time": "1970-01-01T00:00:00Z",
        }
    ]
    return json.dumps(
        {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {"name": "Gemini Models", "buckets": [weekly, five]},
                        {"name": "Claude and GPT models", "buckets": other},
                    ]
                },
            },
        }
    )


FINDING = {
    "severity": "medium",
    "title": "A reset of 1970 reads as headroom",
    "file": "lib/gate.py",
    "lines": "4-6",
    "body": "No reading is not 0 %.",
}
SIMULATED_AUDIT = """Findings:
- [high] The size check counts Markdown (lib/small.py:1-2)
"""


def lines(n, tag):
    return "".join(f"{tag} {i}\n" for i in range(n))


class World(AuditEnv):
    """AuditEnv's repo `skills`, fake `gh`, ledger, review cache and audit log, with the review
    stub as `agy` and no usage cache: every reading comes from the stub's `/usage` answer."""

    def __init__(self, tmp):
        super().__init__(tmp)
        gemini_gate_fixtures.install(self.bin)
        self.usage.unlink()
        self.agy = usage()

    def run(self, script, *args, **env):
        return subprocess.run(
            [sys.executable, script, *map(str, args)],
            cwd=self.repo,
            env={
                **self.env,
                "FAKE_ISSUES": json.dumps(self.issues),
                "FAKE_AGY": self.agy,
                **env,
            },
            capture_output=True,
            text=True,
        )

    def branch(self, name, files, ticket, labels=()):
        self.issues[str(ticket)] = {
            "body": f"Ticket {ticket}.",
            "comments": [],
            "labels": [{"name": n} for n in labels],
        }
        self.git("checkout", "-q", "-b", name, "main")
        for path, n in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(lines(n, path))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"work for {ticket}")

    def gemini_pass(self, ticket, **env):
        body = self.tmp / "body.md"
        body.write_text(f"Ticket {ticket}.")
        r = self.run(
            PASS,
            *("--ticket", ticket, "--body-file", body, "--base", "main"),
            *("--ledger", self.ledger),
            **env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout.strip().splitlines()[-1]

    def squash(self, name, pr, ticket):
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", name)
        self.git(
            "commit", "-q", "-m", f"Work for {ticket} (#{pr})\n\nCloses #{ticket}\n",
            date="2026-12-01T12:00:00+00:00",
        )  # fmt: skip
        return self.git("rev-parse", "HEAD")

    def agy_calls(self):
        log = self.tmp / "agy-called"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def when(epoch):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


def test_usage_gate_verdicts(w):
    w.branch("pr-small", {"lib/small.py": 120, "lib/small_test.py": 400}, 7)

    # Size skip: 120 counted lines (the test file is not counted), answered before any `agy` call.
    r = w.run(GATE, "--base", "main", "--tickets", 7)
    assert (r.returncode, r.stdout) == (40, "under size threshold (120 < 300)\n")
    assert w.agy_calls() == []

    # Proceed: 1 - 0.875 = 12.5 % used.
    r = w.run(GATE)
    assert (r.returncode, r.stdout) == (
        0,
        f"gemini usage 12.5% — ok, resets {when(WEEK_RESET)}\n",
    )
    # The status line reads the cache that one gate run wrote: 5h 1 - 0.97 = 3 %, 7d int(12.5) = 12,
    # and the reset 6 days 10 minutes out reads `6d`. The render itself calls no `agy`.
    calls = len(w.agy_calls())
    cell = subprocess.run(
        [sys.executable, CELL], input="{}", env=w.env, capture_output=True, text=True
    )
    assert cell.stdout == "5h 3% · 7d 12% 6d"
    assert len(w.agy_calls()) == calls

    # Ceiling: a fresh cache answers without `agy`, so start each reading from no cache.
    def fresh(**kw):
        (w.tmp / ".cache" / "agent-skills" / "gemini-usage.json").unlink(
            missing_ok=True
        )
        w.agy = usage(**kw)
        return w.run(GATE)

    r = fresh(weekly_left=0.25)
    assert (r.returncode, r.stdout) == (
        20,
        f"usage 75% at or above reserve ceiling 70%, resets {when(WEEK_RESET)}\n",
    )
    # Missing fraction and the 1970 reset are no reading, never headroom.
    for kw in ({"drop": "remaining_fraction"}, {"week_reset": "1970-01-01T00:00:00Z"}):
        r = fresh(**kw)
        assert r.returncode == 30, (kw, r.stdout)
        assert r.stdout.startswith("gemini usage unknown: "), r.stdout

    # Kill switch: 20 before the size check and before any reading.
    w.kill_switch()
    before = len(w.agy_calls())
    r = w.run(GATE, "--base", "main", "--tickets", 7)
    switch = w.tmp / ".config" / "agent-skills" / "gemini-reviews-off"
    assert (r.returncode, r.stdout) == (
        20,
        f"gemini reviews off by Chris's ruling ({switch}) — remove the file to re-enable\n",
    )
    assert len(w.agy_calls()) == before


def ledger_rows(w):
    return [json.loads(x) for x in w.ledger.read_text().splitlines()]


def test_gemini_pass_row_and_line_then_quota_reached_is_a_capped_skip(w):
    w.branch("pr-big", {"lib/gate.py": 300}, 8)
    line = w.gemini_pass(8, FAKE_REVIEW=json.dumps([FINDING]))
    assert line == "Gemini pass: ran, 1 findings"
    [row] = ledger_rows(w)
    assert (row["type"], row["ticket"]) == ("gemini-gate", 8)
    assert [(f["severity"], f["file"]) for f in row["findings"]] == [
        ("medium", "lib/gate.py")
    ]
    out = (
        w.tmp / ".cache" / "agent-reviews" / "skills" / "gemini-adversarial-8-gate.out"
    )
    assert out.read_text() == (
        "# Gemini Adversarial Review\n\nFindings:\n"
        "- [medium] A reset of 1970 reads as headroom (lib/gate.py:4-6)\n"
        "  Why: No reading is not 0 %.\n"
    )
    review = json.loads((w.tmp / "agy-review.json").read_text())
    assert review["argv"][review["argv"].index("--model") + 1] == "gemini-4-carbon-high"

    line = w.gemini_pass(8, FAKE_MODE="quota")
    assert line == (
        "Gemini pass: skipped: agy quota reached: "
        "RESOURCE_EXHAUSTED (code 429): individual quota reached"
    )
    assert [r.get("skip_reason") for r in ledger_rows(w)] == [None, "ceiling"]


def test_weekly_audit_range_and_row_then_ledger_migration(w):
    # Two PRs: #201 skipped for size, #202 had its pass. Usage 75 %: over the ceiling, which
    # `--audit` lifts.
    w.branch("pr-201", {"lib/small.py": 120}, 21)
    assert w.gemini_pass(21) == "Gemini pass: skipped: under size threshold (120 < 300)"
    m201 = w.squash("pr-201", 201, 21)
    w.branch("pr-202", {"lib/gate.py": 300}, 22)
    assert w.gemini_pass(22) == "Gemini pass: ran, 0 findings"
    m202 = w.squash("pr-202", 202, 22)
    w.agy = usage(weekly_left=0.25)

    sim = w.tmp / "audit.out"
    sim.write_text(SIMULATED_AUDIT)
    r = w.run(
        AUDIT, "run", "--base", "main", "--ledger", w.ledger, "--cache", w.cache,
        "--trial", w.trial, "--dry-run", "--simulate-out", sim,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"audit range {w.root}..{m201}: PR #201\n" in r.stdout
    assert "PR #202" not in r.stdout
    assert (
        "finding 1 [high] The size check counts Markdown (lib/small.py) — PR #201 ticket #21"
        in r.stdout
    )
    [audit] = [x for x in ledger_rows(w) if x["type"] == "gemini-audit"]
    assert (audit["prs"], audit["range"]) == ([201], f"{w.root}..{m201}")
    assert m202 != m201

    # The strict reader: a retired row stops `report` by name until `migrate` archives it.
    gemini = w.ledger.read_bytes()
    old = (
        f'{{"row_id": "skills/3/{RETIRED}-gate/1/x", "type": "{RETIRED}-gate"}}\n'
    ).encode()
    w.ledger.write_bytes(old + gemini)
    r = w.run(LEDGER, "report", "--ledger", w.ledger)
    assert r.returncode == 2
    assert f"unknown row type '{RETIRED}-gate'" in r.stderr
    r = w.run(LEDGER, "migrate", "--ledger", w.ledger)
    assert r.returncode == 0, r.stderr
    assert "moved 1 " in r.stdout
    assert w.ledger.read_bytes() == gemini
    assert (w.tmp / f"ledger.{RETIRED}-archive.jsonl").read_bytes() == old
    r = w.run(LEDGER, "report", "--ledger", w.ledger, "--format", "json")
    assert r.returncode == 0, r.stderr
    by_type = {t["type"]: t["rows"] for t in json.loads(r.stdout)["types"]}
    assert (by_type["gemini-gate"], by_type["gemini-audit"]) == (2, 1)

    # Any other unknown type is refused too.
    with w.ledger.open("a") as f:
        f.write('{"row_id": "skills/4/grok-gate/1/y", "type": "grok-gate"}\n')
    r = w.run(LEDGER, "report", "--ledger", w.ledger)
    assert r.returncode == 2
    assert "unknown row type 'grok-gate'" in r.stderr


def test_fresh_eyes_floor_and_note(w):
    (w.repo / "a.md").write_text("A: always rebase.\n")
    q = w.tmp / "question.txt"
    q.write_text("Which rules contradict?")
    args = ("--question-file", q, "--slug", "rules", "a.md")
    notes = w.repo / "docs" / "research"

    # 1 - 0.705 = 29.5 % remaining: under the 30 % floor, no model run, no note.
    w.agy = usage(weekly_left=0.295)
    r = w.run(FRESH, *args)
    assert r.returncode == 20, r.stdout + r.stderr
    assert "29.5% weekly remaining, under the 30% floor" in r.stderr
    assert [c for c in w.agy_calls() if "/usage" not in c] == []
    assert not notes.exists()

    # Exactly 30 % remaining runs, and the answer lands in a dated note.
    w.agy = usage(weekly_left=0.30)
    r = w.run(FRESH, *args)
    assert r.returncode == 0, r.stdout + r.stderr
    note = notes / f"{time.strftime('%Y-%m-%d')}-fresh-eyes-rules.md"
    assert r.stdout.strip().splitlines()[-1] == str(note)
    text = note.read_text()
    assert "> Which rules contradict?" in text
    assert "- Model: `gemini-4-carbon-high`" in text
    assert "- Gemini weekly quota remaining before the run: 30%" in text
    assert "## Files sent (1)\n\n- `a.md`\n" in text
    assert '## Answer\n\n{"findings": [], "sentinels": ["CHUNK-01-OF-01-' in text
