# test-only: the fresh_eyes_*test.py suites' helper
"""The world the `fresh_eyes_*test.py` suites run `fresh_eyes.py` in.

Every run gets `HOME` set to a temporary directory and a stub `agy` as the
first thing on `PATH`, so no real `agy`, cache or login is ever reached.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
import fixture_identity

sys.path.insert(0, str(ROOT / "implement"))
from gemini_usage_fixtures import (
    buckets,
    install_agy,
    reply,
    write_agy_token,
)

SCRIPT = str(ROOT / "fresh-eyes" / "fresh_eyes.py")
GIT = shutil.which("git")


ANSWER = "Two rules clash: `a.md` says always, `sub/b.md` says never."


def stream(status="SUCCESS", response=ANSWER, **extra):
    result = {"status": status, "response": response, **extra}
    return (
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "result", "result": result})
        + "\n"
    )


class World:
    def __init__(self, tmp: Path):
        self.home = tmp / "home"
        self.repo = tmp / "repo"
        self.bin = tmp / "bin"
        for d in (self.home, self.repo, self.bin):
            d.mkdir()
        install_agy(self.bin)
        write_agy_token(self.home)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_AGY": json.dumps(reply(buckets(weekly=5))),
            "FAKE_ANSWER": ANSWER,
        }
        self.git("init", "-q")
        self.put("a.md", "A: always rebase.\n")
        self.put("sub/b.md", "B: never rebase.")
        self.put("docs/guide.md", "guide text\n")
        self.put("docs/research/old.md", "old research text\n")
        self.put("code.py", "print('not markdown')\n")
        self.git("add", "-A")
        fixture_identity.configure(str(self.repo), str(tmp), self.env)
        self.git("commit", "-qm", "fixture")
        self.put("untracked.md", "untracked text\n")

    def put(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        subprocess.run([GIT, *args], cwd=self.repo, check=True, env=self.env)

    def run(self, *args, question="Which rules contradict?", cwd=None):
        q = self.home / "question.txt"
        q.write_text(question)
        return subprocess.run(
            [
                sys.executable,
                SCRIPT,
                "--question-file",
                str(q),
                "--slug",
                "audit",
                *args,
            ],
            cwd=cwd or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self):
        log = self.home / "agy-called"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def model_runs(self):
        return [c for c in self.calls() if "/usage" not in c]

    def review(self):
        return json.loads((self.home / "agy-review.json").read_text())

    def sent(self):
        return self.review()["sent"]

    def prompt(self):
        return "\n".join(self.sent())

    def notes(self):
        return sorted((self.repo / "docs" / "research").glob("*-fresh-eyes-*.md"))


def assert_refused(proc):
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert proc.stderr.startswith("fresh-eyes: "), proc.stderr


# One window across a test's readings.
RESETS = time.time() + 3 * 86400


def usage(weekly, **kw):
    kw.setdefault("resets", RESETS)
    return json.dumps(reply(buckets(weekly=weekly, **kw)))
