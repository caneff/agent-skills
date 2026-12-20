"""What the drain board reads: drain's job folders, `job-run --status`, the REPOS.md
Active list, and one `gh issue list` per repo for the counts. No judgment here;
`board_state` turns a snapshot into the page's state."""

import concurrent.futures
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import shellcmd

COUNTS_TTL_SECONDS = 90
GH_AT_A_TIME = 2  # eight in parallel broke a 256M cap in the prototype
TICKET_TTL_SECONDS = 120
OPEN_REREAD_SECONDS = 90  # how often a shown ticket is prefetched again while open
CLOSED_REREAD_SECONDS = 3600  # and once closed: a closed ticket hardly changes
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


def drain_log_dir():
    """Where drain keeps its seam logs: `$DRAIN_LOG_DIR`, as drain reads it, else
    `~/.cache/drain`."""
    return Path(os.environ.get("DRAIN_LOG_DIR") or Path.home() / ".cache/drain")


class ReposUnreadable(Exception):
    """REPOS.md could not be read; the message names the file and why."""


def listed_repos():
    """`[(name, checkout path)]` from the bullets of REPOS.md between `Active repos` and
    the next `## ` heading. Raises `ReposUnreadable` when the file cannot be read."""
    try:
        text = repos_file().read_text()
    except OSError as err:
        raise ReposUnreadable(f"cannot read {repos_file()}: {err.strerror}") from err
    out = []
    for line in text.split("## ", 1)[0].splitlines():
        m = re.match(r"^- ([\w.-]+): `([^`]+)`", line)
        if m:
            out.append((m.group(1), str(Path(m.group(2)).expanduser())))
    return out


def active_repos():
    """`listed_repos()` for the read view: an unreadable REPOS.md is no rows, and the
    page still shows drains. An action asks `listed_repos()`, which names the cause."""
    try:
        return listed_repos()
    except ReposUnreadable:
        return []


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


def rate_limit_reset():
    """The epoch second GitHub's rate limit lifts, from the headers of `gh api -i user`
    (`Retry-After` of a secondary limit, else `X-Ratelimit-Reset`), else None: also when gh
    could not run or the call succeeded, which proves no limit lifted (a secondary or
    GraphQL limit can refuse a drain while this REST call passes). Not `gh api
    rate_limit`: that endpoint reported budget left while calls were refused (2026-12-20)."""
    try:
        done = subprocess.run(
            ["gh", "api", "-i", "user"], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode == 0:
        return None
    headers = {}
    for line in done.stdout.splitlines():
        name, sep, value = line.partition(":")
        if sep:
            headers[name.strip().lower()] = value.strip()
    if headers.get("retry-after", "").isdigit():
        return time.time() + float(headers["retry-after"])
    if headers.get("x-ratelimit-reset", "").isdigit():
        return float(headers["x-ratelimit-reset"])
    return None


STATUS_RETRY_SECONDS = 2.0  # how soon an unanswered `job-run --status` is asked again
STATUS_CACHE = {}  # folder -> (asked at, folder signature, status)
STATUS_LOCK = threading.Lock()
STATUS_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=8)


def folder_signature(folder):
    """What `job-run --status` answers from: the mtimes and sizes of the job folder's files,
    and whether the process its pid file names exists (job-run's own `alive` test). A change
    to any of them makes a cached answer stale at once."""
    try:
        pid = (folder / "pid").read_text().strip()
    except OSError:
        pid = ""
    sig = [("alive", pid.isdigit() and Path("/proc", pid).exists())]
    for name in ("cmd", "progress", "exit", "pid", "waiting"):
        try:
            st = (folder / name).stat()
            sig.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((name, None, None))
    return tuple(sig)


def cached_job_status(folder):
    """`job_status(folder.name)`, asked once per change of `folder_signature`. `unknown` is no
    answer, so it is asked again after `STATUS_RETRY_SECONDS`."""
    sig, now = folder_signature(folder), time.monotonic()
    with STATUS_LOCK:
        at, old_sig, status = STATUS_CACHE.get(str(folder), (0, None, None))
    answered = status is not None and status != "unknown"
    if old_sig == sig and (answered or now - at < STATUS_RETRY_SECONDS):
        return status
    status = job_status(folder.name)
    with STATUS_LOCK:
        STATUS_CACHE[str(folder)] = (time.monotonic(), sig, status)
    return status


