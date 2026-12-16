#!/usr/bin/env python3
"""`scheduled.py`: one audit on one repo, when quota is left over (#2429).

The loop's design answers (`flow/claude/OPERATIONS.md` § Adding a loop):

1. Trigger: `flow/systemd/scheduled-audit.timer`, hourly.
2. Reads the usage snapshot on research-queue's `usage-snapshot` branch,
   `scheduled.json`, and the repo's open issues. Writes one stored sweep, one
   `needs-triage` audit record when it found something or failed, and its
   rotation state under `stored_sweeps_base()/.scheduled/`.
3. Triggers nothing.
4. A person re-enters at the record: `/all-audits triage <issue>`.
5. Two runs: systemd never overlaps a oneshot unit, and a lock file refuses a
   run typed beside it.
6. The same finding twice: rejections go to the repo's `.audit-ignore.md`, a
   new record links the one still open, and a repo with `CAP` open records is
   skipped. A hand-typed `/all-audits` is not capped.

The quota rule is the research-queue drainer's own `plan.ts`, asked through
`quota_gate.mjs`. `scheduled.json` lists `{"path", "audits"}` per repo, `audits`
defaulting to the whole set; each run takes the next repo, and that repo's next
audit. `SCHEDULED_AUDIT_CONFIG` and `SCHEDULED_AUDIT_QUEUE` (the research-queue
checkout) replace the two defaults.

Exit 0: an audit ran, or nothing was due (gate closed, every repo capped, a run
already going). Exit 1: something could not be read, or an audit failed.
"""

import datetime as _dt
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE))
import driver
import stored_sweeps
import tracker_core
from audits_data import AUDIT_NAMES

CAP = 3
SNAPSHOT = "repos/caneff/research-queue/contents/usage.json?ref=usage-snapshot"


class Unreadable(Exception):
    """An answer this run needs could not be had; the message says why."""


def _output(argv, stdin=None):
    try:
        p = subprocess.run(
            argv, input=stdin, capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unreadable(f"{argv[0]}: {e}") from None
    if p.returncode:
        raise Unreadable(f"{argv[0]} exited {p.returncode}: {p.stderr.strip()[-500:]}")
    return p.stdout


def quota():
    """{"open": bool, "reason": str} by the drainer's rule on its snapshot."""
    queue = os.environ.get("SCHEDULED_AUDIT_QUEUE") or "~/src/research-queue"
    snapshot = _output(
        ["gh", "api", "-H", "Accept: application/vnd.github.raw", SNAPSHOT]
    )
    plan = Path(queue).expanduser() / "plan.ts"
    out = _output(["node", str(HERE / "quota_gate.mjs"), str(plan)], snapshot)
    return json.loads(out)


def load_repos():
    path = Path(os.environ.get("SCHEDULED_AUDIT_CONFIG") or HERE / "scheduled.json")
    try:
        repos = [
            (str(Path(r["path"]).expanduser()), list(r.get("audits", AUDIT_NAMES)))
            for r in json.loads(path.read_text(encoding="utf-8"))["repos"]
        ]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Unreadable(f"{path}: {e!r}") from None
    if not repos:
        raise Unreadable(f"{path}: lists no repo")
    for repo, audits in repos:
        if not audits:
            raise Unreadable(f"{path}: {repo}: lists no audit")
        unknown = sorted(set(audits) - set(AUDIT_NAMES))
        if unknown:
            raise Unreadable(f"{path}: {repo}: unknown audits {unknown}")
    return repos


def open_records(slug):
    """How many audit records are open on `slug`; raises rather than guess."""
    try:
        issues = stored_sweeps.new_tracker(slug).open_issues(
            "number,title", stored_sweeps.SPEC_LIST_LIMIT
        )
        count = sum(
            str(i["title"]).startswith(stored_sweeps.RECORD_TITLE_PREFIX)
            for i in issues
        )
    except (tracker_core.TrackerError, KeyError, TypeError) as e:
        raise Unreadable(f"{slug}: open-record count failed ({e})") from None
    if count < CAP and len(issues) >= stored_sweeps.SPEC_LIST_LIMIT:
        raise Unreadable(f"{slug}: open-record count may be incomplete")
    return count


def load_state(path):
    if not path.exists():
        return {"repo": 0, "audit": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return {"repo": int(state["repo"]), "audit": dict(state["audit"])}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Unreadable(f"rotation state {path}: {e!r}") from None


def audit_one(repo, slug, audit):
    """Sweep `repo`'s default branch with `audit` alone; the Outcome."""
    name = slug.split("/", 1)[1]
    why = stored_sweeps.resume_unposted(name)
    if why:
        return driver.Outcome("failed", why)
    open_record, why = stored_sweeps.earlier_record(name)
    if why:
        return driver.Outcome("refused", why)
    sweep_id = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_root = Path(driver.cache_base(), "scheduled-" + sweep_id, driver.repo_key(repo))
    return driver._sweep_origin_default(
        repo,
        slug,
        str(run_root),
        sweep_id,
        only=[audit],
        short=False,
        force=False,
        open_record=open_record,
        backend="claude",  # the timer spends leftover Claude quota (#2932)
    )


def take_turn(state_path):
    """Run the next due audit; the exit code."""
    repos = load_repos()
    state = load_state(state_path)
    stored_sweeps.prune_closed_sweeps(driver.RUN_TTL_DAYS)
    code = 0
    for offset in range(len(repos)):
        i = (state["repo"] + offset) % len(repos)
        repo, audits = repos[i]
        slug, refusal = stored_sweeps.repo_identity(repo)
        if refusal:
            print(f"{repo}: refused ({refusal})", file=sys.stderr)
            code = 1
            continue
        count = open_records(slug)
        if count >= CAP:
            print(f"{slug}: skipped, {count} open audit records")
            continue
        turn = int(state["audit"].get(repo, 0))
        audit = audits[turn % len(audits)]
        # Before the run, so an audit that crashes does not hold the rotation.
        state["repo"], state["audit"][repo] = i + 1, turn + 1
        stored_sweeps.write_json(str(state_path), state)
        print(f"scheduled audit: {audit} on {slug}")
        o = audit_one(repo, slug, audit)
        print(f"{slug}: {o.status} {o.reason} {o.issue_url}".rstrip())
        return 1 if o.status != "swept" else code
    return code


def main():
    home = Path(stored_sweeps.stored_sweeps_base(), ".scheduled")
    home.mkdir(parents=True, exist_ok=True)
    with (home / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("scheduled audit: a run is already going")
            return 0
        try:
            gate = quota()
        except (Unreadable, ValueError) as e:
            print(f"scheduled audit: quota gate unreadable: {e}", file=sys.stderr)
            return 1
        if not gate["open"]:
            print(f"scheduled audit: no leftover quota: {gate['reason']}")
            return 0
        try:
            return take_turn(home / "state.json")
        except Unreadable as e:
            print(f"scheduled audit: {e}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main())
