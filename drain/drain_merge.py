"""The checks on a PR before it merges: `verify_pr`, CI rerun, visual check. The contract:
`drain/CONTRACT.md`.
"""

import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_seam
import drain_shell
import frontier_fetch
import pr_settle
import pr_tail
import run_hold
import runfile
import scratch_run
import seam_declaration
import tracker_core
import visual
from scratch_run import one_line


def repo_slug(ctx):
    """`owner__name`: the repo as one file-name component."""
    return ctx.repo.replace("/", "__")


def verify_pr(ctx, branch, anchor, kind):
    """The PR's settled view: not draft and CLEAN, waited for rather than
    refused on UNKNOWN or a check still running (`pr_settle.py` has the
    limits), then its closures and the seam."""

    def settle():
        return pr_settle.settle(
            pr_settle.gh_reader(
                branch,
                ctx.repo,
                "number,url,closingIssuesReferences",
                tracker=ctx.tracker,
            ),
            ci=lambda: pr_settle.runs_on_pull_request(ctx.tracker),
            advisory=lambda base: pr_settle.advisory_checks(ctx.tracker, base),
        )

    drain_shell.say_where(
        "step", "PR checks", branch, "checks limit", pr_settle.CHECKS_SECONDS
    )
    try:
        try:
            view = settle()
        except pr_settle.FailedCheckError as exc:
            if not rerun_failed_checks(ctx, branch, exc):
                raise
            view = settle()  # the one re-run is spent: a second red is the PR's
    except pr_settle.SettleError as exc:
        url = (exc.view or {}).get("url")
        raise drain_errors.DrainError(f"{url} {exc}" if url else str(exc)) from exc
    base, spec = drain_config.base_name(ctx), drain_config.spec_of(ctx)
    if view["baseRefName"] != base:
        raise drain_errors.DrainError(
            f"{view['url']} targets {view['baseRefName']}, not {base}: "
            f"`gh pr edit {view['number']} --base {base}`"
        )
    if drain_config.into_spec(ctx):
        # GitHub lists no closing reference on a PR into another branch: the body is the
        # record the integration PR's door and the landed read are taken from
        closed = frontier_fetch.closed_numbers(view["body"])
        try:
            pr_tail.check_door(view["body"], "the PR body")
        except pr_tail.StepError as exc:
            raise drain_errors.DrainError(f"{view['url']} {exc}") from exc
    else:
        closed = {r["number"] for r in view["closingIssuesReferences"]}
    if anchor not in closed:
        raise drain_errors.DrainError(
            f"{view['url']} does not close the anchor #{anchor}"
        )
    if (
        kind == drain_config.SPEC
    ):  # the spec and its slices are one bundle, whatever their number
        foreign = [
            n
            for n in sorted(closed - {anchor})
            if not drain_claims.is_slice_of(ctx, n, anchor)
        ]
        if foreign:
            raise drain_errors.DrainError(
                f"{view['url']} closes "
                + ", ".join(f"#{n}" for n in foreign)
                + f" which is not a slice of spec #{anchor}"
            )
    else:
        spec_line = set() if spec is None or drain_config.into_spec(ctx) else {spec}
        if spec_line - closed:  # a one-slice spec: the slice's PR is the spec's
            raise drain_errors.DrainError(
                f"{view['url']} does not close spec #{spec}, whose only slice is #{anchor}"
            )
        unrecorded = closed - {anchor} - drain_claims.noted(ctx, anchor) - spec_line
        if unrecorded:
            raise drain_errors.DrainError(
                f"{view['url']} closes "
                + ", ".join(f"#{n}" for n in sorted(unrecorded))
                + f" which no {drain_config.BUNDLE_NOTE} comment on #{anchor} names"
            )
        if len(closed - spec_line) > ctx.bundle_max:
            raise drain_errors.DrainError(
                f"{view['url']} closes {len(closed)} tickets, over --bundle-max {ctx.bundle_max}"
            )
    view["closes"] = sorted(closed)
    held = run_hold.reason(view["number"], ctx.repo, ctx.tracker)
    if held:  # asked again at the merge; here so a held PR runs no seam
        raise drain_errors.Deferred(held, view)
    check_merge(ctx, branch, view)
    visual_check(ctx, branch, view)
    return view


# `(repo, head sha)` whose failed checks were re-run: one re-run per head
RERAN_HEADS = set()


