"""`gemini-gate-run.py` is the whole Gemini pass: the usage gate, `agy` in a disposable copy of the
PR workspace, the findings record, the ledger row and the PR-body line.

Seam: the command line, against a stub `agy` first on PATH (`gemini_gate_fixtures`), a fake `gh`,
a temporary `$HOME` and a real git repo. Asserts on the line it prints, the files it leaves in the
review cache, the ledger, and the repo it ran from.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
import fixture_identity
import gemini_gate_fixtures
from gemini_audit_fixtures import FAKE_GH, GIT_ENV
from gemini_usage_fixtures import SWITCH_REL, buckets, reply

SCRIPT = HERE / "gemini-gate-run.py"
TICKET = 'ticket "quoted" $(not run) `x` two  words'
FINDINGS = [
    {
        "severity": "high",
        "title": "An absent answer reads as a pass",
        "file": "a.py",
        "lines": "3-9",
        "body": "The caller\nsees 0.",
    },
    {
        "severity": "low",
        "title": "A stale name",
        "file": "",
        "lines": "",
        "body": "Next steps:",
    },
]


class Pass:
    """A PR workspace `skills` on branch `work`, `lines` counted lines past `main`."""

    def __init__(self, tmp, lines=300):
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        gemini_gate_fixtures.install(self.bin)
        (self.bin / "gh").write_text(FAKE_GH.format(py=sys.executable))
        (self.bin / "gh").chmod(0o755)
        self.repo = tmp / "skills"
        self.repo.mkdir()
        self.env = {
            **os.environ,
            **GIT_ENV,
            "HOME": str(tmp),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "FAKE_AGY": json.dumps(reply(buckets(weekly=10))),
            "FAKE_ISSUES": json.dumps({"7": {"labels": []}}),
        }
        for k in ("FAKE_MODE", "FAKE_REVIEW"):
            self.env.pop(k, None)
        self.git("init", "-q", "-b", "main")
        fixture_identity.configure(str(self.repo), str(tmp))
        self.git("commit", "-q", "--allow-empty", "-m", "root")
        self.git("checkout", "-q", "-b", "work")
        self.add("a.py", "".join(f"added line {i}\n" for i in range(lines)))
        self.body = tmp / "body.md"
        self.body.write_text(TICKET)
        self.cache = tmp / ".cache" / "agent-reviews" / "skills"
        self.out = self.cache / "gemini-adversarial-7-gate.out"
        self.record = self.cache / "gemini-adversarial-7-gate.json"
        self.ledger = tmp / ".cache" / "agent-reviews" / "ledger.jsonl"

    def git(self, *args):
        return subprocess.run(
            ["git", *args],
            cwd=self.repo,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def add(self, name, text):
        (self.repo / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", name)

    def run(self, *extra, **env):
        return subprocess.run(
            [
                sys.executable,
                SCRIPT,
                "--ticket",
                "7",
                "--body-file",
                self.body,
                "--base",
                "main",
                *extra,
            ],
            cwd=self.repo,
            env={**self.env, **env},
            capture_output=True,
            text=True,
        )

    def line(self, r):
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout.strip().splitlines()[-1]

    def row(self):
        [row] = [json.loads(x) for x in self.ledger.read_text().splitlines()]
        assert row["type"] == "gemini-gate"
        return row

    def findings_field(self):
        return self.row()["status"]["fields"]["findings"]

    def reviewed(self):
        path = self.tmp / "agy-review.json"
        return json.loads(path.read_text()) if path.exists() else None

    def state(self):
        """Everything a reviewer must not change: HEAD, every ref and the working tree."""
        return (
            self.git("rev-parse", "HEAD"),
            self.git("for-each-ref"),
            self.git("status", "--porcelain", "-uall"),
            self.git("worktree", "list"),
        )


@pytest.fixture
def pr(tmp_path):
    return Pass(tmp_path)


def test_kill_switch_records_a_skip_line_and_row_and_starts_nothing(pr):
    switch = pr.tmp / SWITCH_REL
    switch.parent.mkdir(parents=True)
    switch.write_text("")
    pr.cache.mkdir(parents=True)
    pr.record.write_text('{"status": 0}')  # an earlier dispatch's
    assert pr.line(pr.run()) == (
        f"Gemini pass: skipped: gemini reviews off by Chris's ruling ({switch}) "
        "— remove the file to re-enable"
    )
    assert pr.row()["skip_reason"] == "ablation"
    assert pr.findings_field()["status"] == "skipped"
    assert not pr.record.exists()
    assert not (pr.tmp / "agy-called").exists()


@pytest.mark.parametrize(
    "lines,weekly,reason,said",
    [
        (299, 10, "size", "under size threshold (299 < 300)"),
        (300, 70, "ceiling", "usage 70% at or above reserve ceiling 70%"),
        (300, None, "unmeasured", "gemini usage unknown"),
    ],
)
def test_a_gate_stop_is_a_skip_row_with_its_reason(
    tmp_path, lines, weekly, reason, said
):
    pr = Pass(tmp_path, lines)
    usage = "" if weekly is None else json.dumps(reply(buckets(weekly=weekly)))
    assert pr.line(pr.run(FAKE_AGY=usage)).startswith(f"Gemini pass: skipped: {said}")
    assert pr.row()["skip_reason"] == reason
    assert pr.reviewed() is None


def test_a_pass_writes_findings_record_row_and_line(pr):
    r = pr.run(FAKE_REVIEW=json.dumps(FINDINGS))
    assert pr.line(r) == "Gemini pass: ran, 2 findings"
    assert pr.out.read_text() == (
        "# Gemini Adversarial Review\n\n"
        "Findings:\n"
        "- [high] An absent answer reads as a pass (a.py:3-9)\n"
        "  Why: The caller sees 0.\n"
        "- [low] A stale name\n"
        "  Why: Next steps:\n"
    )
    record = json.loads(pr.record.read_text())
    sha = pr.git("rev-parse", "HEAD")
    assert (record["ticket"], record["phase"], record["status"]) == (7, "gate", 0)
    assert record["launch_sha"] == record["completion_sha"] == sha
    assert record["usage_before"].startswith("10 ")
    assert record["started"] and record["completed"]
    assert [(f["severity"], f["file"]) for f in pr.row()["findings"]] == [
        ("high", "a.py"),
        ("low", ""),
    ]
    assert pr.findings_field()["status"] == "known"


def test_no_findings_is_said_and_read_as_zero(pr):
    assert pr.line(pr.run()) == "Gemini pass: ran, 0 findings"
    assert "No material findings" in pr.out.read_text()
    assert pr.row()["findings"] == []


def test_agy_is_asked_for_carbon_with_a_schema_and_no_plan_mode(pr):
    pr.line(pr.run())
    seen = pr.reviewed()
    argv = seen["argv"]
    assert argv[argv.index("--model") + 1] == "gemini-4-carbon-high"
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert "findings" in schema["required"]
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--mode" not in argv and "--dangerously-skip-permissions" not in argv
    prompt = "".join(seen["sent"])
    assert TICKET in prompt and "+added line 299\n" in prompt
    # a copy of the PR's head, not the workspace
    assert Path(seen["cwd"]) != pr.repo and "a.py" in seen["files"]


def test_a_writing_reviewer_leaves_the_workspace_alone_and_the_copy_is_removed(pr):
    before = pr.state()
    pr.line(pr.run(FAKE_MODE="write", GIT_DIR=str(pr.repo / ".git")))
    assert pr.state() == before
    assert not (pr.repo / "agy-wrote.txt").exists()
    assert not Path(pr.reviewed()["cwd"]).exists()


def test_a_diff_past_the_message_limit_arrives_whole_in_messages_under_it(pr):
    pr.add("b.py", "".join(f"big line {i} {'é' * 40}\n" for i in range(5000)))
    assert pr.line(pr.run()) == "Gemini pass: ran, 0 findings"
    sent = pr.reviewed()["sent"]
    assert len(sent) > 1
    assert max(len(m.encode()) for m in sent) <= 180_000
    whole = "".join(sent)
    assert all(f"+big line {i} " in whole for i in (0, 2500, 4999))


def test_quota_reached_is_a_capped_skip_not_a_failed_pass(pr):
    assert pr.line(pr.run(FAKE_MODE="quota")) == (
        "Gemini pass: skipped: agy quota reached: "
        "RESOURCE_EXHAUSTED (code 429): individual quota reached"
    )
    assert pr.row()["skip_reason"] == "ceiling"
    assert pr.findings_field()["status"] == "skipped"
    assert not pr.record.exists()


@pytest.mark.parametrize(
    "mode,why",
    [
        ("error", "`agy` exited 1: model overloaded; disk quota exceeded"),
        ("empty", "`agy` returned an empty answer"),
        ("nostructured", "`agy` returned no findings list"),
        ("slow", "`agy` ran into its 1s print timeout"),
        ("nosentinel", "the answer lists 0 of 1 sentinels"),
        ("cut", "the transcript does not hold message 1 whole"),
    ],
)
def test_no_reading_is_a_refused_pass_never_zero_findings(pr, mode, why):
    extra = ("--timeout-seconds", "1") if mode == "slow" else ()
    line = pr.line(pr.run(*extra, FAKE_MODE=mode))
    assert line.startswith(f"Gemini pass: refused: {why}"), line
    assert json.loads(pr.record.read_text())["status"] != 0
    assert pr.findings_field()["status"] == "refused"


def test_a_branch_that_moved_under_the_pass_is_refused(pr):
    line = pr.line(pr.run(FAKE_MODE="commit", FAKE_PR_REPO=str(pr.repo)))
    assert line == "Gemini pass: refused: the branch moved while Gemini read"
    record = json.loads(pr.record.read_text())
    assert record["launch_sha"] != record["completion_sha"]
    assert pr.findings_field()["status"] == "refused"


def test_unreadable_body_names_it_and_writes_nothing(pr):
    pr.body = pr.tmp / "nope.md"
    r = pr.run()
    assert r.returncode == 1
    assert "body file unreadable" in r.stderr and "Traceback" not in r.stderr
    assert not pr.record.exists() and not pr.ledger.exists()


def test_a_ledger_that_cannot_be_written_fails_the_run(pr):
    pr.ledger.mkdir(parents=True)
    r = pr.run()
    assert r.returncode == 1
    assert "no ledger row" in r.stderr and "Gemini pass:" not in r.stdout
