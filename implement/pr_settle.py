#!/usr/bin/env python3
"""`pr_settle.py <pr> --repo <owner/name> [--head <sha>] [--merge]`: wait for a
PR to read CLEAN, then optionally squash-merge it.

One wait for both callers, `drain` and `implement/references/merge.md`,
which used to raise on UNKNOWN and "poll a few seconds" respectively.
Prints one line, `draft=<bool> state=<mergeStateStatus> head=<sha>` (the last
view read, on a failure too; none when no view was read), and exits 0 only on
a PR that is not a draft, reads CLEAN and
(with `--head`) still has that head; with `--merge` it has then been merged,
and a second line `merged=<sha>` names the squash commit (`merged=unread`,
reason on stderr, still exit 0, when GitHub gives none).
`--merge` also reads the body's door line (`door_refusal`, #2424): a PR that
is not two-way is one-way, is not merged and exits 4 (`ONE_WAY_EXIT`), and its
merge is Chris's to run.
`--merge` also asks `run_hold.reason` (#2426): a PR that changes the lane's own
scripts is not merged while a drain or spec run is alive, and exits 75
(`HOLD_EXIT`, the seam's "not now"), so the same line is rerun later.
Exit 1 is a refusal or the UNKNOWN limit, named on stderr with the last state
read; exit 3 (`PENDING_EXIT`) is checks still running when `--checks-seconds`
ran out, none failed, so the caller waits again rather than fixing anything;
exit 2 is a usage error. `--merge` refuses a repo that is not the user's
(`require_own_repo`: the `gh` login or an owner on `common/owners.py`'s
list) and a PR named by anything but its number. The ownership rule's one
owner is the hook (`block-dangerous-git.sh`, which reads this
command line for `pr_settle.py ... --merge` as it does for `gh pr merge`);
this check is the same rule inside the process, for a caller the hook does not
see, drain's own subprocess included.

What it waits for:
- `UNKNOWN` (GitHub still computing), or a non-CLEAN state with no check
  registered yet: re-read for up to 60 s.
- `CLEAN` with no check registered, or with one still running, in a repo
  with a workflow that runs on `pull_request` (#1985): CI has not finished on
  the head, so it is not settled. Either gets the checks wait below (#3072);
  if none registers by its end it fails saying so, never passes. A repo with
  no such workflow accepts CLEAN at once. A workflow lookup that fails counts
  as "has CI" (`runs_on_pull_request`), and is asked again each 60 s of the
  wait. A workflow whose `pull_request` trigger filters out this PR (`paths:`,
  `branches:`) registers no check, so that PR fails at that limit: the ruled
  behaviour, not a bug to route around.
- `UNSTABLE` or `BLOCKED` with a check still running: until the checks finish,
  capped at `--checks-seconds` (default `CHECKS_SECONDS`). CI on these repos
  is GitHub Actions, not local:
  in the 2026-10-08 drain run that handed #755 and #757 over on UNSTABLE, the
  `gate (check)` job ran about 7 minutes (#755: 17:00:33 to 17:07:18) and
  drain read UNSTABLE at 17:01:42, while it was still running. The default
  covers a 22-minute CI.
- A "Base branch was modified" refusal at `gh pr merge`: re-settled and
  retried, up to 3 times.

A cancelled check run with a later passing run of the same check on the head
is not a failed check (`superseded`).

A check the PR's base branch declares advisory (`- **Advisory checks**:` in
its `AGENTS.md` § End-to-end seam, `advisory_checks`) is not waited on and
not a failed check, an UNSTABLE from such checks alone merges as CLEAN does,
and `--merge` names a red one in a PR comment (#2888).

It does not wait for a failed check, a draft, a closed or merged PR, or any
state but the three above (`BEHIND`, `DIRTY`, ...): nothing waited on resolves
those, even with a check running.
"""

import argparse
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import run_hold

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import owners
import tracker as issue_tracker
import tracker_core

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
from frontier import visible
from seam_declaration import advisory_in