RERUN_SETTLE_STATES = {"UNSTABLE", "BLOCKED", "CLEAN"}  # a red check is the only fault
RERUN_WAIT_SECONDS = float(
    os.environ.get("DRAIN_RERUN_WAIT", 120)
)  # how long GitHub may keep showing the failed run; a test sets it low


def rerun_failed_checks(ctx, branch, exc):
    """Re-run the Actions runs behind a failed check, once per head sha (#2403): a
    runner fault (a failed apt fetch) is a red check with no code failure, and
    handing the PR to Chris for it costs a human turn. Then wait until the PR no
    longer reads the old failure, so the caller's settle sees the re-run, not the
    red it replaced. True when a re-run was started; False when the PR has a
    fault besides the red check (a conflict), a failed check has no run to
    re-run, the head was re-run already, or a re-run call failed."""
    runs = exc.failed_runs
    view = exc.view or {}
    key = (ctx.repo, view.get("headRefOid"))
    if (
        not runs
        or not key[1]
        or view.get("mergeStateStatus") not in RERUN_SETTLE_STATES
        or key in RERAN_HEADS  # the worker's retry reads the same red head
    ):
        return False
    read = pr_settle.gh_reader(branch, ctx.repo, tracker=ctx.tracker)
    # `gh run rerun --failed` is refused while the run still has a job going, and
    # `settle` fails on the first red check: wait for the siblings to finish.
    deadline = time.monotonic() + pr_settle.CHECKS_SECONDS

    def unfinished():
        # an advisory job in a run being re-run holds the refusal too
        return pr_settle.classify(
            [
                c
                for c in read()["statusCheckRollup"]
                if pr_settle.check_name(c) not in exc.advisory
                or pr_settle.run_id(c) in runs
            ]
        )[0]

    while unfinished():
        if time.monotonic() >= deadline:
            return False
        time.sleep(pr_settle.POLL_SECONDS)
    try:
        for run_id in runs:
            ctx.tracker.rerun_failed(run_id)
    except tracker_core.TrackerError as err:
        drain_shell.say(
            f"re-run of failed checks refused on {view.get('url') or branch}: {err}"
        )
        return False
    RERAN_HEADS.add(key)  # only a re-run that started is the head's one
    drain_shell.say(
        f"re-ran failed checks on {view.get('url') or branch}: "
        f"run {', '.join(map(str, runs))} ({exc})"
    )
    deadline = time.monotonic() + RERUN_WAIT_SECONDS
    while time.monotonic() < deadline:
        rollup = read()["statusCheckRollup"]
        if not pr_settle.classify(pr_settle.without(rollup, exc.advisory))[1]:
            break
        time.sleep(pr_settle.POLL_SECONDS)
    return True


def merge(ctx, view):
    """`pr_settle.merge` of the verified PR `view`, bound to its head. A live run holding a
    machinery merge (`run_hold`, #2426) is a `Deferred`, as a seam that exits 75 is."""
    n = view["number"]
    try:
        pr_settle.merge(
            pr_settle.gh_reader(n, ctx.repo, tracker=ctx.tracker),
            pr_settle.gh_merger(n, ctx.repo, tracker=ctx.tracker),
            view["headRefOid"],
            ci=lambda: pr_settle.runs_on_pull_request(ctx.tracker),
            advisory=lambda base: pr_settle.advisory_checks(ctx.tracker, base),
            comment=lambda body: ctx.tracker.comment(n, body),
            hold=lambda: run_hold.reason(n, ctx.repo, ctx.tracker),
            merged_prs=ctx.tracker.merged_prs,
        )
    except pr_settle.BusyError as exc:
        raise drain_errors.Deferred(exc.line, view) from exc


def check_merge(ctx, branch, view):
    """`seam` on the PR, then again each time main has moved by the last
    fetch before the merge, as the lane's merge step re-runs on a moved
    base: a check of an older main is no check of the tree the merge
    lands. Main moving under `BASE_CHECKS` checks in a row is a
    `DrainError`. A slice whose repo declares that its CI runs the seam (#2277) merges on
    the checks its head has, with no run here."""
    log = str(Path(ctx.log_dir, f"{branch}-seam.log"))
    if (
        drain_config.into_spec(ctx)
        and view["statusCheckRollup"]
        and seam_declaration.ci_of(ctx.root, ctx.default)[0]
    ):  # a slice in a repo whose CI runs the seam: the settled head's checks are its gate
        drain_shell.say(f"seam: {branch} ran in CI, no rerun")
        return
    drain_shell.say_where(
        "step", "seam", branch, "wall clock", drain_config.WALL_CLOCK_SECONDS
    )
    for _ in range(drain_seam.BASE_CHECKS):
        try:
            checked = drain_seam.seam(
                ctx,
                view["headRefOid"],
                log,
                view["number"],
                view.get("body"),
                branch=branch,
            )
        except drain_errors.Deferred as exc:
            exc.view = view
            raise
        drain_shell.git(["fetch", "-q", "origin"], cwd=ctx.root)
        if drain_shell.git(["rev-parse", ctx.default], cwd=ctx.root) == checked:
            return
    raise drain_errors.DrainError(
        f"{ctx.default} moved under each of {drain_seam.BASE_CHECKS} merge checks of {view['url']}"
    )


