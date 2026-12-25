"""One audit's run: its prompt, its manifest, the not-applicable and
inconclusive answers, and `run_one`."""

import html
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_half
import auditlib
import findings_log
import ignore_match
import pagelib
from audits_data import SWEEP_SCOPE
from procs import CLAUDE_BACKEND
from records import replace_dir


def module_slug(module):
    return module.replace("/", "_")


def manifest_instruction(manifest_path):
    return (
        "\nAfter writing the report, "
        f"{agy_half.MANIFEST_LEAD}{manifest_path}{agy_half.MANIFEST_TAIL} "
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
        override += " " + agy_half.AGY_PROMPT_INSTRUCTION
    manifest_block = manifest_instruction(manifest_path) if manifest_path else ""
    if manifest_path and ignore_block:
        manifest_block += (
            ' Also put "suppressed" in the manifest: the number of findings you left out '
            "because the rejected list below already covers them."
        )
    return f"/{name} {repo}\n{override}{manifest_block}{ignore_block}\n"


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


NO_MANIFEST = "no manifest"


def manifest_failure(manifests_dir, name):
    """Why `name`'s manifest does not prove success, or None: "no manifest",
    or a manifest naming a missing report. What success means for an audit,
    shared by `run_one` and `collect_from_manifest`, which mutation mode
    reaches it through."""
    manifest = read_manifest(manifests_dir, name)
    if manifest is None:
        return NO_MANIFEST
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


def stamp_gap(manifests_dir, name):
    """Copy the gap stated beside `name`'s report into its manifest as `gap`,
    and into the report when the audit left it out, so a part that did not run
    is not read as one that came back clean."""
    data = read_manifest(manifests_dir, name)
    report = Path(data["report_path"])
    gap = auditlib.read_gap(report.parent)
    if gap:
        text = report.read_text(encoding="utf-8", errors="replace")
        if html.escape(gap) not in text:
            note = f'<div class="vt-callout warn">{html.escape(gap)}</div>\n'
            head, body_end, tail = text.rpartition("</body>")
            report.write_text(
                head + note + body_end + tail if body_end else text + note,
                encoding="utf-8",
            )
        data["gap"] = gap
        Path(manifest_path_for(manifests_dir, name)).write_text(
            json.dumps(data), encoding="utf-8"
        )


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


def report_failure(label, reason, log_path):
    print(f"[{label}] FAILED: {reason} — see {log_path}")


AGY_MARK_FILE = "agy.txt"


def mark_backend(collection, name):
    """Record that `name`'s collected report came from an `agy` run (#2932).
    It sits in the report's own folder, so a later run that replaces the
    report replaces the mark."""
    folder = Path(collection, name)
    if folder.is_dir():
        (folder / AGY_MARK_FILE).write_text("", encoding="utf-8")


def collected_on_agy(collection, name):
    return Path(collection, name, AGY_MARK_FILE).is_file()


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


def verdict(backend, log_path, reason):
    """One finished run's failure reason, or None: `reason`, with `backend`'s
    cause in place of a bare missing manifest, and whatever else it finds
    wrong with the run."""
    if reason == NO_MANIFEST:
        reason = backend.why_no_manifest(log_path) or reason
    also = backend.also_wrong(log_path)
    return "; ".join(filter(None, [reason, also])) or None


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
    reason = verdict(backend, log_path, reason)
    if reason:
        report_failure(label, reason, log_path)
        return reason
    stamp_gap(manifests_dir, name)
    print(f"[{label}] done")
    return None


def inconclusive_reason(collection, base):
    """Why module `base` measured nothing, or None when it was measured."""
    path = inconclusive_path(collection, base)
    if not Path(path).is_file():
        return None
    with Path(path).open(encoding="utf-8") as f:
        return f.read().strip() or "no reason recorded"
