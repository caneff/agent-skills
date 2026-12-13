#!/usr/bin/env python3
"""The audit sweep driver.

Runs each guarded audit as its own `claude -p "/name"` process (several audit
skills carry `disable-model-invocation`, so only an explicit `-p "/name"`
slash invocation gets past the guard — a subagent fan-out would silently
lose them), collects the report folders under one `collection/` dir, and
builds `index.html`.

A sweep is three steps: plan (ask the staleness cache what still needs a run),
execute (the only step that spawns audits), collect (assemble the collection
and render the index). The `index` mode calls collect alone.

Environment: `SWEEP_JOBS` caps how many audits a sweep runs at once after
the smoke test (a positive integer, default 4; anything else exits 2 before
any audit starts). `MUTATION_JOBS` does the same for the modules of a
`mutation` sweep (default 4); `MUTATION_CONCURRENCY` bounds the workers each
of those modules' Stryker or mutmut starts (default 2, read by
`mutation-audit/audit.py`).
"""

import argparse
import collections
import concurrent.futures
import dataclasses
import datetime as _dt
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_half
import audit_record
import auditlib
import findings_log
import ignore_match
import mutation_run
import pagelib
import shellcmd
import sweep_numbers
import tracker
from audits_data import (
    AUDIT_LANGUAGES,
    AUDIT_NAMES,
    AUDIT_NEEDS_DIR,
    AUDIT_REPOS,
    GATED,
    SHORT_SET,
    SWEEP_SCOPE,
)
from index_page import _INDEX_CSS, IndexModel, build_index
from mutation_run import parse_utc
from procs import CLAUDE_BACKEND, CLAUDE_FLAGS, claude_env, scrubbed_env
from procs import run as _run
from stored_sweeps import (
    MULTI_DIR,
    OWNER,
    RECORD_FILE,
    RECORD_TITLE_PREFIX,
    earlier_record,
    file_audit_record,
    find_stored_sweep,
    label_refusal,
    latest_record_url,
    prune_closed_sweeps,
    record_repo,
    repo_identity,
    repo_sweep_dirs,
    resume_unposted,
    stored_sweeps_base,
    triage_label,
    write_json,
)

DEFAULT_THRESHOLD = 10
PLAN_FILE = "plan.json"  # <run>/plan.json: the audits a sweep starts
DEFAULT_BACKSTOP_DAYS = 30


def should_run(audit, cache_record, git_state):
    """Return (run: bool, reason: str). Pure — no git/filesystem/clock calls.

    audit: {"threshold", "backstop_days", "ground_truth": [prefix]}.
    cache_record: {"last_sha", "age_days"} or None when the audit never ran.
    git_state: {"dirty": bool, "changed_files": [path]} since last_sha.
    """
    if cache_record is None:
        return True, "no cached run"
    if git_state["dirty"]:
        return True, "dirty working tree"

    hit = None
    for f in git_state["changed_files"]:
        for src in audit.get("ground_truth", []):
            if f == src or f.startswith(src.rstrip("/") + "/"):
                hit = f
                break
        if hit:
            break
    if hit:
        return True, f"ground-truth change: {hit}"

    backstop = audit.get("backstop_days", DEFAULT_BACKSTOP_DAYS)
    if cache_record["age_days"] > backstop:
        return (
            True,
            f"last run older than backstop ({cache_record['age_days']:g}d > {backstop}d)",
        )

    threshold = audit.get("threshold", DEFAULT_THRESHOLD)
    changed = len(git_state["changed_files"])
    if changed >= threshold:
        return True, f"{changed} files changed >= threshold {threshold}"

    return (
        False,
        f"unchanged: {changed} files < threshold {threshold}, clean, within backstop",
    )


def cache_base():
    # `expanduser` only when the variable is unset: it raises with no HOME,
    # which a set XDG_CACHE_HOME makes irrelevant.
    xdg = os.environ.get("XDG_CACHE_HOME")
    root = Path(xdg) if xdg is not None else Path("~/.cache").expanduser()
    return str(root / "all-audits")


def _abspath(p):
    """Absolute and normalised, symlinks left as given: `resolve()` would
    follow them and change the path the user passed."""
    return os.path.normpath(Path(p).absolute())


def _probe(check, path):
    """`check(Path(path))` (`Path.exists`, `.is_dir`, `.is_file`), False when
    the path cannot be examined: like `os.path.exists`, an unsearchable
    directory is "not there", where pathlib raises PermissionError."""
    try:
        return check(Path(path))
    except OSError:
        return False


def _html_files(d):
    """The `.html` names directly in directory `d`, sorted; none when `d` is
    not a directory."""
    if not _probe(Path.is_dir, d):
        return []
    return sorted(c.name for c in Path(d).iterdir() if c.name.endswith(".html"))


def repo_key(repo_path):
    digest = hashlib.sha1(repo_path.encode("utf-8")).hexdigest()[:8]
    base = Path(repo_path.rstrip("/")).name or "repo"
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in base)
    return f"{safe}-{digest}"


def load_record(path):
    """An unreadable or corrupt record is "no cached run", never a crash that
    stops the sweep: the audit simply runs."""
    if not _probe(Path.exists, path):
        return {}
    try:
        with Path(path).open(encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def save_record(path, record):
    """Write-then-rename so an interrupted run can never leave a truncated
    record for the next `load_record` to trip over."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = path + ".tmp"
    with Path(tmp).open("w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)
    Path(tmp).replace(path)


def _record_file(repo, base=None):
    return str(Path(base or cache_base(), repo_key(repo) + ".json"))


def git_state(repo, last_sha):
    status = shellcmd.git(["-C", repo, "status", "--porcelain"], ok=range(256))
    # A status that failed proves nothing about cleanliness: force dirty, as for a failed diff below.
    dirty = status.returncode != 0 or bool(status.stdout.strip())
    changed = []
    if last_sha:
        result = shellcmd.git(
            ["-C", repo, "diff", "--name-only", f"{last_sha}..HEAD"], ok=range(256)
        )
        if result.returncode != 0:
            # A SHA `git diff` can't resolve (never a real commit, or pruned)
            # proves nothing about staleness — force dirty so should_run can
            # never read "no diff output" as "unchanged".
            return {"dirty": True, "changed_files": []}
        changed = [ln for ln in result.stdout.splitlines() if ln.strip()]
    return {"dirty": dirty, "changed_files": changed}


def head_sha(repo):
    return shellcmd.git(["-C", repo, "rev-parse", "HEAD"]).stdout.strip()


def now_iso():
    return _dt.datetime.now(_dt.UTC).isoformat()


def age_days(timestamp):
    now = _dt.datetime.now(_dt.UTC)
    return (now - parse_utc(timestamp)).total_seconds() / 86400.0


@dataclasses.dataclass
class CacheDecision:
    run: bool
    reason: str
    sha: str = None
    report_dir: str = None


def decide(
    repo,
    name,
    ground_truth,
    threshold=DEFAULT_THRESHOLD,
    backstop=DEFAULT_BACKSTOP_DAYS,
    base=None,
    key=None,
    backend=None,
):
    """The cache decision as a structured result. `key` names the record when
    `repo` is a throwaway checkout; git still reads `repo`. `backend` names
    the second opinion's (`agy`); Claude's entry is the bare audit name, so a
    record with no backend entries reads as "that backend never ran"."""
    record = load_record(_record_file(key or repo, base))
    entry = record.get(entry_key(name, backend))
    cache_record = None
    if entry and {"last_sha", "timestamp", "report_dir"} <= entry.keys():
        try:
            cache_record = {
                "last_sha": entry["last_sha"],
                "age_days": age_days(entry["timestamp"]),
            }
        except ValueError:
            entry = None
    else:
        entry = None  # a legacy/incomplete entry is "no cached run", never a KeyError
    state = git_state(repo, entry["last_sha"] if entry else None)
    cfg = {
        "ground_truth": ground_truth,
        "threshold": threshold,
        "backstop_days": backstop,
    }
    run, reason = should_run(cfg, cache_record, state)
    if run:
        return CacheDecision(run=True, reason=reason)
    return CacheDecision(
        run=False, reason=reason, sha=entry["last_sha"], report_dir=entry["report_dir"]
    )


def entry_key(name, backend=None):
    """The record key of `name`'s cached run on `backend` (None is Claude)."""
    return f"{backend}/{name}" if backend else name


def update_cache(repo, name, report_dir, base=None, key=None, backend=None):
    path = _record_file(key or repo, base)
    record = load_record(path)
    record[entry_key(name, backend)] = {
        "last_sha": head_sha(repo),
        "timestamp": now_iso(),
        "report_dir": report_dir,
    }
    save_record(path, record)


def record_mutation(repo, module, base=None):
    """Stamp `module` as mutation-run at HEAD now, beside the audit records
    in the same per-repo cache file."""
    path = _record_file(repo, base)
    record = load_record(path)
    mutation_run.stamp(record, module, head_sha(repo), now_iso())
    save_record(path, record)


def replace_dir(src, dest):
    if Path(dest).exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)


