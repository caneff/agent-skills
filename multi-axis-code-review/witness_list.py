#!/usr/bin/env python3
"""The two list forms of `witness-check.sh` (#2866), which hands them here:

    witness-check.sh --list <mutations.json> <flags every mutation takes>
    witness-check.sh --dispose <dispositions.json> --repo <repo> --ticket <n> [--ledger <path>]

`--list` runs `witness-check.sh` once per entry, in order: it stays the only
mutation runner. An entry is `{"id", "file", "old", "new"}` (or `{"id",
"patch"}`), and may set its own `test`, `baseline_seconds` or `call_site`. The
last lines count the outcomes and name each green's row id, which `--dispose`
takes once the test is fixed: `{"id", "disposition", "reason", "sha"}`, `sha`
left out for `accepted`.

The list is checked whole before anything runs: exit 2 then, nothing run. After
that every entry is tried and the exit status is the first call's that was not
0 (`witness-check.sh`'s own statuses); an interrupt stops the list.
"""

import json
import re
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review_cache

CHECK = HERE / "witness-check.sh"
LEDGER = HERE / "review_ledger.py"
MUTATION_KEYS = {
    "id",
    "file",
    "old",
    "new",
    "patch",
    "test",
    "baseline_seconds",
    "call_site",
}
DISPOSITION_KEYS = {"id", "disposition", "reason", "sha"}
INTERRUPTED = 130


class BadList(Exception):
    pass


def entries(path, allowed, required):
    try:
        listed = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BadList(f"cannot read the list {path}: {exc}") from exc
    if not isinstance(listed, list) or not listed:
        raise BadList(f"{path} is not a non-empty JSON list")
    seen = set()
    for k, entry in enumerate(listed, 1):
        if not isinstance(entry, dict):
            raise BadList(f"entry {k} is not an object")
        unknown = sorted(set(entry) - allowed)
        missing = [key for key in required if key not in entry]
        if unknown or missing:
            raise BadList(f"entry {k}: unknown keys {unknown}, missing {missing}")
        for key, value in entry.items():
            wanted = {"baseline_seconds": int, "call_site": bool}.get(key, str)
            if not isinstance(value, wanted):
                raise BadList(f"entry {k}: `{key}` is not a {wanted.__name__}")
        if entry["id"] in seen:
            # A repeated id replaces the earlier row in the ledger.
            raise BadList(f"id {entry['id']!r} is listed twice")
        seen.add(entry["id"])
    return listed


def flag_value(flags, name, default=None):
    for k, flag in enumerate(flags[:-1]):
        if flag == name:
            default = flags[k + 1]
    return default


def mutation_argv(entry, common):
    argv = ["bash", str(CHECK), *common, "--id", entry["id"]]
    for key, flag in (
        ("file", "--file"),
        ("old", "--old"),
        ("new", "--new"),
        ("patch", "--patch"),
        ("test", "--test"),
        ("baseline_seconds", "--baseline-seconds"),
    ):
        if key in entry:
            argv += [flag, str(entry[key])]
    if entry.get("call_site"):
        argv.append("--call-site")
    return argv


def outcome_of(entry_id, output):
    """What the call reported for this id; no report line is `not run`."""
    found = re.search(rf"^{re.escape(entry_id)}: (red|HOLLOW|unknown)\b", output, re.M)
    if not found:
        return "not run"
    return "green" if found[1] == "HOLLOW" else found[1]


def run_one(argv):
    """`(status, output)`, the output passed through as it comes. A TERM to
    this process reaches the running call, which removes its worktree."""
    with subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    ) as proc:
        signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
        seen = []
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            seen.append(line)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    return proc.returncode, "".join(seen)


def row_id(common, entry_id):
    repo = review_cache.fold_repo(flag_value(common, "--repo", ""))
    ticket = flag_value(common, "--ticket", "")
    rnd = flag_value(common, "--round", "1")
    return f"{repo}/{ticket}/worker-mutation/{rnd}/{entry_id}"


def run_list(path, common):
    listed = entries(path, MUTATION_KEYS, ("id",))
    outcomes, first_bad = {}, 0
    for entry in listed:
        status, output = run_one(mutation_argv(entry, common))
        outcomes[entry["id"]] = outcome_of(entry["id"], output)
        first_bad = first_bad or status
        if status == INTERRUPTED or status < 0:
            break
    counts = {}
    for entry in listed:
        counts.setdefault(outcomes.get(entry["id"], "not run"), []).append(entry["id"])
    print(
        "\nmutations: "
        + "; ".join(f"{len(v)} {k} ({', '.join(v)})" for k, v in counts.items())
    )
    if "--worker" in common and "--no-ledger" not in common:
        for entry_id in counts.get("green", []):
            print(f"green row: {row_id(common, entry_id)}")
    return first_bad


def run_dispositions(path, common):
    listed = entries(path, DISPOSITION_KEYS, ("id", "disposition", "reason"))
    repo, ticket = flag_value(common, "--repo"), flag_value(common, "--ticket")
    if not repo or not ticket:
        raise BadList("--dispose needs --repo and --ticket")
    first_bad = 0
    for entry in listed:
        argv = [sys.executable, str(LEDGER), "disposition", *common]
        argv += ["--row", row_id(common, entry["id"])]
        argv += ["--disposition", entry["disposition"], "--reason", entry["reason"]]
        if "sha" in entry:
            argv += ["--sha", entry["sha"]]
        status, _ = run_one(argv)
        print(
            f"disposition {entry['id']}: {'recorded' if status == 0 else f'REFUSED (exit {status})'}"
        )
        first_bad = first_bad or status
    return first_bad


def main(argv):
    if len(argv) < 2:
        print(f"witness check: {argv[:1]} needs a list file", file=sys.stderr)
        return 2
    mode, path, common = argv[0], argv[1], argv[2:]
    try:
        return {"--list": run_list, "--dispose": run_dispositions}[mode](path, common)
    except BadList as exc:
        print(f"witness check: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
