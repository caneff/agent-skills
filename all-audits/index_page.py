"""The sweep index page: one table, a row per audit, built from one `IndexModel`
(moved out of driver.py, which may not grow, #2479)."""

import dataclasses
import html
from pathlib import Path

import pagelib
import second_opinion
from audits_data import AUDIT_NAMES

_INDEX_CSS = """main { --vt-measure: 1080px; }
.audit-table { width:100%; border-collapse:collapse; }
.audit-table th, .audit-table td { border:1px solid var(--vt-rule); padding:.6rem .8rem; text-align:left; vertical-align:top; }
.audit-table th { background:var(--vt-soft); font-weight:600; }
.audit-table tr:nth-child(even) td { background:var(--vt-stripe); }"""


@dataclasses.dataclass
class IndexModel:
    """Everything the sweep index renders — one value the collect step fills
    in, so the renderer takes a model instead of nine positionals."""

    collection: str
    repo: str
    report_link: dict
    skip_note: dict
    synthesis: str = ""
    numbers: list = dataclasses.field(
        default_factory=list
    )  # sweep_numbers.rows: (label, value, change or None)
    mutation_modules: list = dataclasses.field(default_factory=list)
    mutation_survivors_sum: int = 0
    mutation_inconclusive: int = 0
    mutation_corrupt: int = 0
    notest_count: int = 0
    notest_error: str = None
    diagram_note: dict = dataclasses.field(
        default_factory=dict
    )  # audit -> diagram-check status
    gap_note: dict = dataclasses.field(
        default_factory=dict
    )  # audit -> the part of it that did not run (#2987)
    second_opinion: dict = (
        None  # audit -> (agy report link or "", status); None: no column
    )
    comparisons: dict = dataclasses.field(
        default_factory=dict
    )  # audit -> second_opinion.Comparison, or None for "not compared" (#2481)
    agy_ran: list = dataclasses.field(default_factory=list)  # primary runs on agy


def _numbers_table(rows):
    """The sweep numbers (#2081). The change column exists only when an
    earlier stored sweep of the repo does."""
    with_change = rows[0][2] is not None
    head = "<th>Number</th><th>This sweep</th>" + (
        "<th>Change since the last sweep</th>" if with_change else ""
    )
    body = "".join(
        f"<tr><td>{html.escape(label)}</td><td>{html.escape(value)}</td>"
        + (f"<td>{html.escape(change)}</td>" if with_change else "")
        + "</tr>\n"
        for label, value, change in rows
    )
    return (
        f'<h2>Sweep numbers</h2><div class="vt-table-wrap"><table class="audit-table">\n'
        f"<thead><tr>{head}</tr></thead><tbody>\n{body}</tbody></table></div>\n"
    )


def _second_cell(second, name, comparisons=None):
    """One row's second-opinion cell (#2479): the agy report link, else the
    named status; none when the sweep ran no second opinion."""
    if second is None:
        return ""
    link, status = second.get(name, ("", ""))
    note = (
        second_opinion.render(comparisons[name]) if name in (comparisons or {}) else ""
    )
    if link:  # a reused report says so beside its link (#2480)
        said = f" ({html.escape(status)})" if status else ""
        return f'<td><a href="{link}">open report</a>{said}{note}</td>'
    return f"<td>{html.escape(status)}{note}</td>"


def build_index(model):
    out = ['<h2>Reports</h2><div class="vt-table-wrap"><table class="audit-table">\n']
    second = model.second_opinion
    out.append(
        "<thead><tr><th>Audit</th><th>Report</th><th>Status</th>"
        + ("<th>Second opinion</th>" if second is not None else "")
        + "</tr></thead><tbody>\n"
    )
    for name in AUDIT_NAMES:
        link = model.report_link.get(name, "")
        note = " ".join(
            n
            for n in (
                model.skip_note.get(name, ""),
                html.escape(model.gap_note.get(name, "")),
                html.escape(model.diagram_note.get(name, "")),
            )
            if n
        )
        cell = _second_cell(second, name, model.comparisons)
        if link:
            out.append(
                f'<tr><td>{name}</td><td><a href="{link}">open report</a></td><td>{note}</td>{cell}</tr>\n'
            )
        else:
            out.append(
                f'<tr><td>{name}</td><td style="color:var(--vt-muted)">no report</td><td>{note}</td>{cell}</tr>\n'
            )
    if model.mutation_modules or model.notest_count > 0 or model.notest_error:
        measured = (
            len(model.mutation_modules)
            - model.mutation_inconclusive
            - model.mutation_corrupt
        )
        verdict = f"{measured} modules measured, {model.mutation_survivors_sum} total survivors"
        if model.mutation_inconclusive:
            verdict += f", {model.mutation_inconclusive} INCONCLUSIVE (not measured)"
        if model.mutation_corrupt:
            verdict += f", {model.mutation_corrupt} CORRUPT (findings.jsonl unreadable, not measured)"
        if model.notest_error:
            verdict += " · no-tests count could not be determined"
        elif model.notest_count > 0:
            verdict += f" · {model.notest_count} with no tests"
        out.append(
            f'<tr><td>mutation</td><td><a href="mutation/index.html">open report</a></td><td>{verdict}</td>{_second_cell(second, "")}</tr>\n'
        )
    out.append("</tbody></table></div>\n")
    if model.agy_ran:
        out.append(f"<p>Run on agy: {', '.join(model.agy_ran)}</p>\n")
    if model.numbers:
        out.append(_numbers_table(model.numbers))
    with Path(model.collection, "index.html").open("w", encoding="utf-8") as f:
        f.write(
            pagelib.page(
                title="All-audits index",
                kicker="All-audits sweep",
                h1=f'{html.escape(model.repo)} <span style="color:var(--vt-muted)">· {len(AUDIT_NAMES)}-audit sweep</span>',
                lede=html.escape(model.synthesis) if model.synthesis else "",
                body="".join(out),
                extra_css=_INDEX_CSS,
            )
        )
