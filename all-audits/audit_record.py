"""The audit record's body: what `driver.py multi` files as one issue per repo,
built from facts the sweep left on disk. No model writes or merges any of it;
this module only formats and splits.

`build` returns the issue body followed by the comments that continue it. Every
chunk is at most GitHub's 65,536-character limit, a finding is never cut in two
unless it alone exceeds a chunk, and the chunks in order hold every finding once.
"""

import dataclasses
import html.parser
import json

from ignore_match import IGNORE_FILE

LIMIT = 65536
_PREFIX_ROOM = 120  # the "(continued)" line a comment starts with

# Summarised by their report headings: these three write no findings.jsonl.
STRUCTURAL = (
    "ponytail-audit",
    "thermo-nuclear-code-quality-review",
    "improve-codebase-architecture",
)


@dataclasses.dataclass
class RecordModel:
    """One record: everything one sweep of one repo left on disk, which `build`
    turns into one issue body and its continuation comments. Plain data; the
    fields say what each holds.
    """

    sweep_id: str
    timestamp: str
    sha: str
    clean: str  # "yes" or "no (...)"
    stored_path: str
    ran: list  # audits the sweep ran this time, in order
    # audit -> the earlier sha its cached report was made at
    skipped: dict
    failed: dict  # audit -> error tail
    # audit -> list of parsed rows (dict) or raw lines (str)
    findings: dict
    # audit -> manifest summary, for an audit that wrote no findings.jsonl
    no_log: dict
    suppressed: int
    # audits that ran but gave no suppressed count, when an ignore file exists
    suppression_unreported: list
    headings: dict  # structural audit -> report headings
    synthesis: str
    # url of an earlier record still open when this sweep was forced
    open_record: str = ""
    # url of the newest earlier record, where skipped audits' findings went
    earlier_record: str = ""
    # sweep_numbers.rows: (label, value, change or None); empty when none
    # were gathered
    numbers: list = dataclasses.field(default_factory=list)
    # findings the driver moved aside by the ignore file's `match` lines
    dropped: int = 0
    # the ignore file's malformed `match` lines, which drop nothing
    match_errors: list = dataclasses.field(default_factory=list)
    # "agy" when the sweep ran on agy alone (#2932)
    backend: str = ""
    # second opinion (#2482): audit -> agy status, audit -> agy-only findings
    agy: dict = dataclasses.field(default_factory=dict)
    agy_only: dict = dataclasses.field(default_factory=dict)


def finding_count(model):
    return sum(len(rows) for rows in model.findings.values())


def worth_filing(model):
    """A repo with a finding, a failed audit, a malformed `match` line, or an
    audit whose manifest counts findings but wrote no log has something to
    decide, and so has an agy-only finding. Anything else files nothing."""
    unlogged = any(info.get("count") for info in model.no_log.values())
    return bool(
        finding_count(model)
        or sum(model.agy_only.values())
        or model.failed
        or unlogged
        or model.match_errors
    )


