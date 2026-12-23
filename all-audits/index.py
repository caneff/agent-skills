"""The single-sweep index: the mutation sub-index and `collect`, which
assembles the collection and renders the page."""

import collections
import html
import json
import os
import shutil
import sys
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_half
import auditlib
import findings_log
import ignore_match
import pagelib
import second_opinion
import sweep_numbers
from audit_run import (
    INDEX_COMPONENTS,
    collect_from_manifest,
    collected_not_applicable,
    collected_on_agy,
    diagram_check_note,
    inconclusive_path,
    inconclusive_reason,
    mark_backend,
)
from audits_data import AUDIT_NAMES, GATED
from index_page import _INDEX_CSS, IndexModel, build_index
from procs import AGY, CLAUDE, CLAUDE_FLAGS, cache_entry, claude_env
from procs import run as _run
from records import _html_files, cache_base, replace_dir, repo_key, update_cache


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
    on_agy = [b for b in mutation_modules if collected_on_agy(collection, b)]
    if on_agy:
        out.append(f"<p>Run on agy: {html.escape(', '.join(on_agy))}</p>\n")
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


def claude_synthesis(prompt):
    """(synthesis, no_synthesis note) from one `claude` call. A failed run's stdout is its
    error, never a synthesis: a non-zero exit gives no text and the note."""
    result = _run(["claude", *CLAUDE_FLAGS, prompt], env=claude_env())
    if result.returncode != 0:
        return "", f"No synthesis: claude exited {result.returncode}"
    text = result.stdout.strip()
    return (text, "") if text else ("", "No synthesis: claude printed nothing")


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
    backend=CLAUDE,
    reasons=None,
    synth_timeout=None,
    pacer=None,
):
    """Assemble the collection from what is on disk and render the index.

    Reports arrive through each audit's manifest, or copied from the cache for
    a skipped one; this is the only step that reads either. Returns the index
    path. `index` calls it over an existing collection: an empty `Plan`
    collects a finished folder just as well.

    The sweep's numbers (#2081) are gathered here unless `recompute_numbers`
    is False (`index`, `load`): then the collection's own `sweep-numbers.json`
    is shown as it was. The full seam is timed only with `time_seam`.
    `failed` is the audits that failed; `stored_name` and `sweep_id` name the
    repo's stored sweeps the change is read against, none for a standalone sweep.
    `agy` is the second opinion's outcomes from `execute`: None for `load` and
    `index` (and a sweep without the flag), which show what is stored.
    With `backend` agy (#2932) the plan's audits ran on `agy` alone:
    `reasons` says why each failed one failed, their cache entries are agy's,
    and the synthesis is asked of `agy`, within `synth_timeout` seconds, after the
    `pacer` (`agy_quota.QuotaPacer`, #3199) lets it start.
    """
    base = base or cache_base()
    collection = run.collection
    for name, cached in plan.reused.items():
        replace_dir(cached, str(Path(collection, name)))

    stable = str(Path(base, repo_key(key or repo), "reports"))
    reasons = reasons or {}
    manifest_note = {}
    for name in plan.to_run:
        if name in reasons:  # a failed agy run collects and caches nothing
            manifest_note[name] = f"FAILED: {html.escape(reasons[name])}"
            shutil.rmtree(Path(collection, name), ignore_errors=True)
            continue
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
            entry = cache_entry(backend)
            dest = str(Path(stable, entry or "", name))
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            replace_dir(str(Path(collection, name)), dest)
            update_cache(repo, name, dest, base=base, key=key, backend=entry)
    if backend == AGY:
        for name in [*plan.to_run, *plan.reused]:
            if not collected_not_applicable(collection, name):  # nothing ran
                mark_backend(collection, name)

    # Read from the collection, not the plan: `index --out` and `load` too.
    na_note = {
        n: f"NOT APPLICABLE: {lang}"
        for n in AUDIT_NAMES
        if (lang := collected_not_applicable(collection, n))
    }
    gap_note = {
        n: gap for n in AUDIT_NAMES if (gap := auditlib.read_gap(Path(collection, n)))
    }
    report_link = report_links(collection)
    mut = scan_mutation(collection)
    if agy is not None and (agy or plan.agy_reused or plan.agy_to_run):
        outcomes = agy  # a second-opinion sweep with something to show
        second = agy_half.collect(
            run.manifests, collection, outcomes, collect_from_manifest, plan.agy_reused
        )
        if outcomes:
            agy_half.cache(
                outcomes,
                collection,
                stable,
                GATED,
                partial(update_cache, repo, base=base, key=key),
                replace_dir,
            )
    else:  # `load`, `index`, or no second opinion: as stored
        outcomes, second = agy_half.stored(collection)

    diagram_note = {
        n: note
        for n in AUDIT_NAMES
        if report_link[n]
        and (note := diagram_check_note(str(Path(collection, report_link[n]))))
    }

    report_files = [
        str(Path(collection, report_link[n])) for n in AUDIT_NAMES if report_link[n]
    ]
    synthesis, no_synthesis = "", ""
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
        if backend == AGY:
            synthesis, why = agy_half.ask(
                prompt,
                collection,
                synth_timeout,
                str(Path(run.logs, "synthesis.log")),
                pacer,
            )
            if why:
                no_synthesis = f"No synthesis: {why}"
        else:
            synthesis, no_synthesis = claude_synthesis(prompt)
        if no_synthesis:
            Path(synthesis_path).unlink(missing_ok=True)
        if synthesis:  # the audit record carries it as-is
            with Path(synthesis_path).open("w", encoding="utf-8") as f:
                f.write(synthesis)

    # After the gated cache copy (it stays unfiltered), before the numbers and
    # the comparison. `index`/`load` pass no matches: already filtered.
    drop_ignored(matches, collection, [*plan.to_run, *plan.reused])
    compared = second_opinion.compare_collection(collection, outcomes, matches)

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
            synthesis=synthesis or no_synthesis,
            agy_ran=[n for n in AUDIT_NAMES if collected_on_agy(collection, n)],
            diagram_note=diagram_note,
            gap_note=gap_note,
            mutation_modules=mut.modules,
            mutation_survivors_sum=mut.survivors_sum,
            mutation_inconclusive=mut.inconclusive,
            mutation_corrupt=mut.corrupt,
            notest_count=len(mut.notest_modules),
            notest_error=mut.notest_error,
            numbers=sweep_numbers.rows(numbers) if numbers else [],
            second_opinion=second,
            comparisons=compared,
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
    if os.environ.get("AUDITS_NO_OPEN") == "1":
        return  # asked for, so nothing to say
    try:
        pagelib.open_report(index_path)
    except RuntimeError as e:  # the sweep is done; an unopened page is not its failure
        print(e, file=sys.stderr)


def _mutation_tally(collection, module):
    """(tally, corrupt) for a mutation module's log: `findings_log.tally` of
    its rows, or None, and its corrupt lines. No log is no tally and no corrupt."""
    path = str(Path(collection, module, findings_log.LOG_FILE))
    if not Path(path).is_file():
        return None, []
    log = findings_log.read(path)
    return findings_log.tally(log.rows), log.corrupt
