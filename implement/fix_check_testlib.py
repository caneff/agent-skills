"""The throwaway world and helpers the `fix_check*_test.py` suites share."""
# test-only: the fix-check suites'

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CHECK = str(HERE / "fix-check.sh")

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
import fixture_identity

IDENT = fixture_identity.env()


GEMINI_OUT = """Findings:
- [high] First gemini finding (a.py:1)
- [low] Second gemini finding (b.py:2)

Next steps:
- fix
"""


class World:
    """One repo, one branch (`implement-5` unless named) with commits past main, and the
    review cache keyed on `ticket`."""

    def __init__(
        self,
        tmp,
        author_date=None,
        ticket=5,
        branch="implement-5",
        checkout="skills-repo",
    ):
        self.n = ticket
        self.tmp = str(tmp)
        self.home = str(Path(self.tmp) / "home")
        self.bin = str(Path(self.tmp) / "bin")
        Path(self.bin).mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {
            **env,
            **IDENT,
            "HOME": self.home,
            "PATH": self.bin + os.pathsep + os.environ["PATH"],
        }
        if (
            author_date is not None
        ):  # commits are authored then; a rebase still stamps its committer date now
            self.env["GIT_AUTHOR_DATE"] = f"{int(author_date)} +0000"
        origin = str(Path(self.tmp) / "origin.git")
        # fix-check asks GitHub through the slug of `origin`, so origin is named as the GitHub repo
        # `o/r`, and this world's own git calls reach the bare clone by an `insteadOf` fix-check never sees.
        self.insteadof = f"url.{origin}.insteadOf=https://github.com/o/r.git"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", origin)
        self.primary = str(Path(self.tmp) / checkout)
        self.git(self.tmp, "clone", "-q", origin, self.primary)
        self.git(
            self.primary, "remote", "set-url", "origin", "https://github.com/o/r.git"
        )
        self.commit(self.primary, "base")
        self.git(self.primary, "push", "-q", "origin", "main")
        self.git(self.primary, "remote", "set-head", "origin", "main")
        self.work = str(Path(self.tmp) / "wt")
        self.git(self.primary, "worktree", "add", "-q", "-b", branch, self.work)
        self.base_sha = self.git(self.primary, "rev-parse", "HEAD")
        self.fix_sha = self.commit(self.work, "fix")
        # A second commit, so the branch's history is read across commits: one of them closes #6.
        self.commit(self.work, "more", "more\n\nCloses #6")
        self.key = (
            "skills" if checkout == "agent-skills" else checkout
        )  # the ledger's fold_repo
        self.reviews = str(Path(self.home) / ".cache" / "agent-reviews" / self.key)
        Path(self.reviews).mkdir(parents=True)
        self.tickets = {}
        self.prs = []
        self.write_gh()

    def git(self, cwd, *args):
        done = subprocess.run(
            ["git", "-c", self.insteadof, *args],
            cwd=cwd,
            env=self.env,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, (args, done.stderr)
        return done.stdout.strip()

    def commit(self, cwd, name, message=None):
        with (Path(cwd) / name).open("w") as fh:
            fh.write(name)
        self.git(cwd, "add", name)
        self.git(cwd, "commit", "-q", "-m", message or name)
        return self.git(cwd, "rev-parse", "HEAD")

    def write_gh(self):
        """A `gh api repos/o/r/issues/<n>` that answers from self.tickets (`OPEN` or `CLOSED`; a
        ticket not in it fails, as an unreachable gh does), and a `gh pr list` that prints self.prs,
        a `(number, base)` per open PR, or fails when self.prs is None."""
        table = "\n".join(
            f'repos/o/r/issues/{n}) echo \'{{"number": {n}, "state": "{s.lower()}"}}\';;'
            for n, s in self.tickets.items()
        )
        listed = json.dumps(
            [{"number": n, "url": "u", "baseRefName": b} for n, b in self.prs or []]
        )
        prs = (
            "echo 'gh: no network' >&2; exit 1"
            if self.prs is None
            else f"echo '{listed}'; exit 0"
        )
        with (Path(self.bin) / "gh").open("w") as fh:
            fh.write(
                f'#!/usr/bin/env bash\nif [ "$1 $2" = "pr list" ]; then {prs}; fi\n'
                f'case "$2" in\n{table}\n*) echo "no such issue" >&2; exit 1;;\nesac\n'
            )
        (Path(self.bin) / "gh").chmod(0o755)

    def put(self, name, text):
        with (Path(self.reviews) / name).open("w") as fh:
            fh.write(text)

    def findings(self, ledger=True, **by_axis):
        """Write the three sidecars (axis -> ids), each beside its completion marker, and
        (unless `ledger` is False) the ledger row `append --type <axis>` writes for each run."""
        for axis in ("standards", "spec", "correctness"):
            ids = by_axis.get(axis, [])
            self.put(
                f"findings-{axis}-{self.n}.jsonl",
                "".join(
                    json.dumps(
                        {
                            "id": i,
                            "axis": axis,
                            "severity": "hard",
                            "file": "f",
                            "title": "t",
                            **(
                                {"rating": "CONFIRMED"} if axis == "correctness" else {}
                            ),
                        }
                    )
                    + "\n"
                    for i in ids
                ),
            )
            self.put(f"findings-{axis}-{self.n}.done", "")
            if ledger:
                self.ledger_ran(axis)

    @property
    def ledger_path(self):
        return Path(self.home) / ".cache" / "agent-reviews" / "ledger.jsonl"

    def ledger_row(self, rtype, status, ticket=None, repo=None, top=None, **fields):
        """One ledger row: review `rtype` of `ticket` in `repo` (the checkout's key by default)."""
        ticket = self.n if ticket is None else ticket
        top = top or {}
        row = {
            "repo": repo or self.key,
            "ticket": ticket,
            "tickets": [ticket],
            "type": rtype,
            "status": {"fields": {"findings": {"status": status, **fields}}},
            **top,
        }
        with self.ledger_path.open("a") as fh:
            fh.write(json.dumps(row) + "\n")

    def ledger_skip(self, rtype, ticket=None):
        """A row saying review `rtype` did not run for `ticket` (what `append --skip-reason` writes)."""
        self.ledger_row(rtype, "skipped", ticket, reason="test")

    def ledger_ran(
        self, rtype, ticket=None, repo=None, digest="on-disk", round=1, suffix=None
    ):
        """A row for review `rtype` that ran (what `append --type <axis>` writes): it carries the
        sha256 of the sidecar as it is on disk now, or `digest` when given,
        None for none. `round` 2 or more is `append --round K`: the row's
        `round` and the sidecar's `-rK` name; `round=None` writes a row with
        no `round` key, as before the field."""
        if digest == "on-disk":
            if suffix is None:
                suffix = f"-r{round}" if round and round > 1 else ""
            path = str(
                Path(self.reviews)
                / f"findings-{rtype}-{self.n if ticket is None else ticket}{suffix}.jsonl"
            )
            assert Path(path).exists(), (
                f"write {path} first, or pass digest=None for a hashless row"
            )
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        top = {} if digest is None else {"sidecar_sha256": digest}
        self.ledger_row(
            rtype,
            "known",
            ticket,
            repo,
            top={**top, **({} if round is None else {"round": round})},
        )

    def round_two(self, axis, ids, marker=True, ledger=True, name="r2"):
        """Round 2 of `axis` (`render-brief.py --round 2`): the `-r2` sidecar (or `-round2` when
        `name` says), its marker and its ledger row, each unless switched off."""
        self.put(
            f"findings-{axis}-{self.n}-{name}.jsonl",
            "".join(
                json.dumps(
                    {
                        "id": i,
                        "axis": axis,
                        "severity": "hard",
                        "file": "f",
                        "title": "t",
                        **({"rating": "CONFIRMED"} if axis == "correctness" else {}),
                    }
                )
                + "\n"
                for i in ids
            ),
        )
        if marker:
            self.put(f"findings-{axis}-{self.n}-{name}.done", "")
        if ledger:
            self.ledger_ran(axis, round=2, suffix=f"-{name}")

    def dispositions(self, *lines):
        self.put(
            f"dispositions-{self.n}.jsonl",
            "".join(json.dumps(line) + "\n" for line in lines),
        )

    def gemini(self, status=0, launch=None, completion=None, out=GEMINI_OUT):
        sha = self.git(self.work, "rev-parse", "HEAD")
        self.put(
            f"gemini-adversarial-{self.n}-gate.json",
            json.dumps(
                {
                    "ticket": self.n,
                    "phase": "gate",
                    "status": status,
                    "launch_sha": launch or sha,
                    "completion_sha": completion or sha,
                }
            ),
        )
        self.put(f"gemini-adversarial-{self.n}-gate.out", out)

    def run(self, cwd=None, *args):
        done = subprocess.run(
            ["bash", CHECK, str(self.n), *args],
            cwd=cwd or self.work,
            env=self.env,
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr


def fixed(fid, sha):
    return {"id": fid, "outcome": "fixed", "sha": sha}


def disputed(fid, reason="r"):
    return {"id": fid, "outcome": "disputed", "reason": reason}


def assert_fix_check(world, want_code, needle, cwd=None, *args):
    code, out = world.run(cwd, *args)
    assert code == want_code and needle in out, (
        f"want exit {want_code} + {needle!r}, got {code}: {out}"
    )


def age(world, names, seconds_ago):
    old = time.time() - seconds_ago
    for name in names:
        os.utime(Path(world.reviews) / name, (old, old))


@pytest.fixture
def make_world(tmp_path_factory):
    def make(**kwargs):
        return World(tmp_path_factory.mktemp("world"), **kwargs)

    return make


@pytest.fixture
def world(make_world):
    return make_world()


@pytest.fixture
def clean(world):
    """Three empty sidecars with their markers, and an empty dispositions sidecar."""
    world.findings()
    world.dispositions()
    return world