def run_shots(ctx, command, rev, head, out, log):
    """The `Visual` command with `{out}` filled in, in a scratch tree of `rev` (with `head`
    merged in when given), its images going to the empty directory `out`. A failed run is a
    `VisualHold`, whatever its exit status: a `DEFER_EXIT` here defers nothing."""
    shutil.rmtree(out, ignore_errors=True)
    # `out` is absolute: the command runs in a scratch tree that is then deleted
    Path(out).mkdir(parents=True)
    try:
        scratch_run.run_in_scratch_tree(
            ctx.root,
            rev,
            command.replace("{out}", shlex.quote(out)),
            log,
            drain_config.WALL_CLOCK_SECONDS,
            head=head,
        )
    except scratch_run.ScratchError as exc:
        raise drain_errors.VisualHold(
            f"the screenshot command failed on the {'PR merged into main' if head else 'base'}: {one_line(exc, 200)}"
        ) from exc


def run_judge(ctx, prompt, log, hold=drain_errors.VisualHold, what=""):
    """A headless judge's answer, its prompt and output kept in `log`. A judge
    that fails or times out raises `hold`, its reason opened with `what`."""
    with Path(log).open("w") as out:
        out.write(prompt + "\n\n--- judge output ---\n")
    try:
        code, text = drain_dispatch.ask_backend(ctx, prompt, log)
    except drain_errors.DrainError as exc:
        raise hold(f"{what}the judge did not answer: {one_line(exc, 150)}") from exc
    if code:
        raise hold(f"{what}the judge exited {code} (log {log})")
    return text


def visual_check(ctx, branch, view):
    """The merge's visual step (#2087), after the seam and before the merge:
    `drain/CONTRACT.md` says what it does. Anything that goes wrong in it, an
    `OSError` included, is a `VisualHold`, never a retry of the worker."""
    try:
        tickets, head = drain_shell.refs(view["closes"]), view["headRefOid"]
        # No fetch: `check_merge` just confirmed this main is the one the seam ran on.
        main = drain_shell.git(["rev-parse", ctx.default], cwd=ctx.root)
        declared, why = seam_declaration.visual_of(ctx.root, main)
        if why:
            raise drain_errors.VisualHold(
                f"the visual declaration cannot be read: {why}"
            )
        if declared is None:
            drain_shell.say(f"visual {tickets}: no visual check declared")
            return
        changed = drain_shell.git(
            ["diff", "--name-only", f"{main}...{head}"], cwd=ctx.root
        ).splitlines()
        if not seam_declaration.visual_touches(declared, changed):
            drain_shell.say(f"visual {tickets}: no visual path touched")
            return
        out = str(Path(ctx.log_dir, "visual", branch).absolute())
        base_dir, head_dir = str(Path(out, "base")), str(Path(out, "head"))
        log = str(Path(ctx.log_dir, f"{repo_slug(ctx)}-{branch}-visual").absolute())
        run_shots(ctx, declared.command, main, None, base_dir, log + "-base.log")
        run_shots(ctx, declared.command, main, head, head_dir, log + "-head.log")
        pairs = visual.pair_up(base_dir, head_dir)
        if not pairs:
            raise drain_errors.VisualHold(
                f"the screenshot command wrote no image (looked in {out})"
            )
        said = {p.name: visual.one_sided(p) for p in pairs}
        both = [p for p in pairs if not said[p.name]]
        if both:
            tickets_text = "\n".join(
                f"#{n}: {drain_dispatch.ticket_text(drain_shell.issue_view(ctx, n, 'body,comments'), drain_config.TICKET_CHARS)}"
                for n in view["closes"]
            )
            prompt = visual.judge_prompt(
                both, tickets_text, visual.what_changed(view.get("body"))
            )
            judged = run_judge(ctx, prompt, log + "-judge.log")
            said.update(visual.verdicts(both, judged))
        lines = [visual.line(p.name, said[p.name]) for p in pairs]
        drain_shell.say(f"visual {tickets}: " + "; ".join(lines))
        try:
            ctx.tracker.comment(
                view["number"],
                "visual check: "
                + "; ".join(lines)
                + f"\nimages: {base_dir} and {head_dir}",
            )
        except tracker_core.TrackerError as exc:
            raise drain_errors.VisualHold(
                f"the verdicts could not be recorded on the PR: {one_line(exc, 150)}"
            ) from exc
        held = [
            x
            for p, x in zip(pairs, lines, strict=True)
            if said[p.name].kind != visual.PASS
        ]
        if held:
            raise drain_errors.VisualHold(
                f"visual check: {len(held)} of {len(pairs)} pairs not a pass, images in "
                f"{base_dir} (main) and {head_dir} (the PR): " + "; ".join(held)
            )
    except drain_errors.VisualHold:
        raise
    except (drain_errors.DrainError, OSError) as exc:
        raise drain_errors.VisualHold(str(exc)) from exc


