"""The world the one-call commands' suites run in: a bare origin served as the
GitHub repo `o/r`, a checkout with a work branch, and fake `gh` and
`merge-cleanup` on PATH."""
# test-only: the review-launch, pr-tail and revalidate suites'

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_STATE"]
st = json.load(open(path))
a = sys.argv[1:]
st["calls"].append(a)
def done(text="", code=0):
    json.dump(st, open(path, "w"))
    print(text)
    sys.exit(code)
if a[:2] == ["api", "user"]:
    done(st["login"])
if a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows"):
    done(json.dumps([{"type": "file", "name": "ci.yml", "path": ".github/workflows/ci.yml"}] if st.get("workflow") else []))
if a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows/ci.yml"):
    done(st["workflow"])
if a[:2] == ["issue", "view"]:
    done(st["issue"])
if a[:2] == ["issue", "comment"]:
    done(code=1 if st["comment_fails"] else 0)
if a[:2] == ["pr", "list"]:
    done(json.dumps(st["open_prs"]))
if a[:2] == ["pr", "create"]:
    done("https://github.com/o/r/pull/9")
if a[:2] == ["pr", "edit"]:
    done()
if a[:2] == ["pr", "ready"]:
    st["view"]["isDraft"] = False
    done()
if a[:2] == ["pr", "view"]:
    wanted = a[a.index("--json") + 1].split(",")
    view = dict(st["view"])
    view["headRefOid"] = st["head"] or view["headRefOid"]
    done(json.dumps({k: view[k] for k in wanted if k in view}))
sys.stderr.write("unexpected gh " + " ".join(a) + "\n")
done(code=2)
"""

FAKE_CLEANUP = r"""#!/bin/sh
printf '%s\n' "$*" >>"$FAKE_CLEANUP_LOG"
printf 'blocker: live-session mine\n'
echo 'merge-cleanup: implement-7 is not merged' >&2
exit 1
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


class World:
    def __init__(self, tmp):
        self.tmp = tmp
        self.origin = tmp / "origin.git"
        self.repo = tmp / "r"
        sh(tmp, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        sh(tmp, "git", "clone", "-q", str(self.origin), str(self.repo))
        fixture_identity.configure(str(self.repo), str(tmp))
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
        url = "ssh://git@github.com/o/r.git"
        sh(self.repo, "git", "remote", "set-url", "origin", url)
        self.commit(".gitignore", ".scratch/\n")
        self.push("HEAD:main")
        sh(self.repo, "git", "remote", "set-head", "origin", "main")
        sh(self.repo, "git", "checkout", "-qb", "work")
        self.head = self.commit("shared.py", "x = 1\n")
        bindir = tmp / "bin"
        bindir.mkdir()
        for name, text in (("gh", FAKE_GH), ("merge-cleanup", FAKE_CLEANUP)):
            (bindir / name).write_text(text)
            (bindir / name).chmod(0o755)
        self.bindir = bindir
        self.log = tmp / "cleanup.log"
        self.state = tmp / "gh.json"
        closing = {"number": 7, "repository": {"name": "r", "owner": {"login": "o"}}}
        self.gh = {
            "calls": [],
            "login": "o",
            "issue": "## Ticket body",
            "open_prs": [],
            "comment_fails": False,
            "head": "",
            "view": {
                "baseRefName": "main",
                "headRefName": "work",
                "body": "Closes #7\n",
                "isDraft": False,
                "mergeStateStatus": "CLEAN",
                "headRefOid": self.head,
                "state": "OPEN",
                "statusCheckRollup": [
                    {"name": "gate", "status": "COMPLETED", "conclusion": "SUCCESS"}
                ],
                "closingIssuesReferences": [closing],
            },
        }

    def commit(self, path, text, cwd=None):
        cwd = cwd or self.repo
        Path(cwd, path).parent.mkdir(parents=True, exist_ok=True)
        Path(cwd, path).write_text(text)
        sh(cwd, "git", "add", path)
        sh(cwd, "git", "commit", "-qm", f"write {path}")
        return sh(cwd, "git", "rev-parse", "HEAD")

    def push(self, ref, cwd=None):
        sh(cwd or self.repo, "git", "push", "-q", "origin", ref, env=self.ssh)

    def origin_commit(self, path, text):
        """A commit another session lands on `main`, pushed but not fetched."""
        other = self.tmp / "other"
        sh(self.tmp, "git", "clone", "-q", str(self.origin), str(other))
        fixture_identity.configure(str(other), str(self.tmp))
        sha = self.commit(path, text, cwd=other)
        sh(other, "git", "push", "-q", "origin", "main")
        return sha

    def remote_has(self, branch):
        return sh(self.origin, "git", "branch", "--list", branch) != ""

    def gh_calls(self, *verb):
        calls = json.loads(self.state.read_text())["calls"]
        return [c for c in calls if c[: len(verb)] == list(verb)]

    def run(self, script, *args, **env):
        self.state.write_text(json.dumps(self.gh))
        scrub = {"ANTIGRAVITY_AGENT", "SPEC_RUN_CACHE_DIR"}
        base_env = {k: v for k, v in os.environ.items() if k not in scrub}
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True,
            cwd=self.repo,
            timeout=120,
            env={
                **base_env,
                **self.ssh,
                "PATH": f"{self.bindir}:{os.environ['PATH']}",
                "FAKE_STATE": str(self.state),
                "FAKE_CLEANUP_LOG": str(self.log),
                "PR_SETTLE_POLL": "0",
                "HOME": str(self.tmp),
                **env,
            },
        )


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)
