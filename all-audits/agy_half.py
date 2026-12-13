"""The second-opinion half of a sweep (#2479): every planned audit run a second
time on the Antigravity CLI, in its own pool, beside Claude's.

Nothing here can fail the sweep. A problem on this side (a logged-out `agy`, a
refused quota, a crashed launch) is an outcome for that audit's row and no more;
`driver.py` reads Claude alone for its failed list, its exit status and its
numbers. The files sit under one `agy` folder in each place: `manifests/agy/`,
`logs/agy/`, `collection/agy/`, and `collection/agy/outcomes.json` records each
planned audit's status and reason."""

import json
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "common"))

import agy_audit
import agy_session
from procs import Backend

AGY_DIR = "agy"
OUTCOMES_FILE = "outcomes.json"
PRINT_TIMEOUT_DEFAULT = "3000"  # seconds; SWEEP_AGY_TIMEOUT overrides
QUOTA_REASON = "agy quota reached"
SKIPPED_QUOTA = "skipped: agy quota reached"
# Claude fans an audit's shards out to subagents; `agy` has none to start. A
# command the user's agy settings put under `ask` is refused in a headless run
# and ends the turn before the manifest is written (a `rm -rf .venv` did, live
# check of 2026-12-13), so the child deletes nothing.
NO_SUBAGENT_INSTRUCTION = (
    "Do every shard yourself, one after another, and start no `claude` process or subagent."
    " Delete nothing, and run no command that asks for confirmation (`rm -rf`, `sudo`,"
    " `git clean`, `git reset --hard`): this run cannot answer, so such a command is"
    " refused and ends your session before the manifest is written. Leave any file"
    " your tools create, `.venv` included."
)


def backend(timeout):
    """The `agy` audit backend: `agy_audit.audit` with the print `timeout`."""
    return Backend(
        AGY_DIR, lambda prompt, repo, log: agy_audit.audit(prompt, repo, log, timeout)
    )


def plan(plan, selected, force, gated, decide):
    """Split `selected` into `plan.agy_reused` (a gated audit whose agy report
    is cached and unchanged, #2480) and `plan.agy_to_run`."""
    for name in selected:
        if name in gated and not force:
            d = decide(name, gated[name], backend=AGY_DIR)
            if not d.run and d.report_dir and Path(d.report_dir).is_dir():
                plan.agy_reused[name] = (d.report_dir, d.sha)
                print(
                    f"[{name}:agy] skipped (unchanged since {d.sha[:8]}), reusing cached report"
                )
                continue
        plan.agy_to_run.append(name)


def cache(outcomes, collection, stable, gated, update_cache, replace_dir):
    """Remember each gated audit's finished agy run under `stable/agy/<audit>`;
    a failed or skipped run writes no entry (#2480)."""
    for name, outcome in outcomes.items():
        if name in gated and outcome["status"] == "done":
            dest = str(Path(stable, AGY_DIR, name))
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            replace_dir(str(Path(collection, AGY_DIR, name)), dest)
            update_cache(name, dest, backend=AGY_DIR)


def _outcome(status, reason=""):
    return {"status": status, "reason": reason}


def status_text(outcome):
    """What a row's second-opinion cell says when there is no report to link."""
    if outcome["status"] == "not applicable":
        return f"NOT APPLICABLE: {outcome['reason']}"
    return outcome["reason"]


