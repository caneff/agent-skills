"""The world the `loop.py tail` and `loop.py pr-check` suites run in: a real
origin and checkout, a slice's worktree on `spec-1`, a run file, and fake `gh`
and `merge-cleanup` on PATH."""
# test-only: the tail and pr-check suites'

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

LOOP = str(Path(__file__).resolve().parent / "loop.py")

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
st = json.load(open(os.environ["FAKE_STATE"]))
a = sys.argv[1:]
if a[:2] == ["pr", "view"]:
    view = st["view"]
    if view is None:
        sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    wanted = a[a.index("--json") + 1].split(",")
    print(json.dumps({k: view[k] for k in wanted if k in view}))
elif a[:2] == ["issue", "view"]:
    print(json.dumps({"labels": [{"name": n} for n in st["ticket_labels"]]}))
elif a[:2] == ["pr", "list"]:
    print(json.dumps(st["open_prs"]))
elif a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows"):
    print("[]")
elif a[:1] == ["api"] and a[-1].endswith("/parent"):
    sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
elif a[:1] == ["api"] and "issues?state=open" in a[-1]:
    if st["issues"] is None:
        sys.stderr.write("gh: HTTP 502\n"); sys.exit(1)
    print(json.dumps([st["issues"]]))
else:
    sys.stderr.write("unexpected gh " + " ".join(a) + "\n"); sys.exit(2)
"""

FAKE_CLEANUP = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_CLEANUP_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
sys.exit(int(os.environ.get("FAKE_CLEANUP_EXIT", "0")))
"""


def sh(cwd, *args, env=None):
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **(env or {})},
    ).stdout.strip()


def commit(cwd, path, text):
    Path(cwd, path).write_text(text)
    sh(cwd, "git", "add", path)
    sh(cwd, "git", "commit", "-qm", f"write {path}")
    return sh(cwd, "git", "rev-parse", "HEAD")


class World:
    def __init__(self, tmp):
        self.tmp = tmp
        self.origin = tmp / "o" / "r.git"
        self.repo = tmp / "primary"
        self.workspace = self.repo / ".claude" / "worktrees" / "agent-abc"
        self.cache = tmp / "cache"
        self.log = tmp / "cleanup.log"
        sh(tmp, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        sh(tmp, "git", "clone", "-q", str(self.origin), str(self.repo))
        fixture_identity.configure(str(self.repo), str(tmp))
        # The merge check asks GitHub by origin's slug, so origin reads as the
        # GitHub repo `o/r` and a fake ssh serves it from the bare clone.
        ssh = tmp / "ssh"
        ssh.write_text(
            "#!/bin/sh\n"
            'case "$*" in\n'
            f"*upload-pack*) exec git-upload-pack '{self.origin}' ;;\n"
            f"*) exec git-receive-pack '{self.origin}' ;;\n"
            "esac\n"
        )
        ssh.chmod(0o755)
        self.ssh = {"GIT_SSH_COMMAND": str(ssh), "GIT_SSH_VARIANT": "simple"}
        sh(
            self.repo,
            "git",
            "remote",
            "set-url",
            "origin",
            "ssh://git@github.com/o/r.git",
        )
        commit(self.repo, ".gitignore", ".claude/\n")
        self.git("push", "-q", "origin", "HEAD:main")
        sh(self.repo, "git", "remote", "set-head", "origin", "main")
        self.git("push", "-q", "origin", "HEAD:spec-1")
        self.git("fetch", "-q", "origin")
        sh(
            self.repo,
            "git",
            "worktree",
            "add",
            "-q",
            "-b",
            "implement-7",
            str(self.workspace),
            "origin/spec-1",
        )
        sh(self.repo, "git", "config", "branch.implement-7.base", "spec-1")
        self.head = commit(self.workspace, "shared.py", "x = 1\n")
        self.git("push", "-q", "origin", "implement-7", cwd=self.workspace)
        runfile.start("run-t", 5, None, root=str(self.cache), repo=str(self.repo))
        runfile.clump("run-t", [7], str(self.workspace), "abc", root=str(self.cache))
        self.candidates([["shared.py"], ["shared.py"]])
        self.view = {
            "baseRefName": "spec-1",
            "headRefName": "implement-7",
            "body": "Closes #7\n",
            "isDraft": False,
            "mergeStateStatus": "CLEAN",
            "headRefOid": self.head,
            "state": "OPEN",
            "statusCheckRollup": [
                {"name": "gate", "status": "COMPLETED", "conclusion": "SUCCESS"}
            ],
        }
        self.issues = []
        self.ticket_labels = []
        self.open_prs = [{"number": 9, "baseRefName": "spec-1"}]
        bindir = tmp / "bin"
        bindir.mkdir()
        for name, text in (("gh", FAKE_GH), ("merge-cleanup", FAKE_CLEANUP)):
            (bindir / name).write_text(text)
            (bindir / name).chmod(0o755)
        self.bindir = bindir

    def git(self, *args, cwd=None):
        return sh(cwd or self.repo, "git", *args, env=self.ssh)

    def candidates(self, closures):
        run_dir = self.cache / "run-t"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "candidates.json").write_text(
            json.dumps(
                [{"tickets": [7 + i], "closure": c} for i, c in enumerate(closures)]
            )
        )

    def squash(self):
        """The slice's squash commit, pushed to `spec-1` but not yet fetched."""
        other = self.tmp / "merger"
        sh(self.tmp, "git", "clone", "-q", "-b", "spec-1", str(self.origin), str(other))
        fixture_identity.configure(str(other), str(self.tmp))
        # a message of its own, or the same tree and second give the head's sha
        Path(other, "shared.py").write_text("x = 1\n")
        sh(other, "git", "add", "shared.py")
        sh(other, "git", "commit", "-qm", "squash of #9")
        sha = sh(other, "git", "rev-parse", "HEAD")
        sh(other, "git", "push", "-q", "origin", "spec-1")
        return sha

    def entry(self):
        return runfile.load("run-t", str(self.cache))["clumps"][0]

    def cleanups(self):
        if not self.log.exists():
            return []
        return [json.loads(ln) for ln in self.log.read_text().splitlines()]

    def loop(self, *args, **env):
        state = self.tmp / "gh.json"
        state.write_text(
            json.dumps(
                {
                    "view": self.view,
                    "issues": self.issues,
                    "open_prs": self.open_prs,
                    "ticket_labels": self.ticket_labels,
                }
            )
        )
        return subprocess.run(
            [sys.executable, LOOP, *args],
            capture_output=True,
            text=True,
            cwd=self.repo,
            timeout=120,
            env={
                **os.environ,
                **self.ssh,
                "PATH": f"{self.bindir}:{os.environ['PATH']}",
                "FAKE_STATE": str(state),
                "FAKE_CLEANUP_LOG": str(self.log),
                "SPEC_RUN_CACHE_DIR": str(self.cache),
                "PR_SETTLE_POLL": "0",
                "HOME": str(self.tmp),
                **env,
            },
        )


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)