class _Headings(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self._open = [], None

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3"):
            self._open = []

    def handle_data(self, data):
        if self._open is not None:
            self._open.append(data)

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3") and self._open is not None:
            text = " ".join("".join(self._open).split())
            if text:
                self.found.append(text)
            self._open = None


def report_headings(html_text):
    """The text of every `h1`, `h2` and `h3` in `html_text`, in document order,
    as a list of strings with whitespace collapsed. A heading with no text is
    left out; an HTML with no heading gives `[]`."""
    parser = _Headings()
    parser.feed(html_text)
    return parser.found


def _indent(text, pad="  "):
    return ("\n" + pad).join(str(text).splitlines() or [""])


def render_finding(row):
    if isinstance(row, str):
        return f"- unparseable line in findings.jsonl, kept verbatim: `{row}`"
    if "summary" not in row:
        return f"- finding row without a summary, kept verbatim: `{json.dumps(row, sort_keys=True)}`"
    where = f"{row.get('file', '?')}:{row.get('line', '?')}"
    tag = "/".join(str(row[k]) for k in ("bucket", "category") if row.get(k))
    lines = [f"- `{where}` — {_indent(row['summary'])}" + (f" [{tag}]" if tag else "")]
    if row.get("failure"):
        lines.append(f"  - Problem: {_indent(row['failure'], '    ')}")
    if row.get("after"):
        lines.append(f"  - Suggestion: {_indent(row['after'], '    ')}")
    return "\n".join(lines)


def _numbers_block(rows):
    """The sweep numbers (#2081) as a table, its change column only when an
    earlier sweep exists."""
    with_change = rows[0][2] is not None
    cell = lambda text: str(text).replace("|", "\\|").replace("\n", " ")
    lines = [
        "| Number | This sweep |"
        + (" Change since the last sweep |" if with_change else ""),
        "| --- | --- |" + (" --- |" if with_change else ""),
    ]
    lines += [
        f"| {cell(label)} | {cell(value)} |"
        + (f" {cell(change)} |" if with_change else "")
        for label, value, change in rows
    ]
    return "## Sweep numbers\n\n" + "\n".join(lines)


def _blocks(model):
    """The body as blocks the packer keeps whole unless one alone exceeds a chunk."""
    out = [
        "# Audit record\n\n"
        f"- Sweep: {model.sweep_id}\n- Time: {model.timestamp}\n- Audited commit: {model.sha}\n"
        f"- Worktree clean: {model.clean}\n- Stored sweep: {model.stored_path}",
        f"## Audits\n\nAudits run: {', '.join(model.ran) or 'none'}",
    ]
    if model.backend:
        out[0] += f"\n- Backend: {model.backend}"
    if model.open_record:
        out[0] += f"\n- Earlier open audit record: {model.open_record}"
    if model.skipped:
        out.append(
            "## Skipped as unchanged\n\nTheir findings are not copied in: they were recorded when the earlier report was made.\n\n"
            + "\n".join(
                f"- {n}: unchanged since {sha}" for n, sha in model.skipped.items()
            )
            + (
                f"\n\nEarlier audit record: {model.earlier_record}"
                if model.earlier_record
                else ""
            )
        )
    if model.failed:
        out.append(
            "## Failed audits\n\n"
            + "\n\n".join(
                f"### {n} failed\n\n```\n{tail}\n```"
                for n, tail in model.failed.items()
            )
        )
    note = (
        f" (no count from: {', '.join(model.suppression_unreported)})"
        if model.suppression_unreported
        else ""
    )
    out.append(f"Suppressed by {IGNORE_FILE}: {model.suppressed}{note}")
    if model.dropped:
        out.append(f"Dropped by {IGNORE_FILE} match lines: {model.dropped}")
    if model.match_errors:
        out.append(
            f"{len(model.match_errors)} match line(s) in {IGNORE_FILE} that drop nothing:\n\n"
            + "\n".join(f"- {e}" for e in model.match_errors)
        )
    if model.numbers:
        out.append(_numbers_block(model.numbers))
    out.append(f"## Findings ({finding_count(model)})")
    if model.no_log:
        out.append(
            "Audits with no findings.jsonl:\n\n"
            + "\n".join(
                f"- {n}: manifest count {info.get('count', '?')}, {info.get('headline', 'no headline')}"
                for n, info in model.no_log.items()
            )
        )
    for name, rows in model.findings.items():
        out.append(f"### {name}\n")
        out.extend(render_finding(r) for r in rows)
    if model.agy:
        out.append(
            "## Second opinion (agy)\n\n"
            + "\n".join(
                f"- {n}: {status}, agy-only findings: "
                + (str(model.agy_only[n]) if n in model.agy_only else "not compared")
                for n, status in model.agy.items()
            )
        )
    if model.headings:
        out.append(
            "## Structural audits\n\n"
            + "\n\n".join(
                f"### {n} (report headings)\n\n" + "\n".join(f"- {h}" for h in heads)
                for n, heads in model.headings.items()
            )
        )
    out.append(
        "## Synthesis\n\n"
        + (model.synthesis or "none: the synthesis pass wrote nothing")
    )
    return out


def _pack(blocks, budget):
    chunks, cur = [], ""
    for block in blocks:
        while (
            len(block) > budget
        ):  # one block alone past a chunk: cut it, never drop it
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(block[:budget])
            block = block[budget:]
        if cur and len(cur) + 2 + len(block) > budget:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        chunks.append(cur)
    return chunks


def build(model):
    """[body, comment, comment, ...], each within LIMIT."""
    chunks = _pack(_blocks(model), LIMIT - _PREFIX_ROOM)
    total = len(chunks)
    return [chunks[0]] + [
        f"Audit record, continued (part {i + 1} of {total}).\n\n{c}"
        for i, c in enumerate(chunks[1:], 1)
    ]