def module_slug(module):
    return module.replace("/", "_")


def manifest_instruction(manifest_path):
    return (
        f"\nAfter writing the report, write a manifest to {manifest_path} — a JSON object with "
        '"report_path" (the report\'s absolute path), "count" (how many actionable findings), and "headline" '
        "(the one-line verdict). This is how the sweep finds your report; it does not scan your output."
    )


# The one no-open instruction: the sweep's audits and every per-module
# mutation run carry it, so a driver run opens only its final index.
NO_OPEN_INSTRUCTION = (
    "Do NOT open the report: skip every step the skill has that opens it. You are one "
    "run inside an all-audits driver, and the driver opens only the final index — a page per report "
    "would bury it. Just write the report."
)


HARNESS = Path(__file__).resolve().parent / "harness"

# Pointers, not copies: each rule has one home. Some audits in a sweep read
# no harness doc of their own, so the prompt is how the rule reaches them.
EXISTENCE_RULE_INSTRUCTION = (
    "Being there is no reason to keep something: before you pass over a thing or propose polishing it, "
    f"read and follow § Whether it should exist of {HARNESS / 'AUDIT-RUN.md'}."
)


def audit_prompt(name, repo, manifest_path=None, backend=CLAUDE_BACKEND):
    ignore_file = str(Path(repo, ignore_match.IGNORE_FILE))
    ignore_block = ""
    if Path(ignore_file).is_file():
        ignore_block = (
            "\nThe repo has already reviewed and rejected these findings — do not raise them again, "
            f"except as § New evidence of {HARNESS / 'IGNORE-FILE.md'} allows:\n"
            + Path(ignore_file).read_text(encoding="utf-8")
        )
    override = (
        f"Audit the ENTIRE repository at {repo} — every source file, not a git diff or recent-changes review. "
        "Override any branch-diff or hot-spot default the skill has. Exclude vendored, generated, and dependency "
        "trees (node_modules, .venv, dist, vendor, build output, lockfiles), any .git/ tree, any .scratch/ tree (earlier reports), and any "
        "worktrees/ tree — audit only the project's own tracked source. "
        f"{EXISTENCE_RULE_INSTRUCTION} {NO_OPEN_INSTRUCTION}"
    )
    if name in SWEEP_SCOPE:
        override += " " + SWEEP_SCOPE[name]
    if backend.name == agy_half.AGY_DIR:
        override += " " + agy_half.NO_SUBAGENT_INSTRUCTION
    manifest_block = manifest_instruction(manifest_path) if manifest_path else ""
    if manifest_path and ignore_block:
        manifest_block += (
            ' Also put "suppressed" in the manifest: the number of findings you left out '
            "because the rejected list below already covers them."
        )
    return f"/{name} {repo}\n{override}{manifest_block}{ignore_block}\n"


def mutation_prepass_prompt(repo, candidates):
    listing = "\n".join(candidates)
    return (
        f"The repository at {repo} has these modules, each with a sibling test:\n{listing}\n\n"
        "Rank them by one test: logic where a wrong result goes unnoticed, so a silently-passing test would be "
        "dangerous. Test fakes and CLI entry files rank last. Print ONLY the module paths from the list above, "
        "most worth mutating first, one per line — no prose, no numbering, no markdown, no path that is not "
        "in the list.\n"
    )


# visual-teach components the driver's pages use: callouts, and the table
# wrapper (`vt-table-wrap`) around the index and mutation sub-index tables.
INDEX_COMPONENTS = ("callout", "table")


def write_setup_failure_report(collection_dir, module, reason):
    d = Path(collection_dir, module_slug(module))
    d.mkdir(parents=True, exist_ok=True)
    with (d / "report.html").open("w", encoding="utf-8") as f:
        f.write(
            pagelib.page(
                title="mutation-audit setup failure",
                kicker="Mutation sweep",
                h1="mutation-audit setup failure",
                lede=f"Module: {html.escape(module)}",
                body=f'<div class="vt-callout bad">{html.escape(reason)}</div>\n',
                prefix="../",
            )
        )
    findings_log.write(
        str(d / findings_log.LOG_FILE),
        [{"status": "setup_failure", "module": module, "reason": reason}],
    )


def manifest_path_for(manifests_dir, name):
    return str(Path(manifests_dir, name, "manifest.json"))


def read_manifest(manifests_dir, name):
    """The manifest an audit wrote — {report_path, count, headline} — or
    None when it never wrote one (the driver reads this, never a transcript; a
    missing manifest is a named failure, not a silent skip)."""
    path = manifest_path_for(manifests_dir, name)
    if not Path(path).is_file():
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not data.get("report_path"):
        return None
    return data


def manifest_failure(manifests_dir, name):
    """Why `name`'s manifest does not prove success, or None: "no manifest",
    or a manifest naming a missing report. What success means for an audit,
    shared by `run_one` and `collect_from_manifest`, which mutation mode
    reaches it through."""
    manifest = read_manifest(manifests_dir, name)
    if manifest is None:
        return "no manifest"
    report = manifest["report_path"]
    if not Path(report).is_file():
        return f"manifest names a missing report: {report}"
    return None


def collect_from_manifest(manifests_dir, name, collection_dir, dest_name):
    """Read `name`'s manifest and copy its report dir into
    `collection_dir/dest_name`. Returns None on success, else
    `manifest_failure`'s reason. The one seam both the audit sweep and
    mutation mode use to find a report — never a log-grepping fallback."""
    reason = manifest_failure(manifests_dir, name)
    if reason:
        return reason
    report = read_manifest(manifests_dir, name)["report_path"]
    replace_dir(str(Path(report).parent), str(Path(collection_dir, dest_name)))
    return None


def diagram_check_note(report_path):
    """The sweep index's diagram-check status for one collected report, "" when
    nothing is wrong. `pagelib.check_mermaid` is `pagelib.py check-mermaid`
    in-process, so its answers map one to one: exit 0 and 3 (no blocks) are a
    pass and say nothing, exit 1 names the failed blocks, exit 2 (the check
    could not run) is shown as such, never as a pass. A page that never says
    `vt-mermaid` has no block to render, so no browser is started for it."""
    try:
        with Path(report_path).open(encoding="utf-8", errors="replace") as f:
            if "vt-mermaid" not in f.read():
                return ""
        result = pagelib.check_mermaid(report_path)
    except (
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
    ) as e:  # SubprocessError: a hung renderer's TimeoutExpired
        return f"diagram check could not run: {e}"
    if not result["failed"]:
        return ""
    blocks = ", ".join(f"block {i + 1} of {result['total']}" for i in result["failed"])
    return f"DIAGRAM CHECK FAILED: {blocks}"


INCONCLUSIVE_INSTRUCTION = (
    "\nAlways write findings.jsonl beside the report, empty when no mutant survived. "
    "If `audit.py --run` exited 3 with `INCONCLUSIVE: <why>`, still write the report (one line "
    'naming the module and `<why>`) and the manifest, and add an "inconclusive" key to the '
    "manifest holding that line's `<why>`; write no finding rows."
)


def inconclusive_path(collection_dir, dest_name):
    return str(Path(collection_dir, dest_name, "inconclusive.txt"))


def clear_inconclusive(collection_dir, dest_name):
    path = inconclusive_path(collection_dir, dest_name)
    if Path(path).exists():
        Path(path).unlink()


def mutation_answer_failure(manifests_dir, name):
    """Why a mutation module's manifest is no answer, or None. A module is
    measured (a `findings.jsonl` beside its report, empty for no survivors) or
    INCONCLUSIVE (an `inconclusive` key); a manifest with neither would read
    as a clean module that never ran."""
    reason = manifest_failure(manifests_dir, name)
    if reason:
        return reason
    data = read_manifest(manifests_dir, name)
    if "inconclusive" in data:
        return None
    if not (Path(data["report_path"]).parent / findings_log.LOG_FILE).is_file():
        return "manifest has no `inconclusive` key and the report has no findings.jsonl"
    return None


