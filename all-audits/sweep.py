"""One sweep: the run folder, the plan, execute and `run_sweep`."""

import concurrent.futures
import dataclasses
import datetime as _dt
import os
import re
import shutil
import sys
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_half
import agy_quota
import auditlib
import ignore_match
from audit_run import (
    clear_manifest,
    manifest_path_for,
    report_failure,
    run_one,
)
from audits_data import (
    AUDIT_LANGUAGES,
    AUDIT_NAMES,
    AUDIT_REPOS,
    GATED,
    SHORT_SET,
)
from index import collect, open_index
from procs import AGY, CLAUDE, cache_entry
from records import _abspath, cache_base, decide
from stored_sweeps import prune_closed_sweeps, write_json

PLAN_FILE = "plan.json"  # <run>/plan.json: the audits a sweep starts


RUN_TTL_DAYS = 3


@dataclasses.dataclass(frozen=True)
class RunDir:
    """The run folder's layout, made once for every mode. One owner for:
    resolving `--out` or a fresh `run-<timestamp>` under the cache base,
    pruning runs past the TTL, creating the sub-folders, and pointing TMPDIR
    at the run so an audit subprocess's temp files land inside it. Reports go
    to the audited checkout's `.scratch/` and are collected from there."""

    root: str
    logs: str
    collection: str
    manifests: str
    worktrees: str = ""

    @classmethod
    def create(cls, out, worktrees=False):
        base = cache_base()
        Path(base).mkdir(parents=True, exist_ok=True)
        root = (
            _abspath(out)
            if out
            else str(Path(base, "run-" + _dt.datetime.now().strftime("%Y%m%d-%H%M%S")))
        )
        # Prune only after `--out` is resolved, and never the run being asked
        # for: `index --out <old run>` must index it, not delete it.
        cutoff = _dt.datetime.now().timestamp() - RUN_TTL_DAYS * 86400
        for child in list(Path(base).iterdir()):
            if (
                child.name.startswith(("run-", "multi-"))
                and child.is_dir()
                and str(child) != root
                and child.stat().st_mtime < cutoff
            ):
                shutil.rmtree(child, ignore_errors=True)
        run = cls(
            root=root,
            logs=str(Path(root, "logs")),
            collection=str(Path(root, "collection")),
            manifests=str(Path(root, "manifests")),
            worktrees=str(Path(root, "worktrees")) if worktrees else "",
        )
        for d in (run.root, run.logs, run.collection, run.manifests, run.worktrees):
            if d:
                Path(d).mkdir(parents=True, exist_ok=True)
        os.environ["TMPDIR"] = run.root
        return run


@dataclasses.dataclass
class Plan:
    """What the sweep will do before it does anything: which audits run,
    which reuse a cached report, and the note the index prints for each skip.
    Deciding this spawns no audit."""

    to_run: list = dataclasses.field(default_factory=list)
    agy_to_run: list = dataclasses.field(default_factory=list)  # second opinion (#2479)
    agy_reused: dict = dataclasses.field(
        default_factory=dict
    )  # {audit: (dir, sha)} (#2480)
    reused: dict = dataclasses.field(default_factory=dict)
    skip_note: dict = dataclasses.field(default_factory=dict)
    skip_sha: dict = dataclasses.field(default_factory=dict)
    not_applicable: dict = dataclasses.field(
        default_factory=dict
    )  # {audit: language} (#1751)


def plan_sweep(
    repo, selected, force, base=None, key=None, second_opinion=False, backend=CLAUDE
):
    """Ask the staleness cache which of `selected` still needs a run, and
    which of those list languages (`audits_data`) the repo holds none of, or
    need a repo name it lacks."""
    base = base or cache_base()
    plan = Plan()
    entry = cache_entry(backend)
    for name in selected:
        if name in GATED and not force:
            d = decide(repo, name, GATED[name], base=base, key=key, backend=entry)
            if not d.run:
                if d.report_dir and Path(d.report_dir).is_dir():
                    plan.reused[name] = d.report_dir
                    plan.skip_note[name] = f"unchanged since {d.sha[:8]}"
                    plan.skip_sha[name] = d.sha
                    print(
                        f"[{name}] skipped (unchanged since {d.sha[:8]}), reusing cached report"
                    )
                    continue
                print(
                    f"[{name}] cache says skip but cached report is gone — running fresh"
                )
        plan.to_run.append(name)
    if second_opinion:
        agy_half.plan(
            plan, selected, force, GATED, partial(decide, repo, base=base, key=key)
        )
    either = list(
        dict.fromkeys([*plan.to_run, *plan.agy_to_run])
    )  # what a backend runs
    for n in either:
        why = None
        if n in AUDIT_REPOS:
            why = auditlib.repo_not_applicable(repo, AUDIT_REPOS[n])
        if why:
            plan.not_applicable[n] = why
    verdicts = {}  # one answer per distinct language list, once per sweep
    for n in either:
        if n in AUDIT_LANGUAGES:
            languages = tuple(AUDIT_LANGUAGES[n])
            if languages not in verdicts:
                verdicts[languages] = auditlib.not_applicable(repo, languages)
            if verdicts[languages]:
                plan.not_applicable[n] = verdicts[languages]
    return plan


