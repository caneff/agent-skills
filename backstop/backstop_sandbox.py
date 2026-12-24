"""The shared harness of the backstop command-line suites (`backstop_test.py`,
`backstop_ci_test.py`, `backstop_seamlog_test.py`, `backstop_jobs_test.py`).
Seam: the command line, `backstop.py --repo <checkout> --jobs <k> --notify
<cmd>`, run as a subprocess against a real git repo with a bare origin whose
`AGENTS.md` declares a fake seam (`sh seam.sh`, told by `FAKE_SEAM` what to
print and exit with), a fake `gh` (a JSON state file) and a fake notifier that
logs its arguments. `HOME` and the global git config are the test's own. Each
case is a night in, and the last-green record, the filed tickets, the
notifications and the exit code out.
"""
# test-only: the backstop suites' harness

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# A `str`: the wrapper scripts spell it with `!r`; a `Path`'s repr is not source.
BACKSTOP = str(HERE / "backstop.py")
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
sys.path.insert(0, str(HERE.parent / "implement"))

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_STATE"]
state = json.load(open(path))
args = sys.argv[1:]
def opt(name):
    return args[args.index(name) + 1] if name in args else None
if args[:2] == ["issue", os.environ.get("FAIL_VERB")]:
    sys.stderr.write("fake gh: injected failure\n"); sys.exit(1)
if " ".join(args[:2]) in state.get("raw", {}):
    print(state["raw"][" ".join(args[:2])])
elif args[:2] == ["api", "user"]:
    print(state["login"])
elif args[:2] == ["api", "--paginate"]:
    # the tracker's REST issue list: one page of the open issues holding the `labels=` of the path
    assert f"repos/{state['repo']}/issues?" in args[-1], args
    want = args[-1].split("labels=")[1]
    print(json.dumps([[dict(number=n, body=i["body"], state="open", labels=[{"name": x} for x in i["labels"]])
                       for n, i in enumerate(state["issues"], 1) if i["state"] == "open" and want in i["labels"]]]))
elif args[:2] == ["issue", "create"]:
    assert opt("--repo") == state["repo"], args
    labels = [args[i + 1] for i, a in enumerate(args) if a == "--label"]
    state["issues"].append(dict(title=opt("--title"), body=opt("--body"), labels=labels, state="open"))
    json.dump(state, open(path, "w"))
    print(f"https://github.com/{state['repo']}/issues/{len(state['issues'])}")
elif args[:2] == ["run", "list"]:
    if os.environ.get("FAIL_RUN_LIST"):
        sys.stderr.write("fake gh: run list failed\n"); sys.exit(1)
    assert opt("--repo") == state["repo"] and opt("--event") == "schedule", args
    runs = [r for r in state.get("runs", []) if r["headBranch"] == opt("--branch")
            and (not opt("--workflow") or r["workflow"] == opt("--workflow"))
            and (not opt("--status") or r["status"] == opt("--status"))]
    print(json.dumps(runs[::-1][:int(opt("--limit"))]))
elif args[:2] == ["run", "view"]:
    assert "--log-failed" in args and opt("--repo") == state["repo"], args
    log = state.get("logs", {}).get(args[2])
    if log is None:
        sys.stderr.write("fake gh: no log\n"); sys.exit(1)
    print(log)
elif args[:2] == ["pr", "view"]:
    assert opt("--repo") == state["repo"] and opt("--json") == "comments", args
    if args[2] in state.get("no_pr", []):  # what gh says of an issue's number
        sys.stderr.write("GraphQL: Could not resolve to a PullRequest with the number of %s. (repository.pullRequest)\n" % args[2]); sys.exit(1)
    if args[2] in state.get("pr_errors", []):
        sys.stderr.write("fake gh: pr view failed\n"); sys.exit(1)
    print(json.dumps({"comments": [{"body": b} for b in state.get("prs", {}).get(args[2], [])]}))
else:
    sys.stderr.write("fake gh: unhandled %r\n" % args); sys.exit(2)
"""


FAKE_SEAM = r"""echo "jobs=${TESTS_JOBS:-unset}" >> "$JOBS_LOG"
case "$FAKE_SEAM" in
  green) echo "PASS a/a_test.py"; echo "PASS b/b.test.sh"; echo "2 suites passed" ;;
  overbudget) echo "PASS a/a_test.py (30.1s cpu, over its 25s budget)"; echo "PASS b/b.test.sh (1.0s cpu)"
    echo "PASS c/c_test.py (120.4s cpu, over its 100s budget)"; echo "3 suites passed" ;;
  uncounted) echo "always-on: not counted (the checker failed to run)"; echo "PASS a/a_test.py (1.0s cpu)"; echo "1 suites passed" ;;
  alwayson_comma) echo "always-on: total 1203 words, incomplete: import not found: ~/n/R.md,, over its budget of 1100"; echo "1 suites passed" ;;
  unjudged) echo "PASS a/a_test.py (1.0s cpu)"; echo "time budget: NOT JUDGED: load 12.3 at start (loads 12.3 and 9; judged only under 8; 401.0s not compared with 386.6s)"; echo "1 suites passed" ;;
  judged) echo "PASS a/a_test.py (1.0s cpu)"; echo "time budget: within budget: 300.0s <= 386.6s"; echo "1 suites passed" ;;
  unjudged_alwayson) echo "always-on: total 1109 words, over its budget of 1100"; echo "time budget: NOT JUDGED: load 9 at end (loads 2 and 9; judged only under 8; 1.0s not compared with 2.0s)"; echo "1 suites passed" ;;
  alwayson) echo "always-on: total 1109 words, over its budget of 1100"; echo "PASS a/a_test.py (1.0s cpu)"; echo "1 suites passed" ;;
  red) echo "PASS a/a_test.py"; echo "FAIL b/b.test.sh"; echo "boom"; exit 1 ;;
  red2) echo "FAIL a/a_test.py"; echo "FAIL b/b.test.sh"; exit 1 ;;
  red_command) echo "FAIL node b/b.test.mjs"; exit 1 ;;
  garbled) echo "Segmentation fault"; exit 1 ;;
  silent) ;;
  contradiction) echo "FAIL b/b.test.sh" ;;