def record_inconclusive(manifests_dir, name, collection_dir):
    """A manifest carrying `inconclusive` becomes `inconclusive.txt` in the
    module's collected dir, the file the mutation sub-index reads: a module
    that measured nothing is listed as such, never as clean."""
    data = read_manifest(manifests_dir, name)
    if "inconclusive" in data:
        with Path(inconclusive_path(collection_dir, name)).open(
            "w", encoding="utf-8"
        ) as f:
            f.write(str(data["inconclusive"] or "no reason recorded"))


def clear_manifest(manifest):
    """`--out` accumulates: an earlier sweep's manifest would otherwise prove
    this sweep succeeded."""
    if Path(manifest).exists():
        Path(manifest).unlink()


def audit_failure(returncode, manifest_check):
    """Why one audit's `claude` run failed, or None: a nonzero exit, else
    what `manifest_check()` finds wrong with its manifest."""
    return f"exit {returncode}" if returncode != 0 else manifest_check()


def report_failure(label, reason, log_path):
    print(f"[{label}] FAILED: {reason} — see {log_path}")


NOT_APPLICABLE_FILE = "not-applicable.txt"


def write_not_applicable(name, reason, manifest):
    """Write the manifest and one-line report of an audit that does not apply
    here (all-audits/SKILL.md, Not applicable). The manifest carries
    `not_applicable` (why: the language found, or the repo outside the
    audit's `repos`) and no findings log, so no reader takes it
    for an audit that found nothing; `NOT_APPLICABLE_FILE` beside the report
    carries the reason into the collection, where every index reads it."""
    report_dir = Path(manifest).parent / "report"
    report_dir.mkdir(parents=True, exist_ok=True)
    report = report_dir / "report.html"
    with report.open("w", encoding="utf-8") as f:
        f.write(
            pagelib.page(
                title=f"{name}: not applicable",
                kicker=name,
                h1=f"NOT APPLICABLE: {html.escape(reason)}",
                lede=f"{name} does not apply to this repo ({html.escape(reason)}); it did not run.",
                body="",
                prefix="../",
            )
        )  # collected as collection/<name>/report.html, assets one up
    with (report_dir / NOT_APPLICABLE_FILE).open("w", encoding="utf-8") as f:
        f.write(reason)
    with Path(manifest).open("w", encoding="utf-8") as f:
        json.dump(
            {
                "report_path": str(report),
                "count": 0,
                "headline": f"not applicable: {reason}",
                "not_applicable": reason,
            },
            f,
        )


def collected_not_applicable(collection, name):
    """The language `name`'s collected report was ruled not applicable for,
    or None when it ran (or has no report)."""
    path = str(Path(collection, name, NOT_APPLICABLE_FILE))
    if not Path(path).is_file():
        return None
    with Path(path).open(encoding="utf-8") as f:
        return f.read().strip() or "unknown language"


def run_one(
    name, repo, outlogs, manifests_dir, not_applicable=None, backend=CLAUDE_BACKEND
):
    """Run one audit through `backend`. Returns None on success, else the
    failure reason — a nonzero exit, no manifest or a manifest naming a
    missing report; `done` prints only on success. With `not_applicable` (a
    language, from the plan) no child starts."""
    label = name if backend is CLAUDE_BACKEND else f"{name}:{backend.name}"
    print(f"[{label}] starting")
    log_path = str(Path(outlogs, f"{name}.log"))
    manifest = manifest_path_for(manifests_dir, name)
    Path(manifest).parent.mkdir(parents=True, exist_ok=True)
    clear_manifest(manifest)
    if not_applicable:
        write_not_applicable(name, not_applicable, manifest)
        with Path(log_path).open("w", encoding="utf-8") as log:
            log.write(f"not applicable: {not_applicable}\n")
        print(f"[{label}] not applicable: {not_applicable}")
        return None
    Path(log_path).write_text("", encoding="utf-8")
    prompt = audit_prompt(name, repo, manifest, backend)
    reason = backend.launch(prompt, repo, log_path)
    reason = reason or manifest_failure(manifests_dir, name)
    if reason:
        report_failure(label, reason, log_path)
        return reason
    print(f"[{label}] done")
    return None


def inconclusive_reason(collection, base):
    """Why module `base` measured nothing, or None when it was measured."""
    path = inconclusive_path(collection, base)
    if not Path(path).is_file():
        return None
    with Path(path).open(encoding="utf-8") as f:
        return f.read().strip() or "no reason recorded"


def build_mutation_subindex(
    collection, repo, mutation_modules, notest_modules, notest_total, notest_error=None
):
    d = str(Path(collection, "mutation"))
    Path(d).mkdir(parents=True, exist_ok=True)
    out = []
    notest_count = len(notest_modules)
    if notest_error:
        lede = f"No-tests count could not be determined ({html.escape(notest_error)})."
    elif notest_total > 0:
        lede = f"{notest_count} of {notest_total} source modules have no tests."
    else:
        lede = ""
    inconclusive = []
    if mutation_modules:
        out.append(
            '<h2>Modules</h2><div class="vt-table-wrap"><table class="audit-table">\n'
        )
        out.append(
            "<thead><tr><th>Module</th><th>Killed/total</th><th>Weak-assertion</th><th>No-coverage</th><th>Report</th></tr></thead><tbody>\n"
        )
        for base in mutation_modules:
            tally_row, corrupt = _mutation_tally(collection, base)
            why = inconclusive_reason(collection, base)
            if why is not None:
                inconclusive.append(base)
                tally = f"INCONCLUSIVE: {html.escape(why)}"
                weak = nocov = "—"
            elif corrupt:
                tally = (
                    f"CORRUPT: findings.jsonl line {corrupt[0][0]} is not a JSON object"
                )
                weak = nocov = "—"
            elif tally_row:
                k, t, s, n = tally_row
                tally, weak, nocov = f"{k}/{t}", str(s), str(n)
            else:
                tally = weak = nocov = "—"
            report = str(Path(collection, base, "report.html"))
            link = (
                f'<a href="../{base}/report.html">open report</a>'
                if Path(report).is_file()
                else '<span style="color:var(--vt-muted)">no report</span>'
            )
            out.append(
                f"<tr><td>{base}</td><td>{tally}</td><td>{weak}</td><td>{nocov}</td><td>{link}</td></tr>\n"
            )
        out.append("</tbody></table></div>\n")
    if inconclusive:
        lede = (
            f"{len(inconclusive)} of {len(mutation_modules)} modules INCONCLUSIVE: not measured, not counted as killed or clean. "
            + lede
        )
    if notest_count > 0:
        out.append("<h2>No tests</h2>\n")
        out.append(
            f'<div class="vt-callout warn">These {notest_count} worthy source modules have no test at all — '
            "0% mutation coverage, the worst case. No mutant can be caught here until a test exists.</div>\n"
        )
        out.append('<div class="vt-table-wrap"><table class="audit-table">\n')
        out.append(
            "<thead><tr><th>Module</th><th>Mutation coverage</th></tr></thead><tbody>\n"
        )
        out.extend(
            f"<tr><td>{m}</td><td>0% — no tests</td></tr>\n" for m in notest_modules
        )
        out.append("</tbody></table></div>\n")
    with Path(d, "index.html").open("w", encoding="utf-8") as f:
        f.write(
            pagelib.page(
                title="Mutation sub-index",
                kicker="Mutation sweep",
                h1=f'{html.escape(repo)} <span style="color:var(--vt-muted)">· {len(mutation_modules)} mutation modules</span>',
                lede=lede,
                body="".join(out),
                prefix="../",
                extra_css=_INDEX_CSS,
            )
        )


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
                child.name.startswith(("run-", "multi-", "scheduled-"))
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
    agy_reused: dict = dataclasses.field(default_factory=dict)  # {audit: (dir, sha)} (#2480)
    reused: dict = dataclasses.field(default_factory=dict)
    skip_note: dict = dataclasses.field(default_factory=dict)
    skip_sha: dict = dataclasses.field(default_factory=dict)
    not_applicable: dict = dataclasses.field(
        default_factory=dict
    )  # {audit: language} (#1751)


