"""How a PR's check rollup reads: which checks are pending or failed, which are
advisory, and whether the repo has CI at all. `pr_settle.settle` asks them.

A cancelled check run with a later passing run of the same check on the head
is not a failed check (`superseded`).

A check the PR's base branch declares advisory (`- **Advisory checks**:` in
its `AGENTS.md` § End-to-end seam, `advisory_checks`) is not waited on and
not a failed check, an UNSTABLE from such checks alone merges as CLEAN does,
and `--merge` names a red one in a PR comment (#2888).
"""

import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import tracker_core

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
from seam_declaration import advisory_in

# A completed CheckRun's conclusions that are not failures. Anything else, a
# value this table has never seen included, is a failure, never a pass.
PASSING = {"SUCCESS", "NEUTRAL", "SKIPPED"}
FAILING_CONTEXT = {"FAILURE", "ERROR"}
PENDING_CONTEXT = {"PENDING", "EXPECTED"}


def identity_and_end(check):
    """`((name, workflow), completion time)` of a completed check run, or None
    when any of the three is absent or unreadable."""
    name, workflow = check.get("name"), check.get("workflowName")
    if check.get("status") != "COMPLETED" or not name or not workflow:
        return None
    try:
        end = datetime.fromisoformat(check.get("completedAt") or "")
    except ValueError:
        return None
    if end.year == 1 or end.tzinfo is None:  # GitHub's zero time, or no zone
        return None
    return (name, workflow), end


def superseded(check, rollup):
    """Whether `check` was cancelled and the same check (name and workflow) has
    a passing run on this head that completed later (#2376). Who cancelled it
    is not judged. A field either run lacks reads as not superseded."""
    mine = identity_and_end(check)
    if check.get("conclusion") != "CANCELLED" or mine is None:
        return False
    identity, end = mine
    for other in rollup:
        theirs = identity_and_end(other)
        if theirs is None or other.get("conclusion") not in PASSING:
            continue
        their_identity, their_end = theirs
        if their_identity == identity and their_end > end:
            return True
    return False


def check_name(check):
    return check.get("name") or check.get("context") or "?"


def without(rollup, advisory):
    """`rollup` with the checks named in `advisory` left out."""
    return [c for c in rollup if check_name(c) not in advisory]


def advisory_checks(tracker, base):
    """The check names `tracker`'s repo declares advisory in `AGENTS.md` as
    committed on the PR's base branch `base`, which the PR cannot edit (#2888).
    A file or line that cannot be read makes no check advisory, said on stderr:
    every check is then waited on, which is the strict answer."""
    try:
        text = tracker.file_text("AGENTS.md", base)
    except tracker_core.TrackerError as exc:
        names, why = (), f"AGENTS.md on {base} could not be read ({exc})"
    else:
        names, why = advisory_in(text or "")
    if why:
        print(f"pr-settle: no check is treated as advisory: {why}", file=sys.stderr)
    return set(names)


def classify_checks(rollup):
    """`(pending, failed)`: the check objects still running and those that
    completed badly, read from a `statusCheckRollup`. A cancelled check run
    that a later passing run supersedes (`superseded`) is in neither. The one
    place that rule lives: `classify` and `failed_run_ids` derive from it."""
    pending, failed = [], []
    for check in rollup:
        if check.get("__typename") == "StatusContext" or (
            "state" in check and "status" not in check
        ):
            state = check.get("state")
            if state in FAILING_CONTEXT:
                failed.append(check)
            elif state in PENDING_CONTEXT:
                pending.append(check)
            elif (
                state != "SUCCESS"
            ):  # a state this table has never seen is a failure, as for a CheckRun
                failed.append(check)
            continue
        if check.get("status") != "COMPLETED":
            pending.append(check)
        elif check.get("conclusion") not in PASSING and not superseded(check, rollup):
            failed.append(check)
    return pending, failed


def classify(rollup):
    """`(pending, failed)`: the names of `classify_checks`' two lists."""
    pending, failed = classify_checks(rollup)
    return [check_name(c) for c in pending], [check_name(c) for c in failed]


RUN_URL = re.compile(r"/actions/runs/(\d+)(?:/|$)")


def run_id(check):
    """The Actions run id in `check`'s URL, or None."""
    match = RUN_URL.search(check.get("detailsUrl") or "")
    return int(match.group(1)) if match else None


def failed_run_ids(rollup):
    """The Actions run ids behind the failed checks of `classify_checks`, each
    once, in order; empty when any failed check has no run URL (a commit
    status, an external app), since re-running the others cannot make the PR
    pass."""
    ids = []
    for check in classify_checks(rollup)[1]:
        found = run_id(check)
        if found is None:
            return []
        if found not in ids:
            ids.append(found)
    return ids


PULL_REQUEST_TRIGGER = re.compile(r"(?<![\w-])pull_request(?:_target)?(?![\w-])")
ON_KEY = re.compile(r"""^["']?on["']?\s*:""")


def trigger_block(text):
    """The workflow's top-level `on:` entry as one string, comments removed: the key's own line
    and every following line indented or blank, up to the next top-level key. `""` when there is
    no `on:`. A `pull_request` in a job's `if:` is not in it."""
    block, inside = [], False
    for ln in text.splitlines():
        if ON_KEY.match(ln):
            inside = True
        elif inside and ln.strip() and not ln[0].isspace() and not ln.startswith("#"):
            break
        if inside:
            block.append(ln.split("#", 1)[0])
    return "\n".join(block)


def runs_on_pull_request(tracker):
    """Whether any workflow of `tracker`'s repo is triggered by `pull_request` (or
    `pull_request_target`) in its `on:` block. Fails closed: a lookup that cannot answer is
    True, since an unreadable answer must never read as "no CI"."""
    try:
        texts = tracker.workflow_texts()
    except tracker_core.TrackerError:
        return True
    return any(PULL_REQUEST_TRIGGER.search(trigger_block(text)) for text in texts)
