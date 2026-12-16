"""The record of a sweep of a repo's default branch: the record model, and the
worktree sweep that stores it and files the audit record."""

import dataclasses
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_record
import audit_record
import findings_log
import ignore_match
import shellcmd
import sweep_numbers
from audit_run import manifest_failure, read_manifest
from audits_data import AUDIT_NAMES
from index import SYNTHESIS_FILE
from procs import AGY, CLAUDE
from records import _html_files, head_sha, now_iso
from stored_sweeps import (
    RECORD_TITLE_PREFIX,
    file_audit_record,
    label_refusal,
    latest_record_url,
    stored_sweeps_base,
    triage_label,
    write_json,
)
from sweep import load_ignore, run_sweep


@dataclasses.dataclass
class Outcome:
    status: str  # "swept", "failed" or "refused"
    reason: str = ""
    stored: str = ""
    issue_url: str = ""


def log_tail(path):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "(no log)"
    return "\n".join(text.splitlines()[-15:]) or "(empty log)"


def _log_rows(path):
    """A findings log's rows for the audit record: each object, then each
    corrupt line as a string naming its line number, so the record shows it."""
    log = findings_log.read(path)
    return log.rows + [f"line {n}: {text}" for n, text in log.corrupt]


def _report_headings(collection, name):
    d = Path(collection, name)
    htmls = _html_files(d)
    if not htmls:
        return []
    return audit_record.report_headings(
        (d / htmls[0]).open(encoding="utf-8", errors="replace").read()
    )


def record_model(
    result, sweep_id, sha, clean, stored, has_ignore_file, open_record="", earlier=""
):
    """The audit record's inputs from what the sweep left on disk. A failed audit
    gives a failure and no findings; a cached one, its earlier sha."""
    run, plan = result.run, result.plan
    failed = {
        n: f"{result.reasons.get(n) or manifest_failure(run.manifests, n) or 'nonzero exit'}\n{log_tail(str(Path(run.logs, n + '.log')))}"
        for n in result.failed
    }
    findings, no_log, headings, suppressed, unreported = {}, {}, {}, 0, []
    dropped = 0
    for name in (n for n in AUDIT_NAMES if n in plan.to_run and n not in failed):
        manifest = read_manifest(run.manifests, name) or {}
        dropped += ignore_match.dropped_count(run.collection, name)
        log = str(Path(run.collection, name, findings_log.LOG_FILE))
        if Path(log).is_file():
            findings[name] = _log_rows(log)
        else:
            no_log[name] = {
                "count": manifest.get("count"),
                "headline": manifest.get("headline"),
            }
        if name in audit_record.STRUCTURAL:
            headings[name] = _report_headings(run.collection, name)
        if isinstance(manifest.get("suppressed"), int):
            suppressed += manifest["suppressed"]
        elif has_ignore_file:
            unreported.append(name)
    synthesis_path = str(Path(run.collection, SYNTHESIS_FILE))
    synthesis = (
        Path(synthesis_path).read_text(encoding="utf-8")
        if Path(synthesis_path).is_file()
        else ""
    )
    return audit_record.RecordModel(
        sweep_id=sweep_id,
        timestamp=now_iso(),
        sha=sha,
        clean=clean,
        stored_path=stored,
        backend=AGY if result.backend == AGY else "",
        **agy_record.fields(run.collection, result.agy),
        ran=list(plan.to_run),
        skipped=dict(plan.skip_sha),
        failed=failed,
        findings=findings,
        no_log=no_log,
        suppressed=suppressed,
        suppression_unreported=unreported,
        dropped=dropped,
        headings=headings,
        synthesis=synthesis,
        open_record=open_record,
        earlier_record=earlier,
        numbers=_record_numbers(run.collection),
    )


def _record_numbers(collection):
    doc, _ = sweep_numbers.read_numbers(collection)
    return sweep_numbers.rows(doc) if doc else []


def aborted_model(sweep_id, sha, clean, stored, reason, logs, open_record=""):
    """The record of a sweep that stopped before collecting (a guard, a crash):
    a failure, never a clean repo."""
    tails = (
        [
            f"{f}:\n{log_tail(str(Path(logs, f)))}"
            for f in sorted(c.name for c in Path(logs).iterdir())
        ]
        # `Path("")` is `.`: an empty `logs` must stay False, never the cwd.
        if logs and Path(logs).is_dir()
        else []
    )
    return audit_record.RecordModel(
        sweep_id=sweep_id,
        timestamp=now_iso(),
        sha=sha,
        clean=clean,
        stored_path=stored,
        ran=[],
        skipped={},
        failed={"the sweep": "\n\n".join([reason, *tails])},
        findings={},
        no_log={},
        suppressed=0,
        suppression_unreported=[],
        headings={},
        synthesis="",
        open_record=open_record,
    )


