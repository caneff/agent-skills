"""The `mutation` mode: the cost estimate, the prepass and the per-module run."""

import concurrent.futures
import json
import os
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_half
import auditlib
import mutation_run
import pagelib
import shellcmd
from audit_run import (
    INCONCLUSIVE_INSTRUCTION,
    INDEX_COMPONENTS,
    NO_OPEN_INSTRUCTION,
    clear_inconclusive,
    clear_manifest,
    collect_from_manifest,
    inconclusive_reason,
    manifest_instruction,
    manifest_path_for,
    mark_backend,
    module_slug,
    mutation_answer_failure,
    record_inconclusive,
    report_failure,
    verdict,
    write_setup_failure_report,
)
from index import open_index, render_mutation_subindex, scan_mutation
from procs import (
    AGY,
    CLAUDE,
    CLAUDE_FLAGS,
    audit_failure,
    claude_env,
    scrubbed_env,
)
from procs import run as _run
from records import _abspath, _record_file, load_record, record_mutation
from sweep import RunDir, _positive_from_env, agy_timeout


def mutation_prepass_prompt(repo, candidates):
    listing = "\n".join(candidates)
    return (
        f"The repository at {repo} has these modules, each with a sibling test:\n{listing}\n\n"
        "Rank them by one test: logic where a wrong result goes unnoticed, so a silently-passing test would be "
        "dangerous. Test fakes and CLI entry files rank last. Print ONLY the module paths from the list above, "
        "most worth mutating first, one per line — no prose, no numbering, no markdown, no path that is not "
        "in the list.\n"
    )


def mutation_jobs():
    """`MUTATION_JOBS`: how many modules run at once."""
    return _positive_from_env("MUTATION_JOBS")


def check_mutation_concurrency():
    """`MUTATION_CONCURRENCY` is read by `mutation-audit/audit.py`; a bad value
    stops the sweep here, before any module starts, as `MUTATION_JOBS` does."""
    _positive_from_env("MUTATION_CONCURRENCY", "2")


