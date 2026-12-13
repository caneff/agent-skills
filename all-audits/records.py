"""The sweep driver's records: the cache base, the repo key, the per-repo
staleness record, git state and the cache decision.

Also the small path and clock helpers the other driver modules share
(`_abspath`, `_probe`, `_html_files`, `replace_dir`, `now_iso`): every one of
those modules already imports this one."""

import dataclasses
import datetime as _dt
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import mutation_run
import shellcmd
from mutation_run import parse_utc
from staleness import DEFAULT_BACKSTOP_DAYS, DEFAULT_THRESHOLD, should_run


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
