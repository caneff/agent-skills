"""What the drain board reads: drain's job folders, `job-run --status`, the REPOS.md
Active list, and one `gh issue list` per repo for the counts. No judgment here;
`board_state` turns a snapshot into the page's state."""

import concurrent.futures
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

COUNTS_TTL_SECONDS = 90
GH_AT_A_TIME = 2  # eight in parallel broke a 256M cap in the prototype
TICKET_TTL_SECONDS = 120
EXCERPT = 400
GH_SLOTS = threading.BoundedSemaphore(GH_AT_A_TIME)  # ticket views share the cap
LINE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.*)$")


def jobs_dir():
    return Path(
        os.environ.get("DRAIN_BOARD_JOBS_DIR") or Path.home() / ".cache/agent-jobs"
    )


def repos_file():
    return Path(
        os.environ.get("DRAIN_BOARD_REPOS")
        or Path.home() / ".agents/skills/flow/claude/REPOS.md"
    )


def active_repos(path=None):
    """`[(name, checkout path)]` from the bullets of REPOS.md between `Active repos` and
    the next `## ` heading. An unreadable file is no repos, and the page still shows drains."""
    try:
        text = (path or repos_file()).read_text()
    except OSError:
        return []
    out = []
    for line in text.split("## ", 1)[0].splitlines():
        m = re.match(r"^- ([\w.-]+): `([^`]+)`", line)
        if m:
            out.append((m.group(1), str(Path(m.group(2)).expanduser())))
    return out


def read_exit(folder):
    try:
        pairs = (
            ln.split("=", 1)
            for ln in (folder / "exit").read_text().splitlines()
            if "=" in ln
        )
        return dict(pairs)
    except OSError:
        return None


def job_status(name):
    """The first word of `job-run --status <name>`: alive, finished, killed ..., or `unknown`."""
    try:
        done = subprocess.run(
            ["job-run", "--status", name], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    words = done.stdout.split()
    return words[0] if words else "unknown"


def drain_jobs(base=None):
    """One dict per `drain-*` folder whose `cmd` starts `drain `: name, repo (the
    `--repo` path, else empty), progress `[(timestamp, text)]`, `exit` (dict or None) and
    `status` (`alive`, `finished`, `killed`, `unknown`)."""
    base = base or jobs_dir()
    jobs = []
    for folder in sorted(base.glob("drain-*")):
        try:
            cmd = (folder / "cmd").read_text().strip()
        except OSError:
            continue
        if not cmd.startswith("drain "):
            continue
        m = re.search(r"--repo (\S+)", cmd)
        try:
            lines = (folder / "progress").read_text(errors="replace").splitlines()
        except OSError:
            lines = []
        progress = [(g.group(1), g.group(2)) for g in map(LINE.match, lines) if g]
        exit_info = read_exit(folder)
        jobs.append(
            {
                "name": folder.name,
                "repo": str(Path(m.group(1)).expanduser()) if m else "",
                "progress": progress,
                "exit": exit_info,
                "status": "finished" if exit_info else job_status(folder.name),
            }
        )
    return jobs


def fetch_counts(path):
    """`{ready, human, triage: {unlabeled, needs-triage, needs-info, total}}` for the repo
    checked out at `path`, from one `gh issue list`; `None` when gh cannot answer.
    Ready is unblocked `ready-for-agent` only, as `flow/bin/issue-counts` counts it."""
    try:
        done = subprocess.run(
            [
                "gh",
                "issue",
                "list",
                "--state",
                "open",
                "--limit",
                "500",
                "--json",
                "labels,blockedBy",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=path,
        )
        issues = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    if not isinstance(issues, list):
        return None
    ready = human = 0
    split = {"unlabeled": 0, "needs-triage": 0, "needs-info": 0}
    triage = 0
    for issue in issues:
        labels = {x["name"] for x in issue.get("labels", [])}
        if "ready-for-agent" in labels and not issue.get("blockedBy"):
            ready += 1
        human += "ready-for-human" in labels
        hits = [k for k in ("needs-triage", "needs-info") if k in labels]
        if not labels:
            hits = ["unlabeled"]
        for k in hits:
            split[k] += 1
        triage += bool(hits)
    return {"ready": ready, "human": human, "triage": {**split, "total": triage}}


class CountsCache:
    """Counts per repo path, refreshed in the background, `gh` at most two at a time. A
    read never waits on gh: it returns the last answer (or `None` while the first is
    out) and starts a refresh once the entry is older than the ttl."""

    def __init__(self, ttl=COUNTS_TTL_SECONDS, fetch=fetch_counts):
        self.ttl, self.fetch = ttl, fetch
        self.data, self.inflight = {}, set()
        self.lock = threading.Lock()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=GH_AT_A_TIME)

    def get(self, path):
        with self.lock:
            stamp, value = self.data.get(path, (0, None))
            if time.time() - stamp > self.ttl and path not in self.inflight:
                self.inflight.add(path)
                self.pool.submit(self._refresh, path)
            return value

    def _refresh(self, path):
        try:
            value = self.fetch(path)
        finally:
            with self.lock:
                self.inflight.discard(path)
        with self.lock:
            old = self.data.get(path, (0, None))[1]
            # A failed read keeps the last good answer, and is retried at the next ttl.
            self.data[path] = (time.time(), value if value is not None else old)


def excerpt(text):
    text = " ".join((text or "").split())
    return text if len(text) <= EXCERPT else text[: EXCERPT - 1] + "\u2026"


def fetch_ticket(path, number):
    """`(ticket dict, None)` or `(None, why)` for issue `number` of the repo checked out at
    `path`, from one `gh issue view`: title, state, labels, `blocked_by`, a body excerpt
    and the last comment."""
    try:
        with GH_SLOTS:
            done = subprocess.run(
                [
                    "gh",
                    "issue",
                    "view",
                    str(number),
                    "--json",
                    "number,title,state,labels,blockedBy,body,comments",
                ],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=path,
            )
        issue = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        issue = None
    if not isinstance(issue, dict):
        return None, f"gh could not read #{number}"
    comments = issue.get("comments") or []
    last = comments[-1] if comments else None
    return {
        "number": issue.get("number", number),
        "title": issue.get("title", ""),
        "state": issue.get("state", ""),
        "labels": [x["name"] for x in issue.get("labels") or []],
        "blocked_by": [x["number"] for x in issue.get("blockedBy") or []],
        "excerpt": excerpt(issue.get("body")),
        "last_comment": last
        and {
            "author": (last.get("author") or {}).get("login", ""),
            "excerpt": excerpt(last.get("body")),
        },
    }, None


class TicketCache:
    """Ticket views per `(repo path, number)`, kept `ttl` seconds. A failed lookup is
    not kept, so the next hover retries."""

    def __init__(self, ttl=TICKET_TTL_SECONDS, fetch=fetch_ticket):
        self.ttl, self.fetch = ttl, fetch
        self.data, self.lock = {}, threading.Lock()

    def get(self, path, number):
        key = (path, number)
        with self.lock:
            stamp, value = self.data.get(key, (0, None))
        if value is not None and time.time() - stamp <= self.ttl:
            return value, None
        value, why = self.fetch(path, number)
        if value is not None:
            with self.lock:
                self.data[key] = (time.time(), value)
        return value, why