def worker_done(ctx, branch, pr):
    """`(merge-cleanup's extra arguments, notes)` for the worker of `branch`. A plain
    bundle's worker is a subagent (spec #2583): its clump is marked done in its run file
    first, `pr-up` with the merged PR `pr`, or closed when the bundle closed with none,
    since merge-cleanup refuses a subagent the run file shows working; and its isolation
    worktree is locked, so the run takes `--unlock-agent <agent id>`. A run file that cannot
    be read or written is a note."""
    try:
        worker = drain_claims.subagent_clump(ctx, branch)
        if not worker:
            return [], []
        run_id, clump = worker
        lowest, root = clump["tickets"][0], runfile.env_root()
        if runfile.settled(clump):
            pass
        elif pr:
            if not clump.get("pr_up"):
                runfile.pr_up(run_id, lowest, pr, root)
        else:
            runfile.close(run_id, lowest, "every ticket closed with no PR", root)
    except runfile.RunFileError as exc:
        return [], [f"run file not updated: {one_line(exc, 150)}"]
    if clump.get("backend") == drain_config.AGY:
        return [], []
    return ["--unlock-agent", clump["agent"]], []


def cleanup_line(ctx, branch):
    """The `merge-cleanup` line handed to Chris for `branch`'s workspace: with
    `--unlock-agent <id>` when its worker is a plain bundle's subagent."""
    root = shlex.quote(ctx.root)
    try:
        worker = drain_claims.subagent_clump(ctx, branch)
    except runfile.RunFileError:
        worker = None
    unlock = (
        f"--unlock-agent {worker[1]['agent']} "
        if worker and worker[1].get("backend") != drain_config.AGY
        else ""
    )
    return f"cd {root} && merge-cleanup --repo {root} {unlock}{branch}"


def log_cleanup(ctx, branch, text):
    """`(path, why)`: append one `merge-cleanup` run's whole output to the branch's cleanup
    log. `why` is empty, else why nothing was written."""
    path = Path(ctx.log_dir, f"{repo_slug(ctx)}-{branch}-cleanup.log").absolute()
    try:
        with path.open("a") as out:
            out.write(text)
    except OSError as exc:
        return path, one_line(exc, 150)
    return path, ""


def cleanup_notes(ctx, branch, pr=None):
    """`merge-cleanup`, removing the worker's workspace after `worker_done`; `pr` is the
    merged PR, None when the bundle closed with no PR. A failure is a note, never a reason to
    build again; the run's whole output goes to `log_cleanup`'s file either way."""
    drain_shell.say_where("step", "cleanup", branch)
    extra, notes = worker_done(ctx, branch, pr)
    command = ["merge-cleanup", "--repo", ctx.root, *extra, branch]
    try:
        cleanup = subprocess.run(command, capture_output=True, text=True)
    except OSError as exc:
        said, failed = f"did not start: {exc}\n", f"merge-cleanup: {exc}"
    else:
        said = f"{cleanup.stdout}{cleanup.stderr}exit {cleanup.returncode}\n"
        failed = cleanup.returncode and "merge-cleanup failed: " + one_line(
            cleanup.stderr or cleanup.stdout, 150
        )
    log, unlogged = log_cleanup(ctx, branch, f"$ {shlex.join(command)}\n{said}")
    if failed:
        notes = [*notes, failed if unlogged else f"{failed} (full output: {log})"]
    if unlogged:
        notes = [*notes, f"merge-cleanup's output was not logged: {unlogged}"]
    return notes