esac
"""


FAKE_NOTIFY = '#!/bin/sh\nprintf "%s|%s\\n" "$1" "$2" >> "$NOTIFY_LOG"\n'


AGENTS = (
    "# Repo\n\n## End-to-end seam\n\n- **Seam**: `{seam}`\n- **Blind to**: nothing\n"
)


def write(path, text, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write(text)
    if mode:
        path.chmod(mode)


def read(path):
    with Path(path).open() as f:
        return f.read()


class Sandbox:
    """A repo, a bare origin, the fakes on PATH and an isolated HOME."""

    def __init__(self, tmp_path):
        t = self.tmp = tmp_path
        self.home = t / "home"
        self.home.mkdir()
        write(
            self.home / ".gitconfig",
            "[user]\n\tname = t\n\temail = t@example.test\n",
        )
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "GIT_CONFIG_GLOBAL": str(self.home / ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.bin = t / "bin"
        self.bin.mkdir()
        write(self.bin / "gh", FAKE_GH, 0o755)
        self.notify = t / "notify"
        write(self.notify, FAKE_NOTIFY, 0o755)
        self.state_dir = t / "state"
        self.state_path = t / "gh.json"
        self.notify_log = t / "notify.log"
        self.jobs_log = t / "jobs.log"
        # A path carrying `github.com/me/repo`: the helper's origin_slug reads it as that repo's remote.
        self.origin = t / "github.com" / "me" / "repo.git"
        self.origin.parent.mkdir(parents=True)
        self.repo = t / "repo"
        self.git(t, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(t, "clone", "-q", self.origin, self.repo)
        self.git(self.repo, "checkout", "-q", "-b", "main")
        self.commit(
            "init",
            {"AGENTS.md": AGENTS.format(seam="sh seam.sh"), "seam.sh": FAKE_SEAM},
        )
        self.git(self.repo, "remote", "set-head", "origin", "main")
        self.save({"login": "me", "repo": "me/repo", "issues": []})

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            env=self.env,
        ).stdout.strip()

    def commit(self, message, files):
        """One commit on main, pushed, as a squash merge lands; its sha."""
        for name, text in files.items():
            write(self.repo / name, text)
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", message)
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")
        return self.git(self.repo, "rev-parse", "HEAD")

    def save(self, state):
        write(self.state_path, json.dumps(state))

    def gh_state(self):
        return json.loads(read(self.state_path))

    def run(self, seam, jobs="3", extra=None, flags=(), script=BACKSTOP):
        env = {
            **self.env,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "FAKE_STATE": str(self.state_path),
            "FAKE_SEAM": seam,
            "NOTIFY_LOG": str(self.notify_log),
            "JOBS_LOG": str(self.jobs_log),
            "BACKSTOP_DIR": str(self.state_dir),
            **(extra or {}),
        }
        args = [
            "python3",
            str(script),
            "--repo",
            str(self.repo),
            "--notify",
            str(self.notify),
            *flags,
        ]
        if jobs is not None:
            args += ["--jobs", jobs]
        return subprocess.run(
            args, capture_output=True, text=True, env=env, timeout=120
        )

    def last_green(self):
        path = self.state_dir / "last-green-me__repo"
        return read(path).strip() if path.exists() else None

    def notes(self):
        return read(self.notify_log).splitlines() if self.notify_log.exists() else []

    def tickets(self):
        return self.gh_state()["issues"]

    def misses(self):
        path = self.state_dir / "selector-verdicts-me__repo.jsonl"
        rows = [json.loads(x) for x in read(path).splitlines()] if path.exists() else []
        return [r["suite"] for r in rows if r["verdict"] == "miss"]

    def set(self, **fields):
        state = self.gh_state()
        state.update(fields)
        self.save(state)


def red_night(sb):
    """A green night, two merges, then a red one; the shas of the green tip
    and the two merges."""
    night = sb.run("green")
    assert night.returncode == 0, night.stdout + night.stderr
    green = sb.last_green()
    merges = [
        sb.commit("feature (#7)", {"f": "x\n"}),
        sb.commit("fix (#8)", {"g": "y\n"}),
    ]
    return green, merges


def failed_night(box, night="red", said="b/b.test.sh failing at", **kw):
    """A night that exits 1, saying so: a traceback exits 1 too."""
    out = box.run(night, **kw)
    assert out.returncode == 1 and said in out.stdout, out.stdout + out.stderr
    return out


def listed(*suites):
    """A merge's `selector:` comment as `selector_check.py comment` posts it."""
    noun = "suite" if len(suites) == 1 else "suites"
    return (
        f"selector: listed {len(suites)} {noun} from `bash tests/all.sh --changed origin/main --list`"
        "\n\n```\n" + "\n".join(suites) + "\n```"
    )


def verdict_lines(body):
    section = body.split("## Failing suites", 1)[1].split("##", 1)[0]
    return [x for x in section.splitlines() if x.startswith("- ")]
