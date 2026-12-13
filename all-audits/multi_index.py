"""The multi-repo index (#1721): the pass's rows, its state file and its page."""

import collections
import dataclasses
import html
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_half
import agy_record
import pagelib
from audit_run import INDEX_COMPONENTS
from audits_data import AUDIT_NAMES
from index import open_index, report_links
from index_page import _INDEX_CSS
from records import save_record
from stored_sweeps import MULTI_DIR, RECORD_FILE, repo_sweep_dirs, stored_sweeps_base
from sweep_record import SWEEP_STATE_FILE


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


# --- the multi-repo index (#1721) --------------------------------------------

MULTI_STATE_FILE = "state.json"


SWEEP_ID = re.compile(r"\d{8}-\d{6}")


class MultiIndexError(Exception):
    """The multi-repo index cannot be rendered truthfully."""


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
    links, agy = report_links(collection), agy_half.report_links(collection)
    items = []
    for name in AUDIT_NAMES:
        if not (links[name] or name in failed or name in skipped or name in agy):
            continue
        item = (
            _link(os.path.relpath(str(Path(collection, links[name])), page_dir), name)
            if links[name]
            else html.escape(name)
        )
        if name in agy:
            item += agy_record.link(collection, agy[name], page_dir)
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