def drain_jobs():
    """One dict per `drain-*` folder whose `cmd` starts `drain `: name, repo (the
    `--repo` path, else empty), progress `[(timestamp, text)]`, `exit` (dict or None) and
    `status` (`alive`, `finished`, `killed`, `unknown`)."""
    jobs, pending = [], []
    for folder in sorted(jobs_dir().glob("drain-*")):
        try:
            cmd = (folder / "cmd").read_text().strip()
        except FileNotFoundError:
            continue
        except OSError:  # a folder that cannot be read is not "no drain"
            jobs.append(
                {
                    "name": folder.name,
                    "repo": str(folder),  # the row is named for the folder itself
                    "progress": [],
                    "exit": None,
                    "status": "unknown",
                }
            )
            continue
        if not cmd.startswith("drain "):
            continue
        m = re.search(r"--repo (\S+)", cmd)
        unreadable = False
        try:
            lines = (folder / "progress").read_text(errors="replace").splitlines()
        except FileNotFoundError:
            lines = []
        except OSError:
            lines, unreadable = [], True
        progress = [(g.group(1), g.group(2)) for g in map(LINE.match, lines) if g]
        exit_info = read_exit(folder)
        job = {
            "name": folder.name,
            "repo": str(Path(m.group(1)).expanduser()) if m else "",
            "progress": progress,
            "exit": exit_info,
            "status": "finished" if exit_info else "unknown",
        }
        jobs.append(job)
        if not exit_info and not unreadable:
            pending.append((job, folder))
    for (job, _), status in zip(
        pending,
        STATUS_POOL.map(lambda p: cached_job_status(p[1]), pending),
        strict=True,
    ):
        job["status"] = status
    return jobs


def open_blockers(issue):
    """Numbers of the OPEN issues blocking `issue`, from gh's `blockedBy`, which is
    `{"nodes": [{"number", "state", ...}], "totalCount": n}`. Raises `ValueError` on any other
    shape: an answer gh did not give is never read as "nothing blocks it"."""
    blocked = issue.get("blockedBy")
    try:
        return [x["number"] for x in blocked["nodes"] if x["state"] == "OPEN"]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"unexpected blockedBy shape: {blocked!r}") from exc


ISSUE_LIMIT = 500