def plan_sweep(repo, selected, force, base=None, key=None, second_opinion=False):
    """Ask the staleness cache which of `selected` still needs a run, and
    which of those list languages (`audits_data`) the repo holds none of, or
    need a folder or a repo name it lacks."""
    base = base or cache_base()
    plan = Plan()
    for name in selected:
        if name in GATED and not force:
            d = decide(repo, name, GATED[name], base=base, key=key)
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
        for name in selected:
            if name in GATED and not force:
                d = decide(
                    repo, name, GATED[name], base=base, key=key, backend=agy_half.AGY_DIR
                )
                if not d.run and d.report_dir and Path(d.report_dir).is_dir():
                    plan.agy_reused[name] = (d.report_dir, d.sha)
                    print(
                        f"[{name}:agy] skipped (unchanged since {d.sha[:8]}), reusing cached report"
                    )
                    continue
            plan.agy_to_run.append(name)
    either = list(
        dict.fromkeys([*plan.to_run, *plan.agy_to_run])
    )  # what a backend runs
    for n in either:
        why = None
        if n in AUDIT_REPOS:
            why = auditlib.repo_not_applicable(repo, AUDIT_REPOS[n])
        if not why and n in AUDIT_NEEDS_DIR:
            why = auditlib.dir_not_applicable(repo, AUDIT_NEEDS_DIR[n])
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


def _jobs_from_env(name, default="4"):
    """A positive-integer concurrency cap from the environment (default 4). A
    value that is not one stops the run with exit 2; it is never rounded to a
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
    return _jobs_from_env("SWEEP_JOBS")


def agy_limits():
    """`(SWEEP_AGY_JOBS, SWEEP_AGY_TIMEOUT)`, each validated as `SWEEP_JOBS`
    is: the second opinion's pool size (default 1) and print timeout in
    seconds (default 3000)."""
    return (
        _jobs_from_env("SWEEP_AGY_JOBS", "1"),
        _jobs_from_env("SWEEP_AGY_TIMEOUT", agy_half.PRINT_TIMEOUT_DEFAULT),
    )


def execute(repo, plan, run, jobs, agy=None):
    """Run the planned audits — the only place a sweep spawns a process.

    The first audit runs alone as a smoke test: if the `-p` slash invocation
    is rejected by the model-invocation guard, every audit would fail the
    same way, so the sweep aborts instead of fanning every audit's failure out.
    With `agy` (`agy_limits()`), the plan's `agy_to_run` also runs on `agy`,
    in a pool of its own that starts once the smoke test has passed (#2479).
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
    # Which audits this sweep starts, for an audit that waits on another's
    # output: performance reads crap-audit's suite run, and must not wait
    # for one that was never started (#2012).
    write_json(
        str(Path(run.root, PLAN_FILE)),
        {"spawned": [n for n in plan.to_run if n not in plan.not_applicable]},
    )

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


MutationScan = collections.namedtuple(
    "MutationScan",
    "modules survivors_sum inconclusive corrupt notest_modules notest_total notest_error",
)


def scan_mutation(collection):
    """What mutation mode left in a collection: its module dirs, their tally and
    the no-tests probe's answer. `collect` and `mutation_mode` both read it."""
    mutation_modules = []
    for entry in sorted(c.name for c in Path(collection).iterdir()):
        d = str(Path(collection, entry))
        if not Path(d).is_dir() or entry in AUDIT_NAMES or entry == agy_half.AGY_DIR:
            continue
        if (
            Path(d, findings_log.LOG_FILE).is_file()
            or Path(inconclusive_path(collection, entry)).is_file()
        ):
            mutation_modules.append(entry)

    survivors_sum, corrupt = 0, 0
    inconclusive = sum(
        1 for b in mutation_modules if inconclusive_reason(collection, b) is not None
    )
    for base_name in mutation_modules:
        if inconclusive_reason(collection, base_name) is not None:
            continue
        tally, bad_lines = _mutation_tally(collection, base_name)
        if (
            bad_lines
        ):  # the sub-index shows it CORRUPT: not measured, its survivors not counted
            corrupt += 1
        elif tally:
            _, _, s, n = tally
            survivors_sum += s + n

    notest_modules, notest_total, notest_error = [], 0, None
    notest_json = str(Path(collection, "mutation-no-tests.json"))
    if Path(notest_json).exists():
        try:
            d = json.loads(Path(notest_json).read_text(encoding="utf-8"))
            if "error" in d:
                notest_error = d["error"]
            else:
                notest_total = int(d.get("total", 0))
                notest_modules = d.get("no_tests", [])
        except (json.JSONDecodeError, OSError):
            notest_error = "no-tests probe wrote unparseable output"
    return MutationScan(
        mutation_modules,
        survivors_sum,
        inconclusive,
        corrupt,
        notest_modules,
        notest_total,
        notest_error,
    )


def render_mutation_subindex(collection, repo, mut):
    if mut.modules or mut.notest_modules or mut.notest_error:
        build_mutation_subindex(
            collection,
            repo,
            mut.modules,
            mut.notest_modules,
            mut.notest_total,
            mut.notest_error,
        )


SYNTHESIS_FILE = "synthesis.txt"


def report_links(collection):
    """{audit: its report's path relative to `collection`, or ""}: the first
    `.html` in each audit's folder."""
    links = {}
    for name in AUDIT_NAMES:
        htmls = _html_files(Path(collection, name))
        links[name] = f"{name}/{htmls[0]}" if htmls else ""
    return links


def drop_ignored(matches, collection, names):
    """Apply the ignore file's `matches` to the findings logs of `names`."""
    for name in names:
        count = ignore_match.apply(collection, name, matches)
        if count:
            log = Path(collection, name, ignore_match.DROPPED_FILE)
            print(f"[{name}] dropped {count} finding(s) by match line: {log}")


def collect(
    run,
    repo,
    plan,
    base=None,
    key=None,
    reuse_synthesis=False,
    index_label="index",
    failed=(),
    stored_name=None,
    sweep_id=None,
    recompute_numbers=True,
    time_seam=False,
    matches=(),
    agy=None,
):
    """Assemble the collection from what is on disk and render the index.

    Reports arrive two ways — through the manifest each audit that ran wrote,
    or copied from the cache for a skipped one — and this is the only step
    that reads either. Returns the index path. The `index` mode calls it directly
    over an existing collection, which is why it never touches the run
    branch: an empty `Plan` collects a finished folder just as well.

    The sweep's numbers (#2081) are gathered here, from the checkout `repo`,
    the collection and the manifests, unless `recompute_numbers` is False
    (`index`, `load`): then the collection's own `sweep-numbers.json` is
    shown as it was. The full seam is timed only with `time_seam`, a default
    full sweep. `failed` is the audits that failed; `stored_name` and
    `sweep_id` name the repo's stored sweeps the change is read against, none
    for a standalone sweep.
    """
    base = base or cache_base()
    collection = run.collection
    for name, cached in plan.reused.items():
        replace_dir(cached, str(Path(collection, name)))

    stable = str(Path(base, repo_key(key or repo), "reports"))
    manifest_note = {}
    for name in plan.to_run:
        reason = collect_from_manifest(run.manifests, name, collection, name)
        if reason == "no manifest":
            manifest_note[name] = f"no manifest — see {Path(run.logs, name + '.log')}"
            continue
        if reason:
            manifest_note[name] = reason
            continue
        if collected_not_applicable(collection, name):  # never cached as a clean result
            continue
        if name in GATED:
            Path(stable).mkdir(parents=True, exist_ok=True)
            replace_dir(str(Path(collection, name)), str(Path(stable, name)))
            update_cache(repo, name, str(Path(stable, name)), base=base, key=key)

    # Read from the collection, not the plan, so `index --out` and `load` show it too.
    na_note = {
        n: f"NOT APPLICABLE: {lang}"
        for n in AUDIT_NAMES
        if (lang := collected_not_applicable(collection, n))
    }
    report_link = report_links(collection)
    mut = scan_mutation(collection)
    second = (
        agy_half.collect(
            run.manifests, collection, agy or {}, collect_from_manifest, plan.agy_reused
        )
        if agy or plan.agy_reused or plan.agy_to_run
        else None
    )
    if agy:  # a gated audit's agy run that finished is cached on its own
        agy_stable = Path(stable, agy_half.AGY_DIR)
        for name, outcome in agy.items():
            if name in GATED and outcome["status"] == "done":
                agy_stable.mkdir(parents=True, exist_ok=True)
                replace_dir(str(Path(collection, agy_half.AGY_DIR, name)), str(agy_stable / name))
                update_cache(
                    repo, name, str(agy_stable / name), base=base, key=key, backend=agy_half.AGY_DIR
                )

    diagram_note = {
        n: note
        for n in AUDIT_NAMES
        if report_link[n]
        and (note := diagram_check_note(str(Path(collection, report_link[n]))))
    }

    report_files = [
        str(Path(collection, report_link[n])) for n in AUDIT_NAMES if report_link[n]
    ]
    synthesis = ""
    synthesis_path = str(Path(collection, SYNTHESIS_FILE))
    if reuse_synthesis:  # `load`: the stored synthesis as it was, no new `claude` call
        if Path(synthesis_path).is_file():
            synthesis = Path(synthesis_path).read_text(encoding="utf-8")
    elif os.environ.get("AUDITS_NO_SYNTH", "0") != "1" and report_files:
        print("== synthesis pass ==")
        prompt = (
            f"Read these {len(report_files)} audit report HTML files and write a 2-3 sentence synthesis of "
            "the repo's overall state for the lede of an index page. Plain prose only — no preamble, no "
            f"markdown, no headings, no lists. Files: {' '.join(report_files)}"
        )
        result = _run(["claude", *CLAUDE_FLAGS, prompt], env=claude_env())
        synthesis = result.stdout.strip()
        if synthesis:  # the audit record carries it as-is
            with Path(synthesis_path).open("w", encoding="utf-8") as f:
                f.write(synthesis)

    # After the gated reports are cached, so the cache stays unfiltered and a
    # deleted entry brings its rows back; before the numbers, so a dropped row
    # reaches no part of the record. `index` and `load` pass no matches: their
    # collection was filtered when it was swept.
    drop_ignored(matches, collection, [*plan.to_run, *plan.reused])

    numbers = sweep_numbers_of(
        run,
        repo,
        collection,
        plan,
        set(manifest_note) | set(failed),
        stored_name,
        sweep_id,
        recompute_numbers,
        time_seam,
    )

    pagelib.copy_assets(collection, components=INDEX_COMPONENTS)
    if any(link for link, _ in (second or {}).values()):
        # an agy report links `../assets/`, one folder further down
        pagelib.copy_assets(
            str(Path(collection, agy_half.AGY_DIR)), components=INDEX_COMPONENTS
        )

    build_index(
        IndexModel(
            collection=collection,
            repo=repo,
            report_link=report_link,
            skip_note={**plan.skip_note, **na_note, **manifest_note},
            synthesis=synthesis,
            diagram_note=diagram_note,
            mutation_modules=mut.modules,
            mutation_survivors_sum=mut.survivors_sum,
            mutation_inconclusive=mut.inconclusive,
            mutation_corrupt=mut.corrupt,
            notest_count=len(mut.notest_modules),
            notest_error=mut.notest_error,
            numbers=sweep_numbers.rows(numbers) if numbers else [],
            second_opinion=second,
        )
    )
    render_mutation_subindex(collection, repo, mut)

    index_path = str(Path(collection, "index.html"))
    print()
    print(f"{index_label}: {index_path}")
    print(f"logs: {run.logs}")
    return index_path


def sweep_numbers_of(
    run,
    checkout,
    collection,
    plan,
    not_ran,
    stored_name,
    sweep_id,
    recompute,
    time_seam,
):
    """The sweep-numbers document (#2081), written into `collection`; None
    when `recompute` is off and the collection holds none (a sweep from
    before they were recorded)."""
    if not recompute:
        doc, _ = sweep_numbers.read_numbers(collection)
        return doc
    ran = {n for n in plan.to_run if n not in not_ran}
    doc = sweep_numbers.document(
        sweep_numbers.gather(checkout, collection, run.manifests, ran, time_seam),
        stored_name,
        sweep_id,
    )
    sweep_numbers.write(collection, doc)
    return doc


def open_index(index_path):
    if os.environ.get("AUDITS_NO_OPEN", "0") == "1":
        return
    try:
        pagelib.open_report(index_path)
    except RuntimeError as e:  # the sweep is done; an unopened page is not its failure
        print(e, file=sys.stderr)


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
):
    """Plan, execute and collect one sweep. Standalone, it prints its index as
    `index:` and opens it; one repo of a `multi` pass prints `repo index:`
    and opens nothing, since the pass's own page is its `index:`. Returns
    what happened: the audit record is built from it."""
    repo = _abspath(repo)
    selected = only if only is not None else (SHORT_SET if short else list(AUDIT_NAMES))
    jobs = sweep_jobs()  # before the run dir exists, as mutation_mode does
    agy = agy_limits() if second_opinion else None
    run = RunDir.create(out)
    _announce(run, repo)
    for error in ignore.errors:
        print(f"{ignore_match.IGNORE_FILE} {error}: drops nothing")
    plan = plan_sweep(repo, selected, force, key=key, second_opinion=second_opinion)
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
    )
    if standalone:
        open_index(index)
    return SweepResult(run, plan, failed, second)