UNKNOWN_SECONDS = 60
CHECKS_SECONDS = 30 * 60  # penpa-edit CI runs 13-22 min; the 2026-10-08 gate ran 7
PENDING_EXIT = 3  # checks still running at the limit: not a refusal, wait again
ONE_WAY_EXIT = 4  # no two-way door line: not a failure, the merge is Chris's
HOLD_EXIT = 75  # a live run holds the merge: not a failure, merge later (#2426)
ONE_WAY = "one-way door:"  # opens every `OneWayError` message
DOOR_LINE = re.compile(r"^Door:(.*)$")
TWO_WAY = re.compile(r"\s*two-way\s*(:.*)?")
SPEC_BRANCH = re.compile(r"spec-\d+")  # a spec's integration branch (#2503)
MERGE_RETRIES = 3
POLL_SECONDS = float(os.environ.get("PR_SETTLE_POLL", 5))  # a test sets it to 0
BASE_MODIFIED = "Base branch was modified"
FIELDS = "isDraft,mergeStateStatus,headRefOid,state,statusCheckRollup,body,baseRefName,headRefName"
# A completed CheckRun's conclusions that are not failures. Anything else, a
# value this table has never seen included, is a failure, never a pass.
PASSING = {"SUCCESS", "NEUTRAL", "SKIPPED"}
FAILING_CONTEXT = {"FAILURE", "ERROR"}
PENDING_CONTEXT = {"PENDING", "EXPECTED"}
# The only states a wait can change: GitHub still computing, or checks pending.
WAITED = {"UNKNOWN", "UNSTABLE", "BLOCKED"}


class SettleError(Exception):
    """The PR did not settle; the message names the last state read."""

    def __init__(self, message, view=None):
        super().__init__(message)
        self.view = view


class FailedCheckError(SettleError):
    """A check completed badly and nothing else is wrong yet. `failed_runs` is
    the Actions run ids behind the failed checks (`failed_run_ids`), what a
    caller that re-runs a failed job needs."""

    def __init__(self, message, view=None, failed_runs=(), advisory=()):
        super().__init__(message, view)
        self.failed_runs = list(failed_runs)
        self.advisory = set(advisory)  # the names left out of the judgement


class PendingError(SettleError):
    """The wait's limit ran out with checks still running and none failed: the
    PR may yet settle, so the CLI gives it `PENDING_EXIT`, not exit 1."""


class OneWayError(SettleError):
    """The PR's body does not call it two-way, so `merge` leaves it to Chris."""


class BusyError(SettleError):
    """A live drain or spec run holds this merge; `line` says which and why."""

    def __init__(self, line, view=None):
        super().__init__(f"deferred: {line}", view)
        self.line = line


def door_values(body):
    """Values after `Door:` on visible lines, comments stripped."""
    text = re.sub(r"<!--.*?(-->|\Z)", "", body or "", flags=re.DOTALL)
    return [
        m.group(1) for _, ln in visible(text.splitlines()) if (m := DOOR_LINE.match(ln))
    ]


def door_refusal(body):
    """Why the PR body `body` keeps this process from merging, else `None`
    (#2424). Only a body with a `Door: two-way` line, and no `Door:` line of
    any other value, is two-way; a missing line counts as one-way. Only the
    value is read: the reason after it is prose. A line in a fence, a quote,
    an indented block or an HTML comment says nothing."""
    values = door_values(body)
    if not values:
        return f"{ONE_WAY} the PR body has no `Door:` line"
    for value in values:
        if not TWO_WAY.fullmatch(value):
            return f"{ONE_WAY} the PR body says `Door:{value.rstrip()}`"
    return None


def merge_refusal(view, merged_prs):
    """Why the settled `view` is not merged by this process, else `None`: its door
    (`door_refusal`), unless its base is a spec integration branch, and, for the
    integration PR itself (head `spec-<p>`), a two-way line over a slice PR that
    was not two-way (#2503)."""
    if SPEC_BRANCH.fullmatch(view.get("baseRefName") or ""):
        return None
    refused = door_refusal(view["body"])
    branch = view.get("headRefName") or ""
    if refused or not SPEC_BRANCH.fullmatch(branch):
        return refused
    held = [p["number"] for p in merged_prs(branch) if door_refusal(p["body"])]
    if held:
        slices = ", ".join(f"#{n}" for n in held)
        return (
            f"{ONE_WAY} the PR body says `Door: two-way`, but slice PR {slices} "
            f"merged into {branch} did not"
        )
    return None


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


def line(view):
    return f"draft={str(bool(view['isDraft'])).lower()} state={view['mergeStateStatus']} head={view['headRefOid']}"


