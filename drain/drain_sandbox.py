"""The sandbox the `drain` suites run in: a repo, a bare origin, stubs on PATH and an
isolated HOME. The seam is the command line, `drain.py`, run as a subprocess against it;
a last few cases run in-process, where a clock-long wait has no command-line witness.
"""
# test-only: the drain suites' sandbox

import json
import os
import subprocess
import sys
from pathlib import Path

from drain_stubs import STUB_CLAUDE, STUB_CLEANUP, STUB_DISPATCH, STUB_HERDR
from drain_stubs_gh import FAKE_GH

HERE = str(Path(__file__).absolute().parent)
sys.path.insert(0, str(Path(HERE).parent / "implement"))
from gemini_usage_fixtures import install_agy, write_agy_token

# What `drain` ends every issue comment with, so the worker brief's ticket render skips it.
STATUS_TAIL = "\n\n<!-- agent-status -->"


DRAIN = str(Path(HERE, "drain.py"))
# What starts the prompt that hands a plain bundle to the host session.
HAND = "Unattended drain, no controller above you"


def write(path, text, mode=0o644):
    with Path(path).open("w") as f:
        f.write(text)
    Path(path).chmod(mode)


def read(path):
    with Path(path).open() as f:
        return f.read()


SPEC = {
    "labels": ["ready-for-agent", "spec"],
    "body": "the spec\n## Blocked by\n\n- None\n",
}