def sweep(repo, out, only, short, force, second_opinion=False):
    prune_closed_sweeps(RUN_TTL_DAYS)
    ignore = load_ignore(_abspath(repo))
    failed = run_sweep(
        repo, out, only, short, force, ignore, second_opinion=second_opinion
    ).failed
    if failed:
        print(f"FAILED audits: {', '.join(failed)}", file=sys.stderr)
        sys.exit(1)


def rebuild_index(repo, out):
    """`index --out DIR`: collect over a finished collection, nothing else."""
    repo = _abspath(repo)
    run = RunDir.create(out)
    _announce(run, repo)
    open_index(collect(run, repo, Plan(), recompute_numbers=False))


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


def _mutation_tally(collection, module):
    """(tally, corrupt) for a mutation module's log: `findings_log.tally` of
    its rows, or None, and its corrupt lines. No log is no tally and no corrupt."""
    path = str(Path(collection, module, findings_log.LOG_FILE))
    if not Path(path).is_file():
        return None, []
    log = findings_log.read(path)
    return findings_log.tally(log.rows), log.corrupt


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
    """What the sweep left on disk, as the audit record's inputs. An audit that
    failed contributes a failure and no findings; one reused from the cache
    contributes its earlier sha and no findings."""
    run, plan = result.run, result.plan
    failed = {
        n: f"{manifest_failure(run.manifests, n) or 'nonzero exit'}\n{log_tail(str(Path(run.logs, n + '.log')))}"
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


@dataclasses.dataclass
class RepoRow:
    """One repo of a `multi` pass: what its summary line and its row on the
    multi-repo index both say (#1721). `status` is one of `REPO_STATUSES`."""

    label: str
    status: str
    reason: str = ""
    stored: str = ""
    issue_url: str = ""

    def summary_line(self):
        if self.status == "swept":
            return f"{self.label}: swept -> {self.stored}" + (
                f"; audit record: {self.issue_url}"
                if self.issue_url
                else "; no audit record (no findings, no failures)"
            )
        link = (
            f"; audit record: {self.issue_url}"
            if self.status == "failed" and self.issue_url
            else ""
        )
        return f"{self.label}: {self.status} ({self.reason}){link}"


NOT_YET_RUN = "not yet run"
REPO_STATUSES = ("swept", "failed", "refused", "triage pending", "skipped", NOT_YET_RUN)


def _path_label(repo):
    return Path(repo.rstrip("/")).name or repo


def _multi_one(repo, base, sweep_id, only, short, force, seen, second_opinion=False):
    """One repo of a multi-repo sweep: (its RepoRow, whether it failed)."""
    slug, refusal = repo_identity(repo)
    label = slug.split("/", 1)[1] if slug else _path_label(repo)
    if refusal:
        return RepoRow(label, "refused", refusal), False
    if (
        label == MULTI_DIR
    ):  # its stored sweeps would land in the multi-repo index folder
        return RepoRow(
            label,
            "refused",
            f"a repo named `{MULTI_DIR}` collides with the multi-repo index folder",
        ), False
    if slug in seen:
        return RepoRow(
            label, "skipped", f"{repo} is {slug} again, already swept from {seen[slug]}"
        ), False
    seen[slug] = repo
    why = resume_unposted(label)
    if why:
        return RepoRow(label, "failed", why), True
    open_record, why = earlier_record(label)
    if why:
        return RepoRow(label, "refused", why), False
    if open_record and not force:
        return RepoRow(
            label, "triage pending", open_record, issue_url=open_record
        ), False
    o = _sweep_origin_default(
        repo,
        slug,
        str(Path(base, repo_key(repo))),
        sweep_id,
        only,
        short,
        force,
        open_record,
        second_opinion,
    )
    if o.status == "refused":
        return RepoRow(label, "refused", o.reason), False
    return RepoRow(
        label, o.status, o.reason, o.stored, o.issue_url
    ), o.status == "failed"


def multi_mode(repos, out, only, short, force, second_opinion=False):
    """Sweep each repo in turn (never overlapping); one summary line per repo.
    Exits 1 if any repo failed; a refused repo is reported, not a failure. A
    repo that crashes is that repo's failure, and the rest still run. The
    multi-repo index is rewritten after each repo and opened once, at the end."""
    sweep_jobs()  # a bad SWEEP_JOBS stops the run before any repo is touched
    if second_opinion:
        agy_limits()
    prune_closed_sweeps(RUN_TTL_DAYS)
    sweep_id = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = _abspath(out) if out else str(Path(cache_base(), "multi-" + sweep_id))
    paths = [_abspath(p) for p in repos]
    rows = [RepoRow(_path_label(p), NOT_YET_RUN) for p in paths]
    page, failed = _write_page_or_say(sweep_id, rows), False
    if page:
        print(f"multi-repo index (rewritten as each repo finishes): {page}")
    page_ok, seen = bool(page), {}
    for i, repo in enumerate(paths):
        try:
            rows[i], bad = _multi_one(
                repo, base, sweep_id, only, short, force, seen, second_opinion
            )
        except Exception as e:  # reported by name, never swallowed
            rows[i], bad = RepoRow(_path_label(repo), "failed", f"crashed: {e!r}"), True
        failed = failed or bad
        page = _write_page_or_say(sweep_id, rows)
        page_ok = page_ok and bool(page)
    print("\n== multi-repo summary ==")
    print("\n".join(row.summary_line() for row in rows))
    if page:
        print(f"index: {page}")
        open_index(page)
    if failed or not page_ok:
        sys.exit(1)


def _write_page_or_say(sweep_id, rows):
    """The page's path, or None after naming on stderr why it was not written:
    a page that fails never stops the sweeps it reports on, and the pass exits
    1 for it."""
    try:
        return write_multi_page(sweep_id, rows)
    except (OSError, MultiIndexError) as e:
        print(f"multi-repo index not written: {e}", file=sys.stderr)
        return None


# --- the multi-repo index (#1721) --------------------------------------------

MULTI_STATE_FILE = "state.json"
SWEEP_ID = re.compile(r"\d{8}-\d{6}")


class MultiIndexError(Exception):
    """The multi-repo index cannot be rendered truthfully; the message says why."""


def read_json(path):
    """(data, None), or (None, why) for a file that cannot be read or is not
    JSON. Never `{}` for a broken file, which would read as a clean one."""
    try:
        with Path(path).open(encoding="utf-8") as f:
            return json.load(f), None
    except (OSError, ValueError) as e:
        return None, f"{path} unreadable ({e})"


def multi_page_dir(sweep_id):
    return str(Path(stored_sweeps_base(), MULTI_DIR, sweep_id))


def write_multi_page(sweep_id, rows):
    """Record the pass's rows in its `state.json`, then render the page from
    it: the live pass and `multi-index` render through the same read."""
    save_record(
        str(Path(multi_page_dir(sweep_id), MULTI_STATE_FILE)),
        {"sweep_id": sweep_id, "repos": [dataclasses.asdict(r) for r in rows]},
    )
    return render_multi_page(sweep_id)


def state_rows(state_path):
    """The rows a pass recorded; raises MultiIndexError for a file that is
    unreadable or does not hold repo rows."""
    data, why = read_json(state_path)
    if why:
        raise MultiIndexError(why)
    try:
        return [RepoRow(**r) for r in data["repos"]]
    except (KeyError, TypeError) as e:
        raise MultiIndexError(
            f"{state_path} unreadable (not a list of repo rows: {e!r})"
        ) from e


def sweep_marks(stored):
    """(failed, skip_note, why) from a stored sweep's sweep-state.json; `why`
    names a file missing or unreadable, whose marks are then unknown."""
    path = str(Path(stored, SWEEP_STATE_FILE))
    if not Path(path).is_file():
        return {}, {}, "sweep stopped before collecting"
    data, why = read_json(path)
    if why or not isinstance(data, dict):
        return {}, {}, f"{SWEEP_STATE_FILE} unreadable"
    return data.get("failed") or {}, data.get("skip_note") or {}, None


def stored_record(stored):
    """(issue url or "", why the record is incomplete or None) for a stored
    sweep: never filed although its text was written, missing comments, or
    an unreadable record file."""
    path = str(Path(stored, RECORD_FILE))
    if not Path(path).is_file():
        return "", (
            "audit record not filed"
            if Path(stored, "audit-record-0.md").is_file()
            else None
        )
    rec, why = read_json(path)
    if why or not isinstance(rec, dict):
        return "", f"{RECORD_FILE} unreadable"
    url = str(rec.get("url", ""))
    unposted = rec.get("unposted") or []
    return url, (
        f"audit record {url} misses comments {', '.join(map(str, unposted))}"
        if unposted
        else None
    )


def rows_from_stored_sweeps(sweep_id):
    """The rows a sweep id's stored sweeps alone can give, for a pass that
    wrote no `state.json` (started before #1721): swept, or failed with every
    problem its files show, sorted by name. Refused, skipped and
    triage-pending repos left nothing."""
    rows = []
    for stored in repo_sweep_dirs(sweep_id=sweep_id):
        failed, _, marks_why = sweep_marks(stored)
        url, record_why = stored_record(stored)
        audits_why = (
            f"{len(failed)} audit(s) failed: {', '.join(failed)}" if failed else None
        )
        problems = [p for p in (marks_why, audits_why, record_why) if p]
        rows.append(
            RepoRow(
                Path(stored).parent.name,
                "failed" if problems else "swept",
                "; ".join(problems),
                stored,
                url,
            )
        )
    return rows


def _link(href, text):
    return f'<a href="{html.escape(href)}">{html.escape(text)}</a>'


_MUTED = '<span style="color:var(--vt-muted)">{}</span>'


def _row_reports(stored, page_dir):
    """The reports cell: a link per audit report, each failed or unchanged
    audit marked with the note its stored sweep recorded."""
    collection = str(Path(stored, "collection"))
    failed, skipped, why = sweep_marks(stored)
    links = report_links(collection)
    items = []
    for name in AUDIT_NAMES:
        if not (links[name] or name in failed or name in skipped):
            continue
        item = (
            _link(os.path.relpath(str(Path(collection, links[name])), page_dir), name)
            if links[name]
            else html.escape(name)
        )
        if name in failed:
            item += f' <strong class="mark-failed">FAILED: {html.escape(str(failed[name]))}</strong>'
        if name in skipped:
            item += (
                f' <em class="mark-unchanged">{html.escape(str(skipped[name]))}</em>'
            )
        items.append(f"<li>{item}</li>")
    note = (
        f"<p>{_MUTED.format('marks unknown: ' + html.escape(why))}</p>" if why else ""
    )
    return note + (
        f"<ul>{''.join(items)}</ul>" if items else _MUTED.format("no reports")
    )


def _multi_row(row, page_dir):
    status = html.escape(row.status) + (
        f" ({html.escape(row.reason)})" if row.reason else ""
    )
    index = str(Path(row.stored, "collection", "index.html")) if row.stored else ""
    sweep = (
        _link(os.path.relpath(index, page_dir), "sweep index")
        if index and Path(index).is_file()
        else _MUTED.format("no stored sweep")
    )
    record = (
        _link(row.issue_url, row.issue_url)
        if row.issue_url
        else _MUTED.format("no audit record")
    )
    reports = (
        _row_reports(row.stored, page_dir) if index and Path(index).is_file() else ""
    )
    return (
        f'<tr data-repo="{html.escape(row.label)}" data-status="{html.escape(row.status)}">'
        f"<td>{html.escape(row.label)}</td><td>{status}</td><td>{sweep}</td><td>{record}</td>"
        f"<td>{reports}</td></tr>\n"
    )


def render_multi_page(sweep_id):
    """Write the pass's `index.html` from its `state.json`, or from its stored
    sweeps when it has none, and return the page's path. Raises
    MultiIndexError for an unreadable `state.json`, or when neither exists.
    Reads only the disk, so the same state renders the same bytes."""
    page_dir = multi_page_dir(sweep_id)
    state_path = str(Path(page_dir, MULTI_STATE_FILE))
    note = ""
    if Path(state_path).is_file():
        rows = state_rows(state_path)
    else:
        rows = rows_from_stored_sweeps(sweep_id)
        if not rows:
            raise MultiIndexError(
                f"no state at {state_path} and no stored sweep at "
                f"{Path(stored_sweeps_base(), '*', sweep_id)}"
            )
        note = (
            '<div class="vt-callout warn">This pass recorded no state.json, so these rows come from its '
            "stored sweeps alone: a repo it refused, skipped or found triage pending is not listed, "
            "and the order is by name, not the order given.</div>\n"
        )
    counts = collections.Counter(r.status for r in rows)
    lede = ", ".join(f"{counts[s]} {s}" for s in REPO_STATUSES if counts[s])
    body = [
        note,
        '<h2>Repos</h2><div class="vt-table-wrap"><table class="audit-table">\n',
        "<thead><tr><th>Repo</th><th>Status</th><th>Sweep</th><th>Audit record</th><th>Reports</th></tr>"
        "</thead><tbody>\n",
        *(_multi_row(r, page_dir) for r in rows),
        "</tbody></table></div>\n",
    ]
    Path(page_dir).mkdir(parents=True, exist_ok=True)
    pagelib.copy_assets(page_dir, components=INDEX_COMPONENTS)
    path = str(Path(page_dir, "index.html"))
    with Path(path).open("w", encoding="utf-8") as f:
        f.write(
            pagelib.page(
                title=f"All-audits multi-repo index {sweep_id}",
                kicker="All-audits multi-repo sweep",
                h1=f'{html.escape(sweep_id)} <span style="color:var(--vt-muted)">· {len(rows)} repos</span>',
                lede=html.escape(lede),
                body="".join(body),
                extra_css=_INDEX_CSS,
            )
        )
    return path


def multi_index_mode(sweep_id):
    """`multi-index SWEEP_ID`: rebuild the pass's page from its `state.json`
    or stored sweeps; no `claude` runs. Prints `index:`; exits 1 naming the
    file or paths at fault when it cannot."""
    if not SWEEP_ID.fullmatch(sweep_id):
        sys.exit(
            f"all-audits multi-index: {sweep_id!r} is not a sweep id (YYYYMMDD-HHMMSS)"
        )
    try:
        page = render_multi_page(sweep_id)
    except MultiIndexError as e:
        sys.exit(f"all-audits multi-index: {e}")
    print(f"index: {page}")
    open_index(page)


def load_mode(issue, repo_name):
    """`load ISSUE [REPO]`: rebuild the stored sweep's index so it can be
    triaged, with the failed and unchanged audits' notes it was swept with and
    its stored synthesis; no `claude` runs. Prints `stored:`, `checkout:` and
    `index:`; exits 1 naming the issue and the path when the sweep or its
    collection is missing."""
    found, why = find_stored_sweep(
        issue, Path((repo_name or "").rstrip("/")).name or None
    )
    if why:
        sys.exit(f"all-audits load: {why}")
    stored, rec = found
    collection = str(Path(stored, "collection"))
    if not Path(collection).is_dir():
        sys.exit(
            f"all-audits load: audit record #{issue}: stored collection missing at {collection}"
        )
    state_path = str(Path(stored, SWEEP_STATE_FILE))
    state = (
        json.loads(Path(state_path).read_text(encoding="utf-8"))
        if Path(state_path).is_file()
        else {}
    )
    notes = {
        **state.get("skip_note", {}),
        **{n: f"FAILED: {why}" for n, why in state.get("failed", {}).items()},
    }
    run = RunDir.create(stored)
    slug = record_repo(stored, rec)
    print(f"stored: {stored}")
    print(f"repo: {slug}")
    print(f"checkout: {rec.get('checkout', '(not recorded)')}")
    open_index(
        collect(
            run,
            slug,
            Plan(skip_note=notes),
            reuse_synthesis=True,
            recompute_numbers=False,
        )
    )


SUGGEST_DAYS = 14
DEFAULT_ROOTS = (
    "~/src,~/.agents"  # agent-skills lives at ~/.agents/skills, as `landed` scans it
)


SEARCH_LIMIT = 1000  # `gh search` returns at most 1000 results


def recent_pr_repos():
    """Sorted `owner/name`s of owned repos where the user authored a PR in the
    last `SUGGEST_DAYS` days. Raises RuntimeError on any `gh` failure, and on a
    reply that hit the result limit: an empty or short list must mean "no
    more PRs", never "the search broke" or "the search was cut off"."""
    since = (_dt.datetime.now(_dt.UTC) - _dt.timedelta(days=SUGGEST_DAYS)).strftime(
        "%Y-%m-%d"
    )
    try:
        rows = tracker.GhTracker().search_prs(since, SEARCH_LIMIT)
    except tracker.TrackerError as e:
        raise RuntimeError(f"gh search prs failed: {e}") from e
    try:
        names = {pr["repository"]["nameWithOwner"] for pr in rows}
    except (KeyError, TypeError) as e:
        raise RuntimeError(
            f"gh search prs reply unreadable ({type(e).__name__}: {e})"
        ) from e
    if len(rows) >= SEARCH_LIMIT:
        raise RuntimeError(
            f"gh search prs returned {len(rows)} PRs, its limit: the list may be cut off"
        )
    return sorted(n for n in names if n.startswith(OWNER + "/"))


def local_checkouts(roots):
    """Map `owner/name` -> one checkout path, from the git checkouts directly
    under each root. Of several checkouts of one repo, a primary checkout (a
    `.git` directory) beats a worktree, then the shorter, then the earlier
    path: either serves, since the sweep comes from `origin`."""
    found = {}
    for root in roots:
        root = _abspath(Path(root).expanduser())
        for entry in (
            sorted(c.name for c in Path(root).iterdir())
            if _probe(Path.is_dir, root)
            else []
        ):
            path = str(Path(root, entry))
            if not _probe(Path.exists, Path(path, ".git")):
                continue
            try:
                slug = shellcmd.origin_slug(path)
            except shellcmd.CmdError as e:
                # origin_slug raises on a checkout with no origin remote, which has no slug to
                # sweep under, and on a git that could not answer; either way it is skipped, and
                # named, so a failed read is never silently taken for "no origin".
                print(f"skipped checkout {path}: {e}", file=sys.stderr)
                continue
            if slug:
                key = (not _probe(Path.is_dir, Path(path, ".git")), len(path), path)
                found.setdefault(slug, []).append((key, path))
    return {slug: min(c)[1] for slug, c in found.items()}


def suggest_mode(roots):
    """Print `suggest: <path>` per repo worth sweeping, `skipped: <repo> (no
    local checkout)` per repo that has recent PRs but no checkout."""
    try:
        recent = recent_pr_repos()
    except RuntimeError as e:
        sys.exit(f"driver.py suggest: {e}")
    if not recent:
        print(f"no owned repo has a PR in the last {SUGGEST_DAYS} days")
        return
    checkouts = local_checkouts(roots)
    for slug in recent:
        if slug in checkouts:
            print(f"suggest: {checkouts[slug]}")
        else:
            print(f"skipped: {slug} (no local checkout)")


def mutation_jobs():
    """`MUTATION_JOBS`: how many modules run at once."""
    return _jobs_from_env("MUTATION_JOBS")


def check_mutation_concurrency():
    """`MUTATION_CONCURRENCY` is read by `mutation-audit/audit.py`; a bad value
    stops the sweep here, before any module starts, as `MUTATION_JOBS` does."""
    _jobs_from_env("MUTATION_CONCURRENCY", "2")


def mutation_cost_estimate(n, jobs=1, timeout_s=None):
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
        f"up to {hours:g}h worst case (2 x {timeout_s:g}s per module), plus one `claude` run per module"
    )