def fetch_counts(path):
    """`{ready, human, triage: {unlabeled, needs-triage, needs-info, total}, open}` for the repo
    checked out at `path`, from one `gh issue list`; `None` when gh cannot answer.
    Ready is `ready-for-agent`, with no OPEN blocker and unclaimed (no assignee, no
    `in-progress` label), as `implement-spec/frontier.py` counts it. `open` is the sorted numbers of every open
    issue, or None when that list may be cut at the limit or lacks a number."""
    try:
        done = subprocess.run(
            [
                "gh",
                "issue",
                "list",
                "--state",
                "open",
                "--limit",
                str(ISSUE_LIMIT),
                "--json",
                "number,labels,blockedBy,assignees",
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
    numbers = [i.get("number") for i in issues]
    # `open` is kept only for a whole answer (see the docstring).
    complete = len(issues) < ISSUE_LIMIT and all(type(n) is int for n in numbers)
    split = {"unlabeled": 0, "needs-triage": 0, "needs-info": 0}
    triage = 0
    for issue in issues:
        labels = {x["name"] for x in issue.get("labels", [])}
        try:
            claimed = bool(issue.get("assignees")) or "in-progress" in labels
            if "ready-for-agent" in labels and not claimed and not open_blockers(issue):
                ready += 1
        except ValueError:
            return None
        human += "ready-for-human" in labels
        hits = [k for k in ("needs-triage", "needs-info") if k in labels]
        if not labels:
            hits = ["unlabeled"]
        for k in hits:
            split[k] += 1
        triage += bool(hits)
    return {
        "ready": ready,
        "human": human,
        "triage": {**split, "total": triage},
        "open": sorted(numbers) if complete else None,
    }


def counts_file():
    """Where the last counts are kept: `counts.json` in `$DRAIN_BOARD_CACHE_DIR` (the
    queue's folder), else `~/.cache/drain-board`."""
    base = os.environ.get("DRAIN_BOARD_CACHE_DIR") or "~/.cache/drain-board"
    return Path(base).expanduser() / "counts.json"


def _is_counts(value):
    triage = value.get("triage") if isinstance(value, dict) else None
    opened = value.get("open") if isinstance(value, dict) else None
    return (
        (
            opened is None
            or (isinstance(opened, list) and all(type(n) is int for n in opened))
        )
        and isinstance(triage, dict)
        and all(type(value.get(k)) is int for k in ("ready", "human"))
        and all(
            type(triage.get(k)) is int
            for k in ("unlabeled", "needs-triage", "needs-info", "total")
        )
    )


def load_counts(path):
    """`{repo path: (saved at, counts)}` from the saved file; `{}` when it is missing or
    cannot be read, and an entry without a valid stamp or counts is left out: counts
    without an age are never served."""
    try:
        raw = json.loads(Path(path).read_text())
        entries = {}
        for repo, entry in raw.items():
            at = entry["at"]
            if (
                type(at) in (int, float)
                and 0 < at <= time.time() + 60
                and _is_counts(entry["counts"])
            ):
                # A saved open list is old: a ticket filed since would read as closed.
                entries[str(repo)] = (float(at), {**entry["counts"], "open": None})
        return entries
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


class CountsCache:
    """Counts per repo path, refreshed in the background, `gh` at most two at a time. A
    read never waits on gh: it returns the last answer (or `None` while the first is
    out) and starts a refresh once the entry is older than the ttl. Each good answer is
    saved to `counts_file()`; at start the saved ones are served with their age until a
    fresh read replaces them (`saved_at`)."""

    def __init__(self):
        self.data, self.inflight = {}, set()
        self.lock = threading.Lock()
        self.saved = load_counts(counts_file())  # paths not yet refreshed this run
        self.good = dict(self.saved)  # what the file holds: the last good read per path
        self.data.update(self.saved)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=GH_AT_A_TIME)

    def get(self, path):
        with self.lock:
            stamp, value = self.data.get(path, (0, None))
            if time.time() - stamp > COUNTS_TTL_SECONDS and path not in self.inflight:
                try:
                    self.pool.submit(self._refresh, path)
                except RuntimeError:  # the server shut down
                    return value
                self.inflight.add(path)
            return value

    def _refresh(self, path):
        try:
            value = fetch_counts(path)
        finally:
            with self.lock:
                self.inflight.discard(path)
        with self.lock:
            old = self.data.get(path, (0, None))[1]
            # A failed read keeps the last good answer, and is retried at the next ttl.
            # The kept answer's open list is stale, so it no longer says a ticket is closed.
            kept = {**old, "open": None} if old is not None else None
            self.data[path] = (time.time(), value if value is not None else kept)
            if value is not None:
                self.saved.pop(path, None)
                self.good[path] = (time.time(), value)
                self._save()

    def _save(self):
        """Write the answers out (the lock is held). A failed write is not an error: the
        board runs on, and the next good read writes again."""
        out = {p: {"at": at, "counts": v} for p, (at, v) in self.good.items()}
        target = counts_file()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(json.dumps(out))
            tmp.replace(target)
        except OSError:
            pass

    def saved_at(self, path):
        """Epoch seconds the answer for `path` was read when it is still a saved one (not
        yet refreshed this run), else None. The page's age is its own clock minus this, so
        the state stays still between reads."""
        with self.lock:
            return self.saved[path][0] if path in self.saved else None

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)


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
    try:
        blocked_by = open_blockers(issue)
    except ValueError:
        return None, f"gh gave #{number} in a shape the board cannot read"
    comments = issue.get("comments") or []
    last = comments[-1] if comments else None
    return {
        "number": issue.get("number", number),
        "title": issue.get("title", ""),
        "state": issue.get("state", ""),
        "labels": [x["name"] for x in issue.get("labels") or []],
        "blocked_by": blocked_by,
        "excerpt": excerpt(issue.get("body")),
        "last_comment": last
        and {
            "author": (last.get("author") or {}).get("login", ""),
            "excerpt": excerpt(last.get("body")),
        },
    }, None


