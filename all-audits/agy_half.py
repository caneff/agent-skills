"""A sweep's `agy` side: the backend, the gate on each start, and the
second-opinion half (#2479): every planned audit run a second time on the
Antigravity CLI, in its own pool, beside Claude's. A sweep on `agy` alone
(#2932) takes the backend and the gate and no half; its failures are the
sweep's own.

Nothing in the second opinion can fail the sweep. A problem on this side (a
logged-out `agy`, a refused quota, a crashed launch) is an outcome for that
audit's row and no more; `driver.py` reads Claude alone for its failed list,
its exit status and its numbers. The files sit under one `agy` folder in each
place: `manifests/agy/`, `logs/agy/`, `collection/agy/`, and
`collection/agy/outcomes.json` records each
planned audit's status and reason."""

import json
import re
import shutil
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "common"))

import agy_audit
import agy_quota
import agy_session
from procs import Backend

AGY_DIR = "agy"
OUTCOMES_FILE = "outcomes.json"
PRINT_TIMEOUT_DEFAULT = "3000"  # seconds; SWEEP_AGY_TIMEOUT overrides
DONE, FAILED = "done", "failed"
# A status earlier sweeps wrote for a cached report: still read, never written (#3219).
LEGACY_REUSED = "reused"
HAS_REPORT = (DONE, LEGACY_REUSED)
SKIPPED, NOT_APPLICABLE = "skipped", "not applicable"
QUOTA_REASON = "agy quota reached"
SKIPPED_QUOTA = "skipped: agy quota reached"
# A command the user's agy settings put under `ask` is refused in a headless run
# and ends the turn before the manifest is written (a `rm -rf .venv` did, live
# check of 2026-12-13), so the child deletes nothing. `agy` does have subagents,
# and waits for them in print mode (docs/research/agy-headless-cli-reference.md,
# section 12), so an audit's shards fan out as on Claude.
AGY_PROMPT_INSTRUCTION = (
    "Where the skill says to fan out, fan its shards out with your own subagent tool,"
    " and wait for every subagent before you write the manifest. Start no `claude` process."
    " Delete nothing, and run no command that asks for confirmation (`rm -rf`, `sudo`,"
    " `git clean`, `git reset --hard`): this run cannot answer, so such a command is"
    " refused and ends your session before the manifest is written. Leave any file"
    " your tools create, `.venv` included."
    " Never set `BypassSandbox` on a command. When a command fails at sandbox setup, stop"
    " and say so."
    ' Start each subagent that only reads with `Model: "pro"`, never the default, and at'
    " most 4 at a time. Check their findings against the code yourself and write the"
    " report yourself."
)
# What a rerun after a quota stop says: the stopped conversation already holds the
# audit's prompt and the subagents' results, so it adds only the manifest path.
RESUME_INSTRUCTION = (
    "The Gemini quota cut this audit off. Continue it from where it stood. Use what the"
    " finished subagents already returned; start only the parts that never reported, and"
    " do not wait on a subagent or command from before the stop. Then write the report"
    " and write a manifest to {manifest} (as the first message asked)."
)
# The words `audit_run.manifest_instruction` puts around the manifest path; the rerun
# reads the path back between them, so the two share these constants.
MANIFEST_LEAD = "write a manifest to "
MANIFEST_TAIL = " \u2014 a JSON object with"
_MANIFEST_PATH = re.compile(
    re.escape(MANIFEST_LEAD) + "(.+?)" + re.escape(MANIFEST_TAIL)
)


def denied_reason(log_path):
    """ "denied: <actions>" from the JSON answer in an `agy` log, or None when it
    names none. `agy` soft-denies a call, ends the turn and still reports
    `SUCCESS`, so this is the only place the cause is written."""
    text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        try:
            denied = json.loads(line)["denied_actions"]
            actions = dict.fromkeys(str(d["action"]) for d in denied)
        except (ValueError, KeyError, TypeError):
            continue
        if actions:
            return "denied: " + ", ".join(actions)
    return None


def backend(timeout):
    """The `agy` audit backend: `agy_audit.audit` with the print `timeout`. A run
    is read for a sandbox bypass only when its `agy` was started. A run that stopped on
    quota is run again in the same conversation, with `RESUME_INSTRUCTION` for a prompt;
    one whose log names no conversation, or whose prompt names no manifest, starts afresh."""
    started = set()
    stopped = {}  # log -> conversation id of the run that stopped on quota

    def launch(prompt, repo, log):
        conversation = stopped.pop(log, None)
        manifest = _MANIFEST_PATH.search(prompt)
        if conversation and manifest:
            print(f"[agy] resuming conversation {conversation}")
            prompt = RESUME_INSTRUCTION.format(manifest=manifest.group(1))
        else:
            conversation = None
        why = agy_audit.audit(
            prompt,
            repo,
            log,
            timeout,
            on_start=lambda: started.add(log),
            conversation=conversation,
        )
        if quota_stop(why) and (found := agy_audit.conversation_id(log)):
            stopped[log] = found
        return why

    def bypass_reason(log):
        return agy_audit.bypass_reason(log) if log in started else None

    return Backend(AGY_DIR, launch, denied_reason, bypass_reason)


def quota_stop(reason):
    """Whether one run's failure `reason` is a quota refusal."""
    return bool(reason) and reason.startswith(QUOTA_REASON)