def _positive_from_env(name, default="4"):
    """A positive integer from the environment (default 4): a concurrency cap
    or a timeout in seconds. A value that is not one stops the run with exit 2; it is never rounded to a
    default."""
    raw = os.environ.get(name, default)
    try:
        jobs = int(raw)
    except ValueError:
        jobs = 0
    if jobs < 1:
        print(f"{name} must be a positive integer, got {raw!r}", file=sys.stderr)
        sys.exit(2)
    return jobs


def sweep_jobs():
    """`SWEEP_JOBS`: how many audits a sweep runs at once."""
    return _positive_from_env("SWEEP_JOBS")


def agy_limits():
    """`(SWEEP_AGY_JOBS, SWEEP_AGY_TIMEOUT)`, each validated as `SWEEP_JOBS`
    is: the second opinion's pool size (default 1) and print timeout in
    seconds (default 3000)."""
    return (
        _positive_from_env("SWEEP_AGY_JOBS", "1"),
        _positive_from_env("SWEEP_AGY_TIMEOUT", agy_half.PRINT_TIMEOUT_DEFAULT),
    )


def agy_timeout():
    """`SWEEP_AGY_TIMEOUT`: one `agy` run's print timeout in seconds."""
    return _positive_from_env("SWEEP_AGY_TIMEOUT", agy_half.PRINT_TIMEOUT_DEFAULT)


def _write_plan(run, plan):
    """Which audits this sweep starts, for an audit that waits on another's
    output: performance reads crap-audit's suite run, and must not wait
    for one that was never started (#2012)."""
    write_json(
        str(Path(run.root, PLAN_FILE)),
        {"spawned": [n for n in plan.to_run if n not in plan.not_applicable]},
    )


def _execute_agy(repo, plan, run, jobs, timeout, pacer=None):
    """The planned audits on `agy` alone (#2932): `{audit: why it failed}`.
    No smoke test, whose guard is Claude's. The `pacer` (#3199) holds every
    start while the quota is low and reruns an audit a quota stop cut off."""
    _write_plan(run, plan)
    pacer = pacer or agy_quota.QuotaPacer()
    pacer.expect(n for n in plan.to_run if n not in plan.not_applicable)
    gate, backend = agy_half.Gate(pacer), agy_half.backend(timeout)

    def refused(name, refusal):
        # an earlier sweep's manifest must not stand for this one
        clear_manifest(manifest_path_for(run.manifests, name))
        log = Path(run.logs, f"{name}.log")
        log.write_text(f"{refusal}\n", encoding="utf-8")
        report_failure(f"{name}:{backend.name}", refusal, log)
        return refusal

    def attempt(name, not_applicable):
        try:
            return run_one(
                name, repo, run.logs, run.manifests, not_applicable, backend
            )
        except Exception as e:  # that audit's failure; the rest still run
            reason = f"crashed: {type(e).__name__}: {e}"
            log = Path(run.logs, f"{name}.log")
            report_failure(f"{name}:{backend.name}", reason, log)
            return reason

    def one(name):
        not_applicable = plan.not_applicable.get(name)
        if not_applicable:
            return attempt(name, not_applicable)
        if refusal := gate.refusal():
            return refused(name, refusal)
        return agy_half.run_paced(
            pacer,
            name,
            lambda: attempt(name, None),
            agy_half.quota_stop,
            lambda why: refused(name, why),
        )

    if not plan.to_run:
        return {}
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=min(jobs, len(plan.to_run))
    ) as ex:
        results = list(ex.map(one, plan.to_run))
    return {n: why for n, why in zip(plan.to_run, results, strict=True) if why}