class TicketCache:
    """Ticket views per `(repo path, number)`. A cached view is served at once whatever its
    age; one past `TICKET_TTL_SECONDS` is also due for `prefetch`. A failed lookup
    is not kept, so the next hover retries. `prefetch` fills the cache in the background,
    one `gh` at a time (so a hover on a ticket not yet fetched always finds a free slot),
    reading an open ticket again no sooner than `OPEN_REREAD_SECONDS` after the last try
    and a closed one no sooner than `CLOSED_REREAD_SECONDS`."""

    def __init__(self):
        self.data, self.lock = {}, threading.Lock()
        self.tried, self.pending = {}, set()
        self.closed = False
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)

    def get(self, path, number):
        key = (path, number)
        with self.lock:
            stamp, value = self.data.get(key, (0, None))
        if value is not None:
            if time.time() - stamp > TICKET_TTL_SECONDS:
                self.prefetch([key])  # stale: answered now, re-read in the background
            return value, None
        value, why = fetch_ticket(path, number)
        if value is not None:
            with self.lock:
                self.data[key] = (time.time(), value)
        return value, why

    def _wait_for(self, key):
        """Seconds a try of `key` must be that old before the next one."""
        value = self.data.get(key, (0, None))[1]
        closed = value is not None and value.get("state") == "CLOSED"
        return CLOSED_REREAD_SECONDS if closed else OPEN_REREAD_SECONDS

    def prefetch(self, wanted):
        """Read, in the background, each `(repo path, number)` of `wanted` that is due.
        Returns at once."""
        now = time.time()
        with self.lock:
            for key in wanted:
                if self.closed or key in self.pending:
                    continue
                if now - self.tried.get(key, 0) < self._wait_for(key):
                    continue
                self.pending.add(key)
                self.pool.submit(self._prefetch_one, key)

    def _prefetch_one(self, key):
        if self.closed:
            return
        try:
            value, _ = fetch_ticket(*key)
        except Exception:  # the prefetch worker must outlive one bad ticket
            value = None
        with self.lock:
            self.pending.discard(key)
            self.tried[key] = time.time()
            if value is not None:
                self.data[key] = (time.time(), value)

    def close(self):
        """Stop the background reads: none starts after this, queued ones are dropped."""
        with self.lock:
            self.closed = True
        self.pool.shutdown(wait=False, cancel_futures=True)


MEMORY_TTL_SECONDS = 10
MEMORY_STALE_SECONDS = 30  # an older reading is not shown as the current one
MEMORY_LINE = re.compile(r"^used=(\d+)M total=(\d+)M claimable=(\d+)M$")
MEMORY = {"at": 0.0, "value": None, "inflight": False}
MEMORY_LOCK = threading.Lock()


def read_memory():
    """`{used, total}` in MiB from `job-run --memory-status`, the measure its admission
    uses, or None when job-run did not answer or answered something else: an unread figure
    is never zero."""
    try:
        done = subprocess.run(
            ["job-run", "--memory-status"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = MEMORY_LINE.match(done.stdout.strip()) if done.returncode == 0 else None
    return {"used": int(m.group(1)), "total": int(m.group(2))} if m else None


def _refresh_memory():
    value = read_memory()
    with MEMORY_LOCK:
        MEMORY.update(at=time.time(), value=value, inflight=False)


def memory_figure():
    """The last memory reading, at once. One older than `MEMORY_TTL_SECONDS` is read again in
    a thread, so a state read never waits on job-run; None until the first reading arrives,
    whenever the last one failed, and for one older than `MEMORY_STALE_SECONDS` (nothing
    re-reads while no page is open)."""
    with MEMORY_LOCK:
        age = time.time() - MEMORY["at"]
        value = MEMORY["value"] if age <= MEMORY_STALE_SECONDS else None
        if age > MEMORY_TTL_SECONDS and not MEMORY["inflight"]:
            MEMORY["inflight"] = True
            threading.Thread(target=_refresh_memory, daemon=True).start()
    return value


SLUG_RETRY_SECONDS = 60
SLUGS = {}  # repo path -> (slug or None, the time git may be asked again or None)


def github_slug(path):
    """`owner/name` of the repo at `path` from its origin remote (common/shellcmd.py's reader),
    read once; None when its origin is not on GitHub. A git that fails (no origin, a timeout)
    is None for `SLUG_RETRY_SECONDS`, then asked again."""
    slug, retry_at = SLUGS.get(path, (None, 0))
    if retry_at is not None and time.time() >= retry_at:
        try:
            slug, retry_at = shellcmd.origin_slug(path), None
        except shellcmd.CmdError:
            slug, retry_at = None, time.time() + SLUG_RETRY_SECONDS
        SLUGS[path] = (slug, retry_at)
    return slug
