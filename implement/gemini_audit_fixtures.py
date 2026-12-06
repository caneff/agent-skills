"""Fixtures shared by the Gemini audit's test files: the git identity, the ledger skip row as
`review_ledger.py append --skip-reason` writes it, the fabricated-repo helpers, and `AuditEnv`, the whole
`gemini-audit.py` test environment, so the skip-row shape lives in one test
place. Not a suite: `tests/all.sh` discovers only `*_test.py`."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gemini_usage_fixtures import (
    CACHE_REL,
    SWITCH_REL,
    cache,
    install_agy,
    write_agy_settings,
    write_agy_token,
)

SCRIPT = HERE / "gemini-audit.py"

GIT_ENV = {
    **fixture_identity.env(),
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


def skip_row(ticket, reason, repo="skills", phase="gate"):
    """A ledger row as `review_ledger.py append --skip-reason` writes it (the fields the scripts read)."""
    return {
        "row_id": f"{repo}/{ticket}/gemini-{phase}/1/gemini-skipped-{ticket}-{phase}",
        "origin": "append",
        "repo": repo,
        "ticket": ticket,
        "tickets": [ticket],
        "type": f"gemini-{phase}",
        "findings": [],
        "skip_reason": reason,
        "status": {"fields": {"findings": {"status": "skipped", "reason": reason}}},
    }


class GitRepoCase:
    """Mixin for a plain test-environment class holding `self.env` (the git
    identity), `self.repo` (a checkout) and `self.ledger` (its ledger file)."""

    def git(self, *args, date=None):
        env = {
            **self.env,
            **({"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date} if date else {}),
        }
        return subprocess.run(
            ["git", *args],
            cwd=self.repo,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write_ledger(self, rows):
        self.ledger.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def commit(self, message, date, path="f"):
        """A commit rewriting `path` with `message`, dated `date`; its sha."""
        (self.repo / path).write_text(message)
        self.git("add", path)
        self.git("commit", "-q", "-m", message, date=date)
        return self.git("rev-parse", "HEAD")


# A `gh` that answers `issue view <n>` with FAKE_ISSUES[n] whole, whatever `--json` fields are asked
# for, and fails on any other command or ticket, so a call the script was not meant to make shows up.
FAKE_GH = """#!{py}
import json, os, sys
a = sys.argv[1:]
issues = json.loads(os.environ.get("FAKE_ISSUES", "{{}}"))
if a[:2] == ["issue", "view"] and a[2] in issues:
    print(json.dumps(issues[a[2]]))
    sys.exit(0)
print("fake gh: no answer for " + " ".join(a), file=sys.stderr)
sys.exit(1)
"""
LOG_HEAD = """# Gemini audit log

**Audit marks (#1362).** One line per audited repo.

{marks}

| Audit | PRs | confirmed | also found by Claude | disputed | confirmed findings |
|---|---|---|---|---|---|
| #814 | #816 | 1 | 2 | 1 | a row |
"""


class AuditEnv(GitRepoCase):
    """The environment `gemini-audit.py` tests run in, built under `tmp` (a `tmp_path`): a git repo
    `skills` with an origin, a fake `gh` and `agy` on PATH, a HOME holding a Gemini usage cache at 40 %,
    an empty ledger, a cache dir and an audit log with one audit mark. Nothing reaches the real ~/.cache.

    Use from any directory's test (put `implement/` on sys.path first):
        from gemini_audit_fixtures import AuditEnv
        env = AuditEnv(tmp_path)   # then env.merge(...), env.run_audit(...), env.git(...), env.rows()
    """

    def __init__(self, tmp):
        self.tmp = tmp
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH.format(py=sys.executable))
        (self.bin / "gh").chmod(0o755)
        # No $FAKE_AGY, so the gate's live `--percent` read is `unknown`.
        install_agy(self.bin)
        write_agy_settings(self.tmp)
        write_agy_token(self.tmp)
        self.usage = self.tmp / CACHE_REL
        self.usage.parent.mkdir(parents=True)
        self.issues = {}
        self.env = {
            **os.environ,
            **GIT_ENV,
            "HOME": str(self.tmp),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
        }
        self.repo = self.tmp / "skills"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/caneff/skills.git")
        self.root = self.commit("root", "2026-09-01T00:00:00+00:00")
        self.ledger = self.tmp / "ledger.jsonl"
        self.ledger.write_text("")
        self.cache = self.tmp / "cache"
        self.audit_log = self.tmp / "audit-log.md"
        self.set_mark(f"- skills: 2026-09-01 {self.root}")
        self.set_usage(40)

    def merge(self, pr, ticket, path, date):
        """A squash merge as GitHub writes it, touching `path`; its ticket is readable through `gh`."""
        self.issues[str(ticket)] = {
            "body": f"Ticket {ticket} asks for {path}.",
            "comments": [],
        }
        return self.commit(
            f"Work for {ticket} (#{pr})\n\nCloses #{ticket}\n", date, path
        )

    def set_mark(self, line):
        self.audit_log.write_text(LOG_HEAD.format(marks=line))

    def set_usage(self, pct):
        self.usage.write_text(json.dumps(cache(pct)))

    def kill_switch(self):
        switch = self.tmp / SWITCH_REL
        switch.parent.mkdir(parents=True)
        switch.write_text("")

    def rows(self, kind="gemini-audit"):
        return [
            r
            for r in map(json.loads, self.ledger.read_text().splitlines())
            if r.get("type") == kind
        ]

    def run_audit(self, *extra, dry=True, env=None):
        env = {**self.env, "FAKE_ISSUES": json.dumps(self.issues), **(env or {})}
        return subprocess.run(
            [
                sys.executable,
                SCRIPT,
                "run",
                "--base",
                "main",
                "--ledger",
                self.ledger,
                "--cache",
                self.cache,
                "--log",
                self.audit_log,
                *(["--dry-run"] if dry else []),
                *extra,
            ],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
        )

    def record(self):
        [path] = self.cache.glob("gemini-audit-*.json")
        return json.loads(path.read_text())

    def mark(self, *extra):
        return subprocess.run(
            [sys.executable, SCRIPT, "mark", "--log", self.audit_log, *extra],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
        )