def merge_commit_sha(read, sleep=time.sleep, poll=POLL_SECONDS):
    """The merged PR's squash commit sha, from `read()` (a `gh pr view` with
    `mergeCommit`), re-read `MERGE_RETRIES` times while GitHub has none yet.
    Raises `SettleError` naming why when it cannot be read: an absent sha is
    never printed as one."""
    why = "gh pr view returned no mergeCommit"
    for attempt in range(MERGE_RETRIES + 1):
        if attempt:
            sleep(poll)
        try:
            commit = read().get("mergeCommit")
        except SettleError as exc:
            why = str(exc)
            continue
        oid = commit.get("oid") if isinstance(commit, dict) else None
        if isinstance(oid, str) and oid:
            return oid
    raise SettleError(why)


def print_merge_sha(pr, repo):
    """The line after a merge: `merged=<sha>`, or `merged=unread` with the
    reason on stderr. The exit status stays 0 either way: the PR is merged, and
    a failure status would read as one that was not."""
    try:
        sha = merge_commit_sha(gh_reader(pr, repo, "mergeCommit"))
    except SettleError as exc:
        print("merged=unread")
        print(
            f"pr-settle: {pr}: merged, but its mergeCommit was not read ({exc}); "
            f"read it with `gh pr view {pr} --repo {repo} --json mergeCommit`",
            file=sys.stderr,
        )
        return
    print(f"merged={sha}")


def settle(
    read,
    head=None,
    sleep=time.sleep,
    now=time.monotonic,
    poll=POLL_SECONDS,
    *,
    ci,
    advisory,
    checks_seconds=CHECKS_SECONDS,
):
    """Re-read `read()` (a `gh pr view` as a dict) until the PR is CLEAN and
    return that view, or raise `SettleError` on a limit or a refusal. With
    `head`, a PR whose head is another sha is refused too. `ci()` says whether
    the repo runs workflows on `pull_request`: when it does, a CLEAN read with
    no check registered, or one still running, is waited on (#1985). Required,
    so no caller opts out by omission; asked only on such a read, and a yes, which
    may be a lookup that failed, again after `UNKNOWN_SECONDS`. `checks_seconds`
    (default `CHECKS_SECONDS`) is how long pending checks are waited on, and a
    first check to register; pending past it raises `PendingError`.

    `advisory(base)` is the set of check names the base branch declares
    advisory (`advisory_checks`; what that excuses is in the module docstring),
    asked once per base and only when a check is registered. The view returned
    names the red ones in `advisoryRed`."""
    start = quiet_since = now()
    asked = None  # (when, answer) of the last `ci()`
    declared = {}

    def has_ci():
        nonlocal asked
        if asked is None or (asked[1] and now() - asked[0] >= UNKNOWN_SECONDS):
            asked = now(), ci()
        return asked[1]

    while True:
        view = read()
        missing = [k for k in FIELDS.split(",") if k not in view]
        if missing:  # an answer without a field is not a CLEAN one
            raise SettleError(f"gh pr view returned no {', '.join(missing)}", view)
        state = view["mergeStateStatus"]
        if view["state"] != "OPEN":
            raise SettleError(f"is {view['state']}", view)
        if view["isDraft"]:
            raise SettleError("is still a draft", view)
        rollup, base = view["statusCheckRollup"], view["baseRefName"]
        if rollup and base not in declared:
            declared[base] = advisory(base)
        names = declared.get(base, set())
        gating = without(rollup, names)
        pending, failed = classify(gating)
        if failed:
            raise FailedCheckError(
                f"has a failed check: {', '.join(failed)} (state {state})",
                view,
                failed_run_ids(gating),
                names,
            )
        if head and view["headRefOid"] != head:
            raise SettleError(f"head moved from {head} to {view['headRefOid']}", view)
        late, red = classify([c for c in rollup if check_name(c) in names])
        passable = state == "CLEAN" or (
            state == "UNSTABLE" and bool(late or red) and not pending
        )
        if passable and not ((pending or not gating) and has_ci()):
            view["advisoryRed"] = red
            return view
        if not passable and state not in WAITED:
            raise SettleError(f"is {state}, not CLEAN", view)
        t = now()
        if pending and state != "UNKNOWN":
            quiet_since = t
            if t - start >= checks_seconds:
                raise PendingError(
                    f"is {state} with {', '.join(pending)} still pending after "
                    f"{checks_seconds:g} s, not {'settled' if state == 'CLEAN' else 'CLEAN'}",
                    view,
                )
        elif state == "UNKNOWN" or not gating:
            if passable:  # the repo has, or may have, a pull_request workflow
                quiet_since = t  # this wait is no part of a later UNKNOWN's 60 s
                if t - start >= checks_seconds:
                    ignored = ", ".join(sorted({check_name(c) for c in rollup}))
                    which = "gating check" if ignored else "check"
                    said = f" (advisory, not counted: {ignored})" if ignored else ""
                    raise SettleError(
                        f"is {state} but no {which} registered on head "
                        f"{view['headRefOid']}{said} after "
                        f"{checks_seconds:g} s; the repo's workflows run on pull_request, "
                        "or could not be read",
                        view,
                    )
            elif t - quiet_since >= UNKNOWN_SECONDS:
                raise SettleError(
                    f"is {state} after {UNKNOWN_SECONDS} s, not CLEAN", view
                )
        else:  # every check is in and passed, and the state is still not CLEAN: waiting changes nothing
            raise SettleError(f"is {state}, not CLEAN", view)
        sleep(poll)


