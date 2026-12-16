"""The subagent workers the run files hold: a subagent is no `claude` process
and no herdr pane, so the run files are the only place the box can read one.
`agents.py` adds the count to the box's agent count."""

import json
from pathlib import Path

import runfile


def _is_run_file(file):
    """Whether `file` claims to be a run: a JSON object with a `run_id`. The
    cache directory also holds other tools' JSON (a candidates list), which is
    no run and is skipped; a file that claims to be one and fails validation is
    still refused by `runfile.load`, and one that is not JSON at all is
    refused here."""
    try:
        with file.open() as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise runfile.RunFileError(
            f"could not read {file}, so the subagent workers cannot be counted: {exc}"
        ) from exc
    return isinstance(data, dict) and "run_id" in data


def unsettled_subagents(root=None):
    """How many unsettled subagent clumps the run files under the cache root
    hold. A settled clump (landed or closed) does not count. A run file that
    cannot be read raises `RunFileError`, never zero: an unmeasured box is not
    an empty one."""
    directory = Path(runfile.cache_root(root))
    if not directory.exists():
        return 0
    try:
        files = sorted(directory.glob("*.json"))
    except OSError as exc:
        raise runfile.RunFileError(
            f"could not list the run files in {directory}: {exc}"
        ) from exc
    live = 0
    for file in files:
        if not _is_run_file(file):
            continue
        try:
            run = runfile.load(file.stem, root)
        except runfile.RunFileError as exc:
            raise runfile.RunFileError(
                f"could not read the run file {file}, so the subagent "
                f"workers cannot be counted: {exc}"
            ) from exc
        live += sum(
            1
            for entry in run["clumps"]
            if entry["kind"] == runfile.SUBAGENT and not runfile.settled(entry)
        )
    return live
