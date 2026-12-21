"""The stored sweeps and their audit records (#1679, #1680, #1747).

A `multi` sweep is stored outside the pruned cache, under
`stored_sweeps_base()/<repo>/<sweep-id>/`, and files one audit record, a
GitHub issue, in the swept repo. This module owns that layout and every `gh`
call about it: who owns the repo, its triage label, filing the record,
posting its missing comments, reading its state, and pruning the sweeps whose
record is closed. The sweep driver calls it; it never spawns `claude`.
Every `gh` call goes through `common/tracker.py` (#1730, #1879), so each is
bounded by a timeout and a failed call raises rather than reading as an answer.
"""

import datetime as _dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "common"))

import records
import tracker
import tracker_core

MULTI_DIR = (
    "multi"  # under stored_sweeps_base(): one folder per sweep id, never a repo's
)
OWNER = "caneff"


def new_tracker(slug=None):
    """The tracker for GitHub repo `slug` (`owner/name`; None for a call that names a checkout
    instead). The one place this module makes one, so a test replaces it with a `MemoryTracker`."""
    return tracker.GhTracker(slug)


def stored_sweeps_base():
    """Where finished sweeps live: outside the run-folder cache the driver prunes."""
    data_home = os.environ.get("XDG_DATA_HOME")
    if (
        data_home is None
    ):  # expand only here: no HOME must not break a set XDG_DATA_HOME
        data_home = str(Path("~/.local/share").expanduser())
    return str(Path(data_home, "all-audits"))


def repo_identity(repo):
    """(`owner/name` on GitHub, None) when `gh` reports `caneff` owns the repo,
    else (None, why it is refused). The GitHub name, never the checkout's
    directory, keys the stored sweeps, so two checkouts of one repo share
    them. Anything `gh` cannot answer is a refusal, never a pass."""
    # `not repo`: Path("") is ".", a directory; os.path.isdir("") is False.
    try:
        is_dir = bool(repo) and Path(repo).is_dir()
    except OSError:  # os.path.isdir answered False on EACCES; Path raises
        is_dir = False
    if not is_dir:
        return None, "no such directory"
    try:
        owner, name = new_tracker().repo_identity(repo)
    except tracker_core.TrackerError as e:
        return None, f"owner check failed ({e})"
    if owner != OWNER:
        return None, f"owner is {owner}, not {OWNER}"
    return f"{owner}/{name}", None


TRIAGE_ROLE = "needs-triage"


def triage_label(checkout):
    """The repo's label string for the `needs-triage` role: its
    docs/agents/triage-labels.md mapping, else the role's own name."""
    path = Path(checkout, "docs", "agents", "triage-labels.md")
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] == TRIAGE_ROLE and cells[1]:
                return cells[1]
    return TRIAGE_ROLE


def label_refusal(slug, label):
    """None when the GitHub repo `slug` (`owner/name`) has `label`, else why it
    is refused. A `gh` that cannot answer is a refusal, never a pass; no label
    is ever created."""
    try:
        names = new_tracker(slug).label_names()
    except tracker_core.TrackerError as e:
        return f"label check failed ({e})"
    return None if label in names else f"label `{label}` is missing"


RECORD_FILE = "audit-record.json"
# What every audit record's issue title starts with: the writer's and the
# scheduled run's open-record count both read it here.
RECORD_TITLE_PREFIX = "Audit record: "


def _hidden_by_glob(entry, pattern):
    """True for a dot-name that `pattern` does not itself start with a dot for:
    glob.glob never matched one with a wildcard, but Path.glob does."""
    return entry.startswith(".") and not pattern.startswith(".")


def repo_sweep_dirs(name="*", sweep_id="*"):
    """Every repo's stored sweep folder, sorted, `name` and `sweep_id` as glob
    patterns. The multi-repo index folder (`MULTI_DIR`, #1721) holds no repo's
    sweeps and is never one."""
    found = []
    for d in Path(stored_sweeps_base()).glob(f"{name}/{sweep_id}"):
        repo_dir = d.parent.name
        if _hidden_by_glob(repo_dir, name) or _hidden_by_glob(d.name, sweep_id):
            continue
        if d.is_dir() and repo_dir != MULTI_DIR:
            found.append(str(d))
    return sorted(found)


def stored_records(name=None):
    """Each stored sweep holding an audit record, oldest first within a repo:
    (sweep dir, record) with `issue` an int, or (sweep dir, None) when the
    record cannot be read. `name` keeps one repo's."""
    for sweep in repo_sweep_dirs(name or "*"):
        path = Path(sweep, RECORD_FILE)
        if not path.is_file():
            continue
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            rec["issue"], rec["url"] = int(rec["issue"]), str(rec["url"])
        except (OSError, ValueError, KeyError, TypeError):
            rec = None
        yield sweep, rec