SWEEP_STATE_FILE = "sweep-state.json"


def _sweep_origin_default(
    repo,
    slug,
    run_root,
    sweep_id,
    only,
    short,
    force,
    open_record="",
    second_opinion=False,
    *,
    backend,
):
    """Sweep a fresh worktree of `repo`'s default branch (`origin/<default>`, as
    its `origin/HEAD` records it, #2288), store the result, and file the audit
    record. Returns an Outcome."""
    name = slug.split("/", 1)[1]
    try:
        shellcmd.git(["-C", repo, "fetch", "origin"])
    except shellcmd.CmdError as e:
        return Outcome("failed", f"git fetch failed: {e}")
    try:
        default = shellcmd.default_branch(repo)
    except shellcmd.CmdError as e:
        return Outcome("failed", str(e))
    wt = str(Path(run_root, "checkout"))
    Path(run_root).mkdir(parents=True, exist_ok=True)
    added = False
    try:
        with shellcmd.scratch_worktree(repo, default, wt):
            added = True
            return _sweep_checkout(
                repo,
                slug,
                name,
                wt,
                run_root,
                sweep_id,
                only,
                short,
                force,
                open_record,
                second_opinion,
                backend,
            )
    except shellcmd.CmdError as e:
        if added:  # the body or the cleanup failed, not the add
            raise
        return Outcome("failed", f"git worktree add {default} failed: {e}")


def _sweep_checkout(
    repo,
    slug,
    name,
    wt,
    run_root,
    sweep_id,
    only,
    short,
    force,
    open_record,
    second_opinion=False,
    backend=CLAUDE,
):
    """The body of `_sweep_origin_default` once its worktree `wt` exists."""
    label = triage_label(wt)
    refusal = label_refusal(slug, label)  # before any audit starts
    if refusal:
        return Outcome("refused", refusal)
    earlier = latest_record_url(name)  # before this sweep stores its own
    ignore = load_ignore(wt)
    result, failure = None, None
    try:
        result = run_sweep(
            wt,
            str(Path(run_root, "run")),
            only,
            short,
            force,
            ignore,
            key="github:" + slug,
            standalone=False,
            stored_name=name,
            sweep_id=sweep_id,
            second_opinion=second_opinion,
            backend=backend,
        )
    except SystemExit as e:
        if e.code not in (0, None):
            failure = f"sweep stopped before collecting: {e.code if isinstance(e.code, str) else f'exit {e.code}'}"
    stored = str(Path(stored_sweeps_base(), name, sweep_id))
    run = str(Path(run_root, "run"))
    Path(stored).mkdir(parents=True, exist_ok=True)
    for sub in ("collection", "logs"):
        if Path(run, sub).is_dir():
            shutil.copytree(
                str(Path(run, sub)), str(Path(stored, sub)), dirs_exist_ok=True
            )
    sha = head_sha(wt)
    dirty = shellcmd.git(["-C", wt, "status", "--porcelain"]).stdout.splitlines()
    clean = "yes" if not dirty else f"no ({len(dirty)} changed paths)"
    if result is None:
        model = aborted_model(
            sweep_id,
            sha,
            clean,
            stored,
            failure or "sweep stopped before collecting",
            str(Path(stored, "logs")),
            open_record,
        )
        outcome = Outcome("failed", model.failed["the sweep"].splitlines()[0], stored)
    else:
        model = record_model(
            result,
            sweep_id,
            sha,
            clean,
            stored,
            Path(wt, ignore_match.IGNORE_FILE).is_file(),
            open_record,
            earlier,
        )
        write_json(
            str(Path(stored, SWEEP_STATE_FILE)),
            {
                "skip_note": result.plan.skip_note,
                "failed": {n: t.splitlines()[0] for n, t in model.failed.items()},
            },
        )
        outcome = Outcome("failed" if result.failed else "swept", stored=stored)
        if result.failed:
            outcome.reason = (
                f"{len(result.failed)} audit(s) failed: {', '.join(result.failed)}"
            )
            why = dict.fromkeys(result.reasons.values())  # agy run: each once
            if why:
                outcome.reason += f" ({'; '.join(why)})"
    model.match_errors = ignore.errors
    if not audit_record.worth_filing(model):
        return outcome  # stored with no record: `prune_closed_sweeps` drops it after RUN_TTL_DAYS
    meta = {"repo": slug, "checkout": repo}
    url, error = file_audit_record(
        stored,
        f"{RECORD_TITLE_PREFIX}{name} {sweep_id}",
        label,
        audit_record.build(model),
        meta,
    )
    outcome.issue_url = url
    if error:
        outcome.status, outcome.reason = (
            "failed",
            "; ".join(x for x in (outcome.reason, error) if x),
        )
    return outcome
