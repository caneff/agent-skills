"""The sweep driver's records: the cache base, the repo key, the per-repo
record file (mutation mode's) and the git head.

Also the small path and clock helpers the other driver modules share
(`_abspath`, `_probe`, `_html_files`, `replace_dir`, `now_iso`): every one of
those modules already imports this one."""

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
    stops mutation mode: it simply starts from no record."""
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


def head_sha(repo):
    return shellcmd.git(["-C", repo, "rev-parse", "HEAD"]).stdout.strip()


def now_iso():
    return _dt.datetime.now(_dt.UTC).isoformat()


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