def merge(
    read,
    gh_merge,
    head,
    sleep=time.sleep,
    now=time.monotonic,
    poll=POLL_SECONDS,
    *,
    ci,
    advisory,
    comment,
    hold,
    checks_seconds=CHECKS_SECONDS,
    merged_prs,
):
    """Settle, then `gh_merge(head)` -> `(exit code, output)`; a "Base branch
    was modified" refusal settles again and retries, up to `MERGE_RETRIES`
    times. The merge is bound to `head`: a PR whose head moved is refused.
    A settled view whose body is not two-way raises `OneWayError` (#2424), except
    a PR into a spec integration branch, which deploys nothing: the door is held
    on the integration PR, which also raises when its body says two-way over a
    slice PR that was not (`merged_prs(branch)` -> `[{number, body}]`, #2503).
    A merge over a red advisory check names it through `comment(body)`, a PR
    comment (#2888). One `hold()` gives a reason to wait on raises `BusyError`
    (#2426), asked before each attempt."""
    refusal = ""
    for _attempt in range(MERGE_RETRIES + 1):
        view = settle(
            read,
            head=head,
            sleep=sleep,
            now=now,
            poll=poll,
            ci=ci,
            advisory=advisory,
            checks_seconds=checks_seconds,
        )
        refused = merge_refusal(view, merged_prs)
        if refused:
            raise OneWayError(refused, view)
        busy = hold()
        if busy:
            raise BusyError(busy, view)
        code, text = gh_merge(head)
        if code == 0:
            name_red_advisory(view["advisoryRed"], comment)
            return view
        refusal = text.strip()
        if BASE_MODIFIED not in refusal:
            raise SettleError(f"gh pr merge failed: {refusal}", view)
        sleep(poll)
    raise SettleError(f"gh pr merge refused {MERGE_RETRIES + 1} times: {refusal}")


def name_red_advisory(red, comment):
    """Post the red advisory checks `red` on the merged PR. A post that fails is
    said on stderr and not raised: the PR is already merged."""
    if not red:
        return
    named = ", ".join(f"`{name}`" for name in red)
    body = (
        f"Merged with red advisory check(s): {named}. `AGENTS.md` § End-to-end "
        "seam declares them advisory, so they did not gate the merge."
    )
    try:
        comment(body)
    except tracker_core.TrackerError as exc:
        print(
            f"pr-settle: merged, but the comment naming red {named} was not posted: "
            f"{' '.join(str(exc).split())[-150:]}",
            file=sys.stderr,
        )


def gh_reader(pr, repo, extra="", tracker=None):
    """A `read()` for `settle`; `extra` names further `--json` fields a caller
    wants on the view it gets back. `tracker` is the issue module's adapter for
    `repo`, the `gh` one unless a test passes the in-memory one."""
    fields = FIELDS + ("," + extra if extra else "")
    tracker = tracker or issue_tracker.GhTracker(repo)

    def read():
        try:
            return tracker.pr_view(pr, fields)
        except tracker_core.TrackerError as exc:
            raise SettleError(f"gh pr view failed: {exc}") from exc

    return read