def execute(repo, plan, run, jobs, agy=None):
    """Run the planned audits — the only place a sweep spawns a process.

    The first audit runs alone as a smoke test: if the `-p` slash invocation
    is rejected by the model-invocation guard, every audit would fail the
    same way, so the sweep aborts instead of fanning every audit's failure out.
    With `agy` (`agy_limits()`), the plan's `agy_to_run` also runs on `agy`,
    in a pool of its own that starts once the smoke test ends (#2479).
    Returns the names of the audits that failed (#1278) and the `agy`
    outcomes, which never fail a sweep.
    """
    half = (
        agy_half.Half(repo, plan.agy_to_run, plan.not_applicable, run, run_one, *agy)
        if plan.agy_to_run and agy
        else None
    )
    if not plan.to_run:
        return [], half.finish() if half else {}
    _write_plan(run, plan)

    def one(name):
        return run_one(
            name, repo, run.logs, run.manifests, plan.not_applicable.get(name)
        )

    # The smoke audit must spawn `claude`, or it proves nothing about the guard (#1751).
    smoke = next((n for n in plan.to_run if n not in plan.not_applicable), None)
    failed = []
    if smoke is None:
        print("== no smoke test: no planned audit starts claude ==")
    else:
        print(f"== smoke test: {smoke} ==")
        failed = [smoke] if one(smoke) else []
        log_text = Path(run.logs, f"{smoke}.log").read_text(
            encoding="utf-8", errors="replace"
        )
        if re.search(
            r"cannot be used with Skill tool|disable-model-invocation",
            log_text,
            re.IGNORECASE,
        ):
            print(
                f"ABORT: -p slash invocation was rejected by the guard. See {run.logs}/{smoke}.log",
                file=sys.stderr,
            )
            sys.exit(1)
        print(
            "smoke test passed; fanning out the rest\n"
            if not failed
            else f"smoke audit {smoke} failed (not the guard); fanning out the rest anyway\n"
        )
    rest = [n for n in plan.to_run if n != smoke]
    if half:
        half.start()
    if rest:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(jobs, len(rest))
        ) as ex:
            results = list(ex.map(one, rest))
        failed += [n for n, reason in zip(rest, results, strict=True) if reason]
    return failed, half.finish() if half else {}


def _announce(run, repo):
    print(f"run dir: {run.root}")
    print(f"collecting under: {run.collection}")
    print(f"repo: {repo}")
    print()


@dataclasses.dataclass
class SweepResult:
    run: RunDir
    plan: Plan
    failed: list
    agy: dict = dataclasses.field(default_factory=dict)  # second opinion, never failed
    backend: str = CLAUDE
    reasons: dict = dataclasses.field(default_factory=dict)  # agy run: audit -> why


def load_ignore(repo):
    """A sweep's one read of the ignore file."""
    return ignore_match.load(repo, AUDIT_NAMES)


def run_sweep(
    repo,
    out,
    only,
    short,
    force,
    ignore,
    key=None,
    standalone=True,
    stored_name=None,
    sweep_id=None,
    second_opinion=False,
    backend=CLAUDE,
):
    """Plan, execute and collect one sweep. Standalone, it prints its index as
    `index:` and opens it; a `multi` repo prints `repo index:` and opens
    nothing. Returns what happened: the audit record is built from it."""
    repo = _abspath(repo)
    selected = only if only is not None else (SHORT_SET if short else list(AUDIT_NAMES))
    jobs = sweep_jobs()  # before the run dir exists, as mutation_mode does
    agy = agy_limits() if second_opinion else None
    timeout = agy_timeout() if backend == AGY else None
    run = RunDir.create(out)
    _announce(run, repo)
    for error in ignore.errors:
        print(f"{ignore_match.IGNORE_FILE} {error}: drops nothing")
    plan = plan_sweep(
        repo, selected, force, key=key, second_opinion=second_opinion, backend=backend
    )
    reasons, second, pacer = {}, {}, None
    if backend == AGY:
        print("backend: agy")
        pacer = agy_quota.QuotaPacer()
        reasons = _execute_agy(repo, plan, run, jobs, timeout, pacer)
        failed = list(reasons)
    else:
        failed, second = execute(repo, plan, run, jobs, agy)
    index = collect(
        run,
        repo,
        plan,
        key=key,
        index_label="index" if standalone else "repo index",
        failed=failed,
        stored_name=stored_name,
        sweep_id=sweep_id,
        time_seam=only is None and not short,
        matches=ignore.matches,
        agy=second,
        backend=backend,
        reasons=reasons,
        synth_timeout=timeout,
        pacer=pacer,
    )
    if standalone:
        open_index(index)
    return SweepResult(run, plan, failed, second, backend, reasons)


def sweep(repo, out, only, short, force, second_opinion=False, backend=CLAUDE):
    prune_closed_sweeps(RUN_TTL_DAYS)
    ignore = load_ignore(_abspath(repo))
    failed = run_sweep(
        repo,
        out,
        only,
        short,
        force,
        ignore,
        second_opinion=second_opinion,
        backend=backend,
    ).failed
    if failed:
        print(f"FAILED audits: {', '.join(failed)}", file=sys.stderr)
        sys.exit(1)


def rebuild_index(repo, out, backend=CLAUDE):
    """`index --out DIR`: collect over a finished collection, nothing else."""
    repo = _abspath(repo)
    # read first: a bad value stops before anything is rebuilt
    timeout = agy_timeout() if backend == AGY else None
    run = RunDir.create(out)
    _announce(run, repo)
    index = collect(
        run,
        repo,
        Plan(),
        recompute_numbers=False,
        backend=backend,
        synth_timeout=timeout,
    )
    open_index(index)