def record_repo(sweep, rec):
    """The GitHub repo a record was filed in. A record written before it held
    `owner/name` falls back to its directory's name."""
    slug = str(rec.get("repo", ""))
    return slug if "/" in slug else f"{OWNER}/{Path(sweep).parent.name}"


def issue_state(number, slug):
    """("OPEN" or "CLOSED", "") from `gh`, or (None, why). An answer that is
    neither is never read as either."""
    try:
        state = new_tracker(slug).issue_view(number, "state").get("state")
    except tracker_core.TrackerError as e:
        return None, str(e)
    if state in ("OPEN", "CLOSED"):
        return state, ""
    return None, f"gh answered state {state!r}"


def earlier_record(name):
    """(url, None) when `name`'s newest audit record is still open on GitHub,
    ("", None) when there is none or it is closed, and (None, why) when that
    cannot be told: an unreadable record or an unanswered state is a refusal,
    never "closed"."""
    records = list(stored_records(name))
    if not records:
        return "", None
    sweep, rec = records[-1]
    if rec is None:
        return (
            None,
            f"earlier record check failed ({Path(sweep, RECORD_FILE)} unreadable)",
        )
    state, why = issue_state(rec["issue"], record_repo(sweep, rec))
    if state is None:
        return None, f"earlier record check failed (issue #{rec['issue']}: {why})"
    return (rec["url"] if state == "OPEN" else ""), None


def record_history(name):
    """Every audit record filed for `name`, one JSON line each. A dot-directory,
    so no `<repo>/<sweep-id>` glob ever reads it as a repo or a sweep."""
    return str(Path(stored_sweeps_base(), ".records", name + ".jsonl"))


def resume_unposted(name):
    """Post, in order, the comments `name`'s newest audit record is still
    missing, before anything reads that record. Returns None, or why it could
    not: the record stays incomplete and says so."""
    records = list(stored_records(name))
    if not records or records[-1][1] is None or not records[-1][1].get("unposted"):
        return None
    sweep, rec = records[-1]
    while rec["unposted"]:
        try:
            new_tracker(record_repo(sweep, rec)).comment_from_file(
                rec["issue"], str(Path(sweep, rec["unposted"][0]))
            )
        except tracker_core.TrackerError as e:
            return f"audit record {rec['url']} still misses comments {', '.join(rec['unposted'])} ({e})"
        rec["unposted"].pop(0)
        write_json(str(Path(sweep, RECORD_FILE)), rec)
    print(f"{name}: posted the missing comments of {rec['url']}")
    return None


def latest_record_url(name):
    """The newest audit record ever filed for `name`, open or closed, or "":
    where a skipped-as-unchanged audit's findings went. Read from the repo's
    record history, which outlives the stored sweeps closing deletes."""
    path = Path(record_history(name))
    urls = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            urls.append(str(json.loads(line)["url"]))
        except (ValueError, KeyError, TypeError):
            continue
    return urls[-1] if urls else ""


SPEC_LIST_LIMIT = 1000


def open_specs_of(sweep, rec):
    """(numbers of the open issues in the record's repo whose body carries a
    `Sweep run:` line naming this stored sweep, None), or (None, why). The
    specs the triage filed are found by that line (#1851), the one every spec
    carries (`harness/GRILLING.md`), not by parsing the record's closing
    comment. A listing that fails, is not a list of bodies, or fills the
    limit (so may hide an open spec) is a refusal, never "none open"."""
    try:
        listed = new_tracker(record_repo(sweep, rec)).open_issues(
            "number,body", SPEC_LIST_LIMIT
        )
    except tracker_core.TrackerError as e:
        return None, f"open-spec lookup failed ({e})"
    try:
        issues = [(int(i["number"]), str(i["body"])) for i in listed]
    except (ValueError, KeyError, TypeError):
        return None, "open-spec lookup failed (gh reply unreadable)"
    if len(issues) >= SPEC_LIST_LIMIT:
        return (
            None,
            f"open-spec lookup may be incomplete ({SPEC_LIST_LIMIT} open issues listed)",
        )
    named = re.compile(
        rf"^[\s>*_-]*Sweep run:.*[/\\]{re.escape(Path(sweep).parent.name)}[/\\]{re.escape(Path(sweep).name)}(?![\w-])",
        re.M,
    )
    return [n for n, body in issues if named.search(body)], None