def gh_merger(pr, repo, tracker=None):
    """A `gh_merge(head)` for `merge`: squash-merge PR `pr` of `repo` only if its head is still
    `head`, as `(0, "")` when it merged and `(1, <gh's refusal>)` when it did not, since `merge`
    reads the refusal's text for GitHub's "Base branch was modified"."""
    tracker = tracker or issue_tracker.GhTracker(repo)

    def do(head):
        try:
            tracker.merge(pr, head)
        except tracker_core.TrackerError as exc:
            return 1, str(exc)
        return 0, ""

    return do


def require_own_repo(repo, tracker=None):
    """`--merge` runs `gh pr merge` inside this process, where the ownership
    hook (`flow/claude/hooks/block-dangerous-git.sh`, which reads a command
    line for the words `gh pr merge`) cannot see it. So the same rule is kept
    here, failing closed: a repo whose owner is neither the `gh` login nor on
    the owned-owners list (`common/owners.py`), a login `gh` cannot give, or a
    list that cannot be read, is not merged."""
    try:
        login = (tracker or issue_tracker.GhTracker(repo)).viewer_login()
    except tracker_core.TrackerError as exc:
        raise SettleError(
            f"refusing to merge: could not read the gh login ({exc})"
        ) from exc
    owner = repo.split("/")[0] if repo.count("/") == 1 else ""
    try:
        owned = owners.is_owned(owner, login)
    except owners.OwnersError as exc:
        raise SettleError(f"refusing to merge {repo}: {exc}") from exc
    if not owned:
        raise SettleError(
            f"refusing to merge {repo}: owner {owner or '?'} is not the gh login {login} "
            "nor on the owned-owners list; that merge is the owner's to run"
        )


def positive_seconds(text):
    """An argparse type: a finite number above zero. `nan` never reads as past
    the limit and a value at or below zero would read as past it on the first
    pending read, so either is a usage error (exit 2), never a wait."""
    try:
        value = float(text)
    except ValueError:
        value = float("nan")
    if not (0 < value < float("inf")):
        raise argparse.ArgumentTypeError(f"{text!r} is not a finite number above 0")
    return value


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pr")
    ap.add_argument("--repo", required=True)
    ap.add_argument(
        "--head", help="the sha the PR must still have (required with --merge)"
    )
    ap.add_argument("--merge", action="store_true", help="squash-merge once CLEAN")
    ap.add_argument(
        "--checks-seconds",
        type=positive_seconds,
        default=CHECKS_SECONDS,
        help=f"how long to wait for running checks (default {CHECKS_SECONDS}); "
        f"past it, exit {PENDING_EXIT}",
    )
    args = ap.parse_args(argv)
    if args.merge and not args.pr.isdigit():
        ap.error(
            "--merge takes the PR's number: a URL or branch names its own repo, past the ownership check"
        )
    if args.merge and not args.head:
        ap.error(
            "--merge needs --head <sha>: the merge is bound to the head the seam ran on"
        )
    read = gh_reader(args.pr, args.repo)
    gh = issue_tracker.GhTracker(args.repo)

    def ci():
        return runs_on_pull_request(gh)

    def advisory(base):
        return advisory_checks(gh, base)

    last = {}

    def tracked():
        last.clear()
        last.update(read())
        return last

    try:
        if args.merge:
            require_own_repo(args.repo)
            view = merge(
                tracked,
                gh_merger(args.pr, args.repo),
                args.head,
                poll=POLL_SECONDS,
                ci=ci,
                advisory=advisory,
                comment=lambda body: gh.comment(args.pr, body),
                hold=lambda: run_hold.reason(int(args.pr), args.repo),
                checks_seconds=args.checks_seconds,
                merged_prs=gh.merged_prs,
            )
        else:
            view = settle(
                tracked,
                head=args.head,
                poll=POLL_SECONDS,
                ci=ci,
                advisory=advisory,
                checks_seconds=args.checks_seconds,
            )
    except SettleError as exc:
        shown = exc.view or last
        if shown.get("mergeStateStatus"):
            print(line(shown))
        print(f"pr-settle: {args.pr}: {exc}", file=sys.stderr)
        if isinstance(exc, OneWayError):
            return ONE_WAY_EXIT
        if isinstance(exc, BusyError):
            return HOLD_EXIT
        return PENDING_EXIT if isinstance(exc, PendingError) else 1
    print(line(view))
    if args.merge:
        print_merge_sha(args.pr, args.repo)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