def _prepass_ranker(repo):
    """The `rank_fn` of `mutation_run.run`: the model prepass's order of the
    candidates, which only breaks ties. A failed prepass is named and gives no
    ranking, so the order is recency alone."""

    def rank(candidates):
        result = _run(
            ["claude", *CLAUDE_FLAGS, mutation_prepass_prompt(repo, candidates)],
            env=claude_env(),
        )
        ranked = mutation_run.parse_rank(result.stdout, candidates)
        if result.returncode != 0 or not ranked:
            print(
                f"mutation prepass gave no ranking (exit {result.returncode}); "
                "ordering by recency alone",
                file=sys.stderr,
            )
        return ranked

    return rank


def mutation_mode(repo, modules, out, whole_repo=False):
    """`whole_repo`: every candidate, no `MUTATION_MAX` cut and no model
    prepass, so the order is the recency order alone."""
    repo = _abspath(repo)

    use_prepass = not whole_repo and os.environ.get("AUDITS_NO_SYNTH", "0") != "1"
    try:
        planned = mutation_run.run(
            repo,
            load_record(_record_file(repo)),
            modules=modules,
            rank_fn=_prepass_ranker(repo) if use_prepass else None,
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
        print(mutation_cost_estimate(len(final_targets), jobs))

    failed = []
    try:
        if final_targets:
            with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
                results = list(
                    pool.map(
                        lambda m: _guarded_mutation_module(repo, m, run), final_targets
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


def _guarded_mutation_module(repo, module, run):
    """One pool task: a crash inside a module is that module's failure, so the
    other modules still run and it is listed under FAILED modules."""
    try:
        return _run_mutation_module(repo, module, run)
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
            Path(log).write_text(f"no npm ci: {skip}\n", encoding="utf-8")
            return None
        cmd = ["npm", "ci"]
    elif Path(wt, "uv.lock").is_file() or Path(wt, "pyproject.toml").is_file():
        cmd = ["uv", "sync"]
    else:
        reason = "no recognized env manifest (uv.lock/pyproject.toml); env resolution heuristic ceiling"
        # report_failure points at the log
        Path(log).write_text(f"{reason}\n", encoding="utf-8")
        return reason
    name = " ".join(cmd)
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


def _run_mutation_module(repo, module, run):
    """Audit one module in its own worktree. Returns None on success, else
    the failure reason — a setup failure, a nonzero `claude` exit or no
    manifest, the sweep's `run_one` rule; `done` prints only on success."""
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
                with Path(log).open("a", encoding="utf-8") as f:
                    r = subprocess.run(
                        ["claude", *CLAUDE_FLAGS, prompt],
                        cwd=wt,
                        stdout=f,
                        stderr=subprocess.STDOUT,
                        check=False,
                        env=claude_env(),
                    )
                reason = audit_failure(
                    r.returncode,
                    lambda: (
                        mutation_answer_failure(run.manifests, slug)
                        or collect_from_manifest(run.manifests, slug, collection, slug)
                    ),
                )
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
        return reason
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


def _split(value):
    """A comma-separated flag value as a list — the one place the CLI splits."""
    return [v.strip() for v in value.split(",") if v.strip()]


def _modules(value):
    """`--modules`: a list naming at least one module. An empty one is refused,
    never read as a run that mutated nothing."""
    modules = _split(value)
    if not modules:
        raise argparse.ArgumentTypeError(f"{value!r} names no module")
    return modules


def _sweep_flags(p):
    """The flags a sweep takes, shared by `sweep` and `multi`."""
    p.add_argument(
        "--out", metavar="DIR", help="write into DIR, accumulating (no wipe)"
    )
    p.add_argument("--only", metavar="A,B", type=_split, help="run just these audits")
    p.add_argument(
        "--short",
        action="store_true",
        help="run only the short set (see audits_data.py)",
    )
    p.add_argument(
        "--second-opinion",
        action="store_true",
        help="also run every audit on agy and show both reports (spends agy quota; never fails the sweep)",
    )


def _parser():
    p = argparse.ArgumentParser(
        prog="driver.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    modes = p.add_subparsers(dest="mode", metavar="MODE", required=True)

    m = modes.add_parser(
        "sweep",
        help="sweep one repo",
        description="Sweep one repo: plan, execute, collect.",
    )
    m.add_argument(
        "repo",
        nargs="?",
        default=str(Path.cwd()),
        help="repo to audit (default: the current directory)",
    )
    _sweep_flags(m)
    m.add_argument(
        "--force",
        action="store_true",
        help="bypass the staleness cache, run everything",
    )
    m.set_defaults(
        run=lambda a: sweep(a.repo, a.out, a.only, a.short, a.force, a.second_opinion)
    )

    m = modes.add_parser(
        "index",
        help="rebuild the index over a finished collection",
        description="Rebuild the index only, over --out DIR's reports; runs no claude.",
    )
    m.add_argument(
        "repo",
        nargs="?",
        default=str(Path.cwd()),
        help="the repo the reports are of (default: the current directory)",
    )
    m.add_argument(
        "--out", metavar="DIR", required=True, help="the dir whose reports to index"
    )
    m.set_defaults(run=lambda a: rebuild_index(a.repo, a.out))

    m = modes.add_parser(
        "multi",
        help="sweep each owned repo from a fresh worktree of its default branch",
        description="Sweep each owned repo in turn from a fresh worktree of its default branch "
        "(`origin/HEAD`), "
        "storing each sweep under ~/.local/share/all-audits/ (#1679), and the "
        "multi-repo index linking them under ~/.local/share/all-audits/multi/<sweep-id>/ "
        "(#1721; SKILL.md § Multi-repo).",
    )
    m.add_argument("repos", nargs="+", metavar="REPO", help="the repos to sweep")
    _sweep_flags(m)
    m.add_argument(
        "--force",
        action="store_true",
        help="bypass the staleness cache, run everything, and sweep a repo whose earlier audit record "
        "is still open (the new record links the open one) (#1681)",
    )
    m.set_defaults(
        run=lambda a: multi_mode(
            a.repos, a.out, a.only, a.short, a.force, a.second_opinion
        )
    )

    m = modes.add_parser(
        "multi-index",
        help="rebuild a multi pass's page",
        description="Rebuild a multi pass's page from its recorded state (or, for a pass that "
        "recorded none, from the stored sweeps carrying SWEEP_ID) and print its "
        "index; runs no claude (#1721).",
    )
    m.add_argument(
        "sweep_id", metavar="SWEEP_ID", help="the pass's sweep id, YYYYMMDD-HHMMSS"
    )
    m.set_defaults(run=lambda a: multi_index_mode(a.sweep_id))

    m = modes.add_parser(
        "load",
        help="rebuild a stored sweep for triage",
        description="Rebuild the stored sweep of audit record ISSUE and print its index, for "
        "/all-audits triage; runs no claude (#1684).",
    )
    m.add_argument(
        "issue", type=int, metavar="ISSUE", help="the audit record's issue number"
    )
    m.add_argument(
        "repo_name",
        nargs="?",
        metavar="REPO",
        help="the repo name, to pick between repos sharing the number",
    )
    m.set_defaults(run=lambda a: load_mode(a.issue, a.repo_name))

    m = modes.add_parser(
        "suggest",
        help="print the owned repos worth sweeping",
        description="Print the owned repos with a PR in the last 14 days and a local checkout, "
        "one path each, for multi (#1683).",
    )
    m.add_argument(
        "--roots",
        metavar="DIR,DIR",
        type=_split,
        default=_split(DEFAULT_ROOTS),
        help="the directories holding local checkouts (default ~/src,~/.agents)",
    )
    m.set_defaults(run=lambda a: suggest_mode(a.roots))

    m = modes.add_parser(
        "mutation",
        help="mutation-audit modules, one fresh git worktree each",
        description="Run mutation-audit on each module, one fresh git worktree at a time. With "
        "neither --modules nor --all, a prepass picks the modules.",
    )
    m.add_argument(
        "repo",
        nargs="?",
        default=str(Path.cwd()),
        help="repo to audit (default: the current directory)",
    )
    m.add_argument(
        "--out", metavar="DIR", help="write into DIR, accumulating (no wipe)"
    )
    which = m.add_mutually_exclusive_group()
    which.add_argument(
        "--modules", metavar="A.PY,B.PY", type=_modules, help="the modules to mutate"
    )
    which.add_argument(
        "--all",
        action="store_true",
        help="every module the suggest list names, no MUTATION_MAX cap "
        "(prints the module count and a cost estimate first)",
    )
    m.set_defaults(
        run=lambda a: mutation_mode(a.repo, a.modules, a.out, whole_repo=a.all)
    )
    return p


def main(argv):
    args = _parser().parse_args(argv[1:])
    args.run(args)


if __name__ == "__main__":
    main(sys.argv)