def write_agy_onboarding(home):
    """Create `~/.gemini/antigravity-cli/cache/onboarding.json` under `home`."""
    path = Path(home, ".gemini", "antigravity-cli", "cache", "onboarding.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"onboardingComplete": true}\n')
    return path


class Sandbox:
    """A repo, a bare origin, stubs on PATH and an isolated HOME."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        t = str(tmp_path)
        self.home = str(Path(t, "home"))
        Path(self.home).mkdir()
        write(
            str(Path(self.home, ".gitconfig")),
            "[user]\n\tname = t\n\temail = t@example.test\n",
        )
        self.env = {
            **{k: v for k, v in os.environ.items() if k != "ANTIGRAVITY_AGENT"},
            "HOME": self.home,
            "GIT_CONFIG_GLOBAL": str(Path(self.home, ".gitconfig")),
            "GIT_CONFIG_NOSYSTEM": "1",
            "XDG_CONFIG_HOME": str(Path(self.home, "xdg")),
            # no test reads the real checkout's origin; `machinery()` overrides
            "RUN_HOLD_REPO": "no/machinery",
        }
        write_agy_token(self.home)
        write_agy_onboarding(self.home)
        self.bin = str(Path(t, "bin"))
        Path(self.bin).mkdir()
        install_agy(self.bin)
        for name, body in (
            ("gh", FAKE_GH),
            ("claude", STUB_CLAUDE),
            ("merge-cleanup", STUB_CLEANUP),
            ("herdr", STUB_HERDR),
            ("implement-dispatch", STUB_DISPATCH),
        ):
            write(Path(self.bin, name), body, 0o755)
        self.origin = str(Path(t, "origin.git"))
        self.repo = str(Path(t, "repo"))
        self.git(t, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(t, "clone", "-q", self.origin, self.repo)
        self.git(self.repo, "checkout", "-q", "-b", "main")
        write(Path(self.repo, "README"), "x\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "init")
        write(Path(self.repo, "marker"), "m\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "marker")
        self.git(self.repo, "push", "-q", "origin", "main")
        self.git(self.repo, "remote", "set-head", "origin", "main")
        self.set_origin("me/repo")
        self.set_seam("true")
        self.state_path = str(Path(t, "state.json"))
        self.dispatch_log = str(Path(t, "claude.log"))
        self.cleanup_log = str(Path(t, "cleanup.log"))
        self.herdr_log = str(Path(t, "herdr.log"))
        self.seam_log = str(Path(t, "seam.log"))
        self.chooser_log = str(Path(t, "chooser.log"))
        self.write_state({})

    def set_seam(self, seam, narrowed=None, listing=None):
        """Commit to main an `AGENTS.md` that declares `seam`, and a `Narrowed`
        line when `narrowed` is given (`AGENTS.md` § End-to-end seam): what
        `selector_check.py command` reads for every merge's run."""
        text = f"## End-to-end seam\n\n- **Seam**: `{seam}`\n- **Blind to**: the live editor\n"
        if narrowed:
            text += f"- **Narrowed**: `{narrowed}`\n"
        if listing:
            text += f"- **Listing**: `{listing}`\n"
        write(Path(self.repo, "AGENTS.md"), text)
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "seam")
        self.git(self.repo, "push", "-q", "origin", "main")

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            env=self.env,
        ).stdout.strip()

    def set_origin(self, slug, serves=None):
        """origin reads as github.com/<slug> but fetches from the bare repo: its URL is a path
        ending `github.com/<slug>.git`, a symlink to the bare repo. (`git remote get-url`, which the
        shared helper reads, applies `insteadOf`, so a rewrite would hide the slug.)"""
        link = Path(self.origin).parent / "hosts" / "github.com" / f"{slug}.git"
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(link):
            link.unlink()
        link.symlink_to(serves or self.origin)
        self.git(self.repo, "remote", "set-url", "origin", str(link))

    def write_state(self, issues, prs=None, comments=None, login="me"):
        full = {
            str(n): {
                "title": f"ticket {n}",
                "state": "open",
                "body": "## Blocked by\n\n- None\n",
                "labels": ["ready-for-agent"],
                **i,
            }
            for n, i in issues.items()
        }
        self.save(
            {
                "login": login,
                "issues": full,
                "prs": prs or {},
                "comments": comments or [],
            }
        )

    def save(self, st):
        write(self.state_path, json.dumps(st))

    def state(self):
        """The fake tracker's state, each issue comment without the status marker it ends
        with; `raw_state` keeps it."""
        st = self.raw_state()
        st["comments"] = [
            [n, b.removesuffix(STATUS_TAIL)] for n, b in st.get("comments", [])
        ]
        return st

    def raw_state(self):
        return json.loads(read(self.state_path))

    def drain_env(self, env=None):
        return {
            **self.env,
            "PATH": self.bin + os.pathsep + os.environ["PATH"],
            "FAKE_STATE": self.state_path,
            "DISPATCH_LOG": self.dispatch_log,
            "CLEANUP_LOG": self.cleanup_log,
            "HERDR_LOG": self.herdr_log,
            "HERDR_REPO": self.repo,
            "RUNFILE": str(Path(DRAIN).parent.parent / "implement-spec" / "runfile.py"),
            "SEAM_LOG": self.seam_log,
            "CHOOSER_LOG": self.chooser_log,
            "JUDGE_LOG": str(Path(self.tmp, "judge.log")),
            "EXTRA_JUDGE_LOG": str(Path(self.tmp, "extra-judge.log")),
            "FAKE_AGY_HOOK": str(Path(HERE, "drain_stubs.py")),
            "DRAIN_POLL_SECONDS": "0.05",
            "DRAIN_FRONTIER_RETRY_SECONDS": "0.05",
            "FRONTIER_SETTLE_SECONDS": "0.05",
            "DRAIN_IDLE_GRACE_SECONDS": "0.3",
            "DRAIN_SPEC_WALL_CLOCK_SECONDS": "20",
            "DRAIN_LOG_DIR": str(Path(self.tmp, "logs")),
            **(env or {}),
        }

    def drain(self, *argv, env=None):
        return subprocess.run(
            [sys.executable, DRAIN, "--repo", self.repo, *argv],
            capture_output=True,
            text=True,
            env=self.drain_env(env),
        )

    def drain_live(self, *argv, env=None):
        """Start drain and hand back the process, its stdout a pipe to read while it runs."""
        return subprocess.Popen(
            [sys.executable, DRAIN, "--repo", self.repo, *argv],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.drain_env(env),
        )

    def ended_lines(self, result):
        return [x for x in result.stdout.splitlines() if x.startswith("bundle ended:")]

    def dispatch_runs(self):
        """The `implement-dispatch` calls, one per bundle started."""
        return (
            [json.loads(line) for line in read(self.dispatch_log).splitlines()]
            if Path(self.dispatch_log).exists()
            else []
        )

    def chooser_runs(self):
        return (
            [json.loads(line) for line in read(self.chooser_log).splitlines()]
            if Path(self.chooser_log).exists()
            else []
        )

    def agy_calls(self):
        p = Path(self.home, "agy-called")
        return [json.loads(line) for line in read(p).splitlines()] if p.exists() else []

    def claude_calls(self):
        p = Path(self.home, "claude-called")
        return [json.loads(line) for line in read(p).splitlines()] if p.exists() else []

    def herdr_calls(self):
        return (
            [json.loads(line) for line in read(self.herdr_log).splitlines()]
            if Path(self.herdr_log).exists()
            else []
        )

    def prompts(self):
        """The `herdr agent prompt` calls that are not a bundle's hand to the host session."""
        return [
            c
            for c in self.herdr_calls()
            if c[:2] == ["agent", "prompt"]
            and not c[3].startswith(HAND)
            and not c[3].startswith("/implement-spec ")
        ]

    def hands(self):
        """The prompts that hand a bundle to the host session."""
        return [
            c
            for c in self.herdr_calls()
            if c[:2] == ["agent", "prompt"] and c[3].startswith(HAND)
        ]

    def worktree(self, n):
        return str(Path(self.repo, ".claude", "worktrees", f"implement-{n}"))

    def labels(self, n):
        return self.state()["issues"][str(n)]["labels"]

    def handed_comment(self, n):
        return [
            b
            for i, b in self.state()["comments"]
            if i == str(n) and "could not land" in b
        ]

    def spec_state(self, slices=(2, 3), extra=None):
        """A spec parent in the `spec` bucket is a bundle in its own right:
        drain starts it with `implement-dispatch --spec <n> --branch-only` and merges the
        integration PR its run reports. The stub dispatch claims `SPEC_SLICES`
        as the spec run would and its PR closes them with the spec."""
        self.write_state(
            {1: SPEC, **{n: {"parent": 1} for n in slices}, **(extra or {})}
        )

    def seam_runs(self):
        return (
            [x.rstrip() for x in read(self.seam_log).splitlines()]
            if Path(self.seam_log).exists()
            else []
        )

    def lockfile_repo(self, lock=True, where=""):
        """A main with `package-lock.json` (or not) in the `where` directory,
        and an `npm` stub on PATH whose `ci` makes `node_modules` in its cwd and
        logs the call; the seam command logs `seam` only when
        `<where>/node_modules` is there."""
        write(
            str(Path(self.bin, "npm")),
            '#!/bin/sh\necho "npm $*" >> "$SEAM_LOG"\ntest "$NPM_RED" = 1 && exit 1\n'
            'test "$1" = ci && mkdir node_modules && echo {} >node_modules/.package-lock.json\n',
            0o755,
        )
        if lock:
            Path(self.repo, where).mkdir(parents=True, exist_ok=True)
            write(Path(self.repo, where, "package-lock.json"), "{}\n")
            self.git(self.repo, "add", ".")
            self.git(self.repo, "commit", "-qm", "lockfile")
            self.git(self.repo, "push", "-q", "origin", "main")
        self.set_seam(
            f'test -d {Path(where, "node_modules")!s} && echo seam >> "$SEAM_LOG"'
        )