def mutation_cost_estimate(n, jobs=1, timeout_s=None, backend=CLAUDE):
    """The line printed before a whole-repo run: the module count and the
    worst case. `audit.py` bounds each of its commands by
    `MUTATION_AUDIT_TIMEOUT` seconds and a mutmut module runs two (`run`, then
    `results`), so a module is at most twice that; `jobs` modules overlap."""
    if timeout_s is None:
        timeout_s = float(os.environ.get("MUTATION_AUDIT_TIMEOUT", "3600"))
    rounds = -(-n // jobs)
    hours = rounds * 2 * timeout_s / 3600
    return (
        f"mutation-all: {n} module{'s' if n != 1 else ''} to mutate, {jobs} at a time; "
        f"up to {hours:g}h worst case (2 x {timeout_s:g}s per module), plus one `{backend}` run per module"
    )


def _prepass_ranker(repo, backend=CLAUDE, timeout=None):
    """The `rank_fn` of `mutation_run.run`: the model prepass's order of the
    candidates, which only breaks ties. A failed prepass is named and gives no
    ranking, so the order is recency alone."""

    def rank(candidates):
        prompt = mutation_prepass_prompt(repo, candidates)
        if backend == AGY:
            text, why = agy_half.ask(prompt, repo, timeout)
        else:
            result = _run(["claude", *CLAUDE_FLAGS, prompt], env=claude_env())
            text = result.stdout
            why = f"exit {result.returncode}" if result.returncode != 0 else None
        ranked = mutation_run.parse_rank(text, candidates)
        if why or not ranked:
            print(
                f"mutation prepass gave no ranking ({why or 'no module named'}); "
                "ordering by recency alone",
                file=sys.stderr,
            )
        return ranked

    return rank


def mutation_mode(repo, modules, out, whole_repo=False, backend=CLAUDE):
    """`whole_repo`: every candidate, no `MUTATION_MAX` cut and no model
    prepass, so the order is the recency order alone."""
    repo = _abspath(repo)
    timeout = agy_timeout() if backend == AGY else None

    use_prepass = not whole_repo and os.environ.get("AUDITS_NO_SYNTH", "0") != "1"
    try:
        planned = mutation_run.run(
            repo,
            load_record(_record_file(repo)),
            modules=modules,
            rank_fn=_prepass_ranker(repo, backend, timeout) if use_prepass else None,
        )
    except Exception as e:  # named below, never an empty target list
        if modules is None:
            print(f"mutation-target probe failed: {e!r}", file=sys.stderr)
            sys.exit(1)
        # The targets are given; only the no-tests count is unknown, and why is kept.
        probe_error = f"no-tests probe failed: {e!r}"
        print(probe_error, file=sys.stderr)
        planned = None
    final_targets = list(modules) if planned is None else planned.targets
    skipped = 0
    if modules is None:
        max_n = (
            len(final_targets)
            if whole_repo
            else int(os.environ.get("MUTATION_MAX", "10"))
        )
        skipped = max(0, len(final_targets) - max_n)
        final_targets = final_targets[:max_n]

    for t in final_targets:
        print(f"mutation-target: {t}")
    if skipped > 0:
        print(f"… {skipped} more modules skipped (raise MUTATION_MAX to include them)")
    jobs = mutation_jobs()
    check_mutation_concurrency()

    run = RunDir.create(out, worktrees=True)
    collection = run.collection
    pagelib.copy_assets(
        collection, components=INDEX_COMPONENTS
    )  # setup-failure pages link ../assets/
    print(f"run dir: {run.root}")
    print(f"collecting under: {collection}\n")

    notest_json = str(Path(collection, "mutation-no-tests.json"))
    # A planning failure is a real "don't know", never a silent zero — the
    # index must render this as could-not-determine, not as a repo with zero
    # testless modules.
    data = (
        {"error": probe_error}
        if planned is None
        else {"no_tests": planned.no_tests, "total": planned.total}
    )
    with Path(notest_json).open("w", encoding="utf-8") as f:
        json.dump(data, f)
    notest_paths = set(data.get("no_tests", []))
    if notest_paths:
        final_targets = [t for t in final_targets if t not in notest_paths]
        print(
            f"no-test modules (0% coverage, reported not mutated): {len(notest_paths)}"
        )

    if whole_repo:
        print(mutation_cost_estimate(len(final_targets), jobs, backend=backend))

    agy = (agy_half.backend(timeout), agy_half.Gate()) if backend == AGY else None
    audit = partial(_guarded_mutation_module, agy=agy) if agy else None
    failed = []
    try:
        if final_targets:
            with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
                results = list(
                    pool.map(
                        lambda m: (audit or _guarded_mutation_module)(repo, m, run),
                        final_targets,
                    )
                )
            failed = [
                m for m, reason in zip(final_targets, results, strict=True) if reason
            ]
    finally:
        for d in [child.name for child in Path(run.worktrees).iterdir()]:
            shellcmd.git(
                [
                    "-C",
                    repo,
                    "worktree",
                    "remove",
                    "--force",
                    str(Path(run.worktrees, d)),
                ],
                ok=range(256),
            )
        shellcmd.git(["-C", repo, "worktree", "prune"], ok=range(256))

    print(f"\ncollection: {collection}")
    # Only the mutation page: `collect` would rebuild the top index and rerun
    # the synthesis pass over a sweep already sitting in `--out`.
    render_mutation_subindex(collection, repo, scan_mutation(collection))
    sub_index = str(Path(collection, "mutation", "index.html"))
    if Path(sub_index).is_file():
        print(f"index: {sub_index}")
        open_index(sub_index)
    if failed:
        print(f"FAILED modules: {', '.join(failed)}", file=sys.stderr)
        sys.exit(1)


_RECORD_LOCK = threading.Lock()
SCRATCH_RUN = str(Path(__file__).resolve().parents[1] / "common" / "scratch_run.py")


def _guarded_mutation_module(repo, module, run, agy=None):
    """One pool task: a crash inside a module is that module's failure, so the
    other modules still run and it is listed under FAILED modules."""
    try:
        return _run_mutation_module(repo, module, run, agy)
    except Exception as e:  # reported by name, never swallowed
        reason = f"crashed: {e!r}"
        print(f"[mutation:{module}] FAILED: {reason}")
        return reason


def _resolve_env(wt, module, log):
    """Make a mutation worktree ready for its module's audit, writing `log`.
    Returns None, else why the env could not be resolved. A JS target needs no
    Python env: Stryker is the skills repo's own, so only the repo's locked
    packages are installed, for its test's imports. Any other target needs a
    Python manifest and `uv sync`."""
    if module.endswith(auditlib.JS_SUFFIXES):
        skip = None
        if not Path(wt, "package-lock.json").is_file():
            skip = "no package-lock.json"
        elif Path(wt, "node_modules").exists():
            skip = "node_modules is already there"
        if skip:
            Path(log).write_text(f"no npm install: {skip}\n", encoding="utf-8")
            return None
        # the primary checkout's node_modules, linked, wherever it can serve
        cmd = [sys.executable, SCRATCH_RUN, "install", wt, "900"]
        name = "npm install"
    elif Path(wt, "uv.lock").is_file() or Path(wt, "pyproject.toml").is_file():
        cmd = ["uv", "sync"]
        name = "uv sync"
    else:
        reason = "no recognized env manifest (uv.lock/pyproject.toml); env resolution heuristic ceiling"
        # report_failure points at the log
        Path(log).write_text(f"{reason}\n", encoding="utf-8")
        return reason
    print(f"[mutation:{module}] resolving env ({name})")
    with Path(log).open("w", encoding="utf-8") as f:
        r = subprocess.run(
            cmd,
            cwd=wt,
            stdout=f,
            stderr=subprocess.STDOUT,
            check=False,
            env=scrubbed_env(),
        )
    return f"{name} failed" if r.returncode != 0 else None


def _audit_on_agy(agy, prompt, wt, log, answered):
    """One module's audit on `agy`, `agy` being `(Backend, Gate)`: the failure
    reason, or None. `answered()` judges the manifest, as for `claude`."""
    backend, gate = agy
    refusal = gate.refusal()
    if refusal:
        Path(log).write_text(f"{refusal}\n", encoding="utf-8")
        return refusal
    prompt = f"{prompt}\n{agy_half.AGY_PROMPT_INSTRUCTION}"
    reason = verdict(backend, log, backend.launch(prompt, wt, log) or answered())
    gate.note(reason)
    return reason


def _run_mutation_module(repo, module, run, agy=None):
    """Audit one module in its own worktree, on `claude` or, with `agy`
    (`(Backend, Gate)`), on `agy`. Returns None on success, else the failure
    reason — a setup failure, a failed run or no manifest, the sweep's
    `run_one` rule; `done` prints only on success."""
    slug = module_slug(module)
    collection = run.collection
    wt = str(Path(run.worktrees, slug))
    log = str(Path(run.logs, f"mutation-{slug}.log"))
    manifest = manifest_path_for(run.manifests, slug)
    Path(manifest).parent.mkdir(parents=True, exist_ok=True)
    clear_manifest(manifest)
    # `--out` accumulates: an earlier run's INCONCLUSIVE must not label this one.
    clear_inconclusive(collection, slug)

    print(f"[mutation:{module}] creating worktree")
    reason = None
    added = False
    try:
        # The one cleanup for this worktree: `scratch_worktree` removes it on
        # every exit, an exception included. mutation_mode keeps an outer
        # sweep of `worktrees/` as the backstop for a crash mid-`add`.
        with shellcmd.scratch_worktree(repo, "HEAD", wt):
            added = True
            reason = _resolve_env(wt, module, log)
            if not reason:
                print(f"[mutation:{module}] running /mutation-audit {module}")
                prompt = (
                    f"/mutation-audit {module}\n{NO_OPEN_INSTRUCTION}"
                    f"{manifest_instruction(manifest)}{INCONCLUSIVE_INSTRUCTION}"
                )

                def answered():
                    return mutation_answer_failure(
                        run.manifests, slug
                    ) or collect_from_manifest(run.manifests, slug, collection, slug)

                if agy:
                    reason = _audit_on_agy(agy, prompt, wt, log, answered)
                else:
                    with Path(log).open("a", encoding="utf-8") as f:
                        r = subprocess.run(
                            ["claude", *CLAUDE_FLAGS, prompt],
                            cwd=wt,
                            stdout=f,
                            stderr=subprocess.STDOUT,
                            check=False,
                            env=claude_env(),
                        )
                    reason = audit_failure(r.returncode, answered)
                if not reason:
                    record_inconclusive(run.manifests, slug, collection)
    except shellcmd.CmdError as e:
        if added:  # the body or the cleanup failed, not the add
            raise
        with Path(log).open("w", encoding="utf-8") as f:
            f.write(f"{e}\n")
        reason = "git worktree add failed"
    if reason:
        report_failure(f"mutation:{module}", reason, log)
        write_setup_failure_report(collection, module, reason)
        if agy:
            mark_backend(collection, slug)
        return reason
    if agy:
        mark_backend(collection, slug)
    why = inconclusive_reason(collection, slug)
    if why is None:
        with _RECORD_LOCK:
            record_mutation(repo, module)
    # An INCONCLUSIVE run measured nothing: not recorded, so the recency order
    # offers it again.
    print(
        f"[mutation:{module}] done"
        + (f" — INCONCLUSIVE: {why}" if why is not None else "")
    )
    return None