class Half:
    """One sweep's second-opinion pool. `start` begins it (once); `finish`
    waits and returns `{audit: {"status", "reason"}}`, status `done`,
    `failed`, `skipped` or `not applicable`."""

    def __init__(self, repo, names, not_applicable, run, run_one, jobs, timeout):
        self.repo, self.names, self.not_applicable = repo, names, not_applicable
        self.logs = str(Path(run.logs, AGY_DIR))
        self.manifests = str(Path(run.manifests, AGY_DIR))
        self.run_one, self.jobs, self.backend = run_one, jobs, backend(timeout)
        self.outcomes, self._thread = {}, None

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._go)
            self._thread.start()

    def finish(self):
        self.start()
        self._thread.join()
        return self.outcomes

    def _go(self):
        problem = agy_session.login_problem()  # once, before any `agy` starts
        if problem:
            self.outcomes = {n: _outcome("failed", problem) for n in self.names}
            for n in self.names:
                print(f"[{n}:agy] FAILED: {problem}")
            return
        Path(self.logs).mkdir(parents=True, exist_ok=True)
        quota = threading.Event()

        def one(name):
            if name in self.not_applicable:  # no child, no report
                print(f"[{name}:agy] not applicable: {self.not_applicable[name]}")
                return _outcome("not applicable", self.not_applicable[name])
            if quota.is_set():
                return _outcome("skipped", SKIPPED_QUOTA)
            try:
                reason = self.run_one(
                    name, self.repo, self.logs, self.manifests, None, self.backend
                )
            except Exception as e:  # never the sweep's failure
                reason = f"second opinion crashed: {type(e).__name__}: {e}"
            if reason == QUOTA_REASON:
                quota.set()
            return _outcome("failed", reason) if reason else _outcome("done")

        with ThreadPoolExecutor(max_workers=min(self.jobs, len(self.names))) as ex:
            self.outcomes = dict(zip(self.names, ex.map(one, self.names), strict=True))


def collect(manifests, collection, outcomes, collect_one, reused=None):
    """Copy each finished audit's agy report into `collection/agy/<audit>`,
    write `outcomes.json`, and return `{audit: (report link relative to
    `collection` or "", status text)}` for the index. A failed or skipped run
    collects no report, and an earlier sweep's report for it is removed.
    `collect_one(manifests_dir, name, collection_dir, dest)` is the driver's
    manifest reader; a report it cannot collect turns the outcome to failed.
    `reused` is `{audit: (cached report dir, sha)}` (#2480): each is copied in
    and its outcome, added to `outcomes` itself, says it was reused."""
    root = Path(collection, AGY_DIR)
    root.mkdir(parents=True, exist_ok=True)
    for name, (cached, sha) in (reused or {}).items():
        shutil.rmtree(root / name, ignore_errors=True)
        shutil.copytree(cached, root / name)
        outcomes[name] = _outcome("reused", f"unchanged since {sha[:8]}")
    for name, outcome in outcomes.items():
        if outcome["status"] == "done":
            why = collect_one(str(Path(manifests, AGY_DIR)), name, str(root), name)
            if why:
                outcome.update(status="failed", reason=why)
        if outcome["status"] not in ("done", "reused"):
            shutil.rmtree(root / name, ignore_errors=True)
    (root / OUTCOMES_FILE).write_text(json.dumps(outcomes, indent=1), encoding="utf-8")
    return _cells(root, outcomes)


def _cells(root, outcomes):
    cells = {}
    for name, outcome in outcomes.items():
        htmls = (
            sorted(p.name for p in (root / name).glob("*.html"))
            if outcome["status"] in ("done", "reused")
            else []
        )
        cells[name] = (
            f"{AGY_DIR}/{name}/{htmls[0]}" if htmls else "",
            status_text(outcome),
        )
    return cells


def stored(collection):
    """`(outcomes, cells)` of a finished collection's second opinion, read from
    `collection/agy/outcomes.json` and its reports, starting nothing: what
    `load` and `index` show. `({}, None)` when the sweep ran no second opinion;
    a file that cannot be read stops the run, never reads as none."""
    path = Path(collection, AGY_DIR, OUTCOMES_FILE)
    if not path.is_file():
        return {}, None
    try:
        outcomes = json.loads(path.read_text(encoding="utf-8"))
        cells = _cells(path.parent, outcomes)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        sys.exit(f"all-audits: {path} unreadable ({e!r})")
    return outcomes, cells


def report_links(collection):
    """{audit: agy report path relative to `collection`} for each audit that
    has one, as the stored sweep shows it."""
    _, cells = stored(collection)
    return {n: link for n, (link, _) in (cells or {}).items() if link}