class Gate:
    """One sweep's `agy` starts: none without a login, read once before any
    `agy` starts, and none after a quota refusal. A paced sweep (#3199) never calls
    `note`: `run_paced` waits a quota refusal out."""

    def __init__(self):
        self.problem = agy_session.login_problem()
        self._quota = threading.Event()

    def refusal(self):
        """Why no further `agy` may start, or None."""
        if self.problem:
            return self.problem
        return SKIPPED_QUOTA if self._quota.is_set() else None

    def note(self, reason):
        """Read one run's failure reason for a quota refusal."""
        if quota_stop(reason):
            self._quota.set()


def run_paced(pacer, name, attempt, is_quota, refused):
    """`attempt()` once the pacer lets `name` start, and again after the reset while
    `is_quota(result)`, at most `agy_quota.MAX_REPEATS` times more: the last quota stop
    is the result, the audit's failure. `refused(why)` is the result when the pacer ends
    the sweep (a weekly quota out for too long)."""
    for n in range(agy_quota.MAX_REPEATS + 1):
        if why := pacer.wait(name):
            return refused(why)
        result = attempt()
        if not is_quota(result):
            return result
        if n < agy_quota.MAX_REPEATS:
            print(f"[{name}:agy] stopped on quota; running again after the reset")
            pacer.stopped()
    return result


def ask(prompt, repo, timeout, log=None, pacer=None):
    """One `agy -p` answer to `prompt`: `(text, None)`, or `("", why)`. The
    run's output goes to `log`, or to a temporary file. With a `pacer` it waits
    out the quota as an audit does (#3199)."""
    if pacer:
        return run_paced(
            pacer,
            "synthesis",
            lambda: ask(prompt, repo, timeout, log),
            lambda answer: quota_stop(answer[1]),
            lambda why: ("", why),
        )
    with tempfile.TemporaryDirectory(prefix="agy-ask-") as scratch:
        target = log or str(Path(scratch, "agy.log"))
        if log:
            Path(log).write_text("", encoding="utf-8")
        try:
            code, text = agy_audit.ask(prompt, repo, target, timeout)
        except agy_session.QuotaReached:
            return "", QUOTA_REASON
        except agy_session.Refused as exc:
            denied = denied_reason(target) if Path(target).exists() else None
            return "", denied or str(exc)
        if code:
            return "", f"`agy` exited {code}"
        return text.strip(), None


def _outcome(status, reason=""):
    return {"status": status, "reason": reason}


def status_text(outcome):
    """What a row's second-opinion cell says when there is no report to link."""
    if outcome["status"] == NOT_APPLICABLE:
        return f"NOT APPLICABLE: {outcome['reason']}"
    return outcome["reason"]


class Half:
    """One sweep's second-opinion pool. `start` begins it (once); `finish`
    waits and returns `{audit: {"status", "reason"}}`, status `done`,
    `failed`, `skipped` or `not applicable` (the constants above)."""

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
        gate = Gate()
        if gate.problem:
            self.outcomes = {n: _outcome(FAILED, gate.problem) for n in self.names}
            for n in self.names:
                print(f"[{n}:agy] FAILED: {gate.problem}")
            return
        Path(self.logs).mkdir(parents=True, exist_ok=True)

        def one(name):
            if name in self.not_applicable:  # no child, no report
                print(f"[{name}:agy] not applicable: {self.not_applicable[name]}")
                return _outcome(NOT_APPLICABLE, self.not_applicable[name])
            if refusal := gate.refusal():
                return _outcome(SKIPPED, refusal)
            try:
                reason = self.run_one(
                    name, self.repo, self.logs, self.manifests, None, self.backend
                )
            except Exception as e:  # never the sweep's failure
                reason = f"second opinion crashed: {type(e).__name__}: {e}"
            gate.note(reason)
            return _outcome(FAILED, reason) if reason else _outcome(DONE)

        with ThreadPoolExecutor(max_workers=min(self.jobs, len(self.names))) as ex:
            self.outcomes = dict(zip(self.names, ex.map(one, self.names), strict=True))


def collect(manifests, collection, outcomes, collect_one):
    """Copy each finished audit's agy report into `collection/agy/<audit>`,
    write `outcomes.json`, and return `{audit: (report link relative to
    `collection` or "", status text)}` for the index. A failed or skipped run
    collects no report, and an earlier sweep's report for it is removed.
    `collect_one(manifests_dir, name, collection_dir, dest)` is the driver's
    manifest reader; a report it cannot collect turns the outcome to failed.
    The file keeps an earlier sweep's outcomes for the audits this run did not plan."""
    root = Path(collection, AGY_DIR)
    root.mkdir(parents=True, exist_ok=True)
    for name, outcome in outcomes.items():
        if outcome["status"] == DONE:
            why = collect_one(str(Path(manifests, AGY_DIR)), name, str(root), name)
            if why:
                outcome.update(status=FAILED, reason=why)
        if outcome["status"] != DONE:
            shutil.rmtree(root / name, ignore_errors=True)
    path = root / OUTCOMES_FILE
    merged = {**_earlier(path), **outcomes}  # this run's entries win (#2476)
    path.write_text(json.dumps(merged, indent=1), encoding="utf-8")
    return _cells(root, merged)


def _earlier(path):
    """The outcomes an earlier sweep into the same `--out` recorded, so a rerun
    of a few audits leaves the others' cells alone; none when unreadable."""
    try:
        earlier = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return earlier if isinstance(earlier, dict) else {}


def _cells(root, outcomes):
    cells = {}
    for name, outcome in outcomes.items():
        htmls = (
            sorted(p.name for p in (root / name).glob("*.html"))
            if outcome["status"] in HAS_REPORT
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