def prune_closed_sweeps(ttl_days):
    """Delete each stored sweep whose audit record is CLOSED on GitHub and
    whose filed specs are all closed too: the record closes when triage files
    the specs, and each spec cites the sweep as its evidence. One whose
    record is open, unreadable, whose state `gh` does not answer, or that an
    open spec still names (or whose spec lookup fails) is kept, and a failed
    lookup is printed, never read as closed. A stored sweep with no record at
    all (its issue was never filed) is deleted once it is older than
    `ttl_days`, so nothing grows without bound. A multi-repo index is deleted
    once it is that old and no stored sweep carrying its sweep id is left for
    it to link."""
    for sweep, rec in stored_records():
        if rec is None:
            print(
                f"stored sweep {sweep}: kept ({RECORD_FILE} unreadable)",
                file=sys.stderr,
            )
            continue
        state, why = issue_state(rec["issue"], record_repo(sweep, rec))
        if state == "CLOSED":
            specs, why = open_specs_of(sweep, rec)
            if specs is None:
                print(
                    f"stored sweep {sweep}: kept (record #{rec['issue']} closed, {why})",
                    file=sys.stderr,
                )
            elif specs:
                print(
                    f"stored sweep {sweep}: kept (record #{rec['issue']} closed, spec "
                    f"{', '.join(f'#{n}' for n in specs)} still open)",
                    file=sys.stderr,
                )
            else:
                shutil.rmtree(sweep, ignore_errors=True)
        elif state is None:
            print(
                f"stored sweep {sweep}: kept (record #{rec['issue']}: {why})",
                file=sys.stderr,
            )
    cutoff = _dt.datetime.now().timestamp() - ttl_days * 86400
    for sweep in repo_sweep_dirs():
        if (
            not Path(sweep, RECORD_FILE).exists()
            and Path(sweep).stat().st_mtime < cutoff
        ):
            print(
                f"stored sweep {sweep}: deleted (no audit record, older than {ttl_days} days)",
                file=sys.stderr,
            )
            shutil.rmtree(sweep, ignore_errors=True)
    for page_dir in Path(stored_sweeps_base(), MULTI_DIR).glob("*"):
        if _hidden_by_glob(page_dir.name, "*"):
            continue
        if (
            page_dir.is_dir()
            and page_dir.stat().st_mtime < cutoff
            and not repo_sweep_dirs(sweep_id=page_dir.name)
        ):
            print(
                f"multi-repo index {page_dir}: deleted (no stored sweep left to link, older than "
                f"{ttl_days} days)",
                file=sys.stderr,
            )
            shutil.rmtree(page_dir, ignore_errors=True)


def write_json(path, data):
    """Write-then-rename (`records.save_record`), so a torn write never leaves a half file."""
    records.save_record(str(path), data)


def file_audit_record(stored, title, label, chunks, meta):
    """Open the issue with `chunks[0]` and add the rest as comments, in order.
    The chunks stay in the stored sweep, and the record file is written the
    moment the issue exists, naming every comment not yet posted, so a failure
    part-way loses nothing. Returns (url, None) or (url_or_"", why it failed)."""
    paths = []
    for i, text in enumerate(chunks):
        paths.append(str(Path(stored, f"audit-record-{i}.md")))
        with Path(paths[-1]).open("w", encoding="utf-8") as f:
            f.write(text)
    gh = new_tracker(meta["repo"])
    try:
        out = gh.create_issue_from_file(title, paths[0], [label])
    except tracker_core.TrackerError as e:
        return "", f"audit record not filed ({e}); its text is in {stored}"
    match = re.search(r"/issues/(\d+)", out)
    if not match:
        return (
            "",
            f"audit record not filed (gh printed no issue URL: {out.strip()!r}); its text is in {stored}",
        )
    url, number = out.strip().splitlines()[-1], match.group(1)
    meta = {
        **meta,
        "issue": int(number),
        "url": url,
        "unposted": [Path(p).name for p in paths[1:]],
    }
    record_path = str(Path(stored, RECORD_FILE))
    write_json(record_path, meta)
    history = Path(record_history(Path(stored).parent.name))
    history.parent.mkdir(parents=True, exist_ok=True)
    with history.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"sweep": Path(stored).name, "url": url}) + "\n")
    for path in paths[1:]:
        try:
            gh.comment_from_file(int(number), path)
        except tracker_core.TrackerError as e:
            return url, (
                f"audit record {url} is missing continuation comments {', '.join(meta['unposted'])} "
                f"({e}); their text is in {stored}"
            )
        meta["unposted"].pop(0)
        write_json(record_path, meta)
    return url, None


def find_stored_sweep(issue, repo_name=None):
    """(stored sweep dir, record) for the sweep whose audit record is issue
    `issue`, else (None, why). Never a guess: no match, two matches (the same
    number in two repos) and an unreadable record are each a refusal."""
    pattern = str(Path(stored_sweeps_base(), repo_name or "*", "*", RECORD_FILE))
    found = []
    for sweep, rec in stored_records(repo_name):
        if rec is None:
            return (
                None,
                f"stored record {Path(sweep, RECORD_FILE)} is unreadable",
            )
        if rec["issue"] == issue:
            found.append((sweep, rec))
    if not found:
        return (
            None,
            f'no stored sweep for audit record #{issue}: expected {pattern} with "issue": {issue}',
        )
    if len(found) > 1:
        return None, (
            f"audit record #{issue} matches {len(found)} stored sweeps "
            f"({', '.join(s for s, _ in found)}): name the repo after the issue number"
        )
    return found[0], None
