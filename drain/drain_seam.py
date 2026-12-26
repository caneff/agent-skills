import contextlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_dispatch
import drain_errors
import drain_shell
import extra_runs
import main_red
import scratch_run
import seam_declaration
import seam_gate
import tracker_core
from scratch_run import one_line
from selector_check import UNDECLARED


def run_in_scratch_tree(ctx, cmd, log, head, main):
    """`scratch_run.run_in_scratch_tree` on `main` with `head` merged in, under
    the worker's wall clock. The command exiting `DEFER_EXIT` is a `Deferred`
    carrying the log's last line; a failure with an exit code is a `SeamRed`
    once the command started and a `Hold` before, since no push of the worker's
    fixes a command that never ran; any other failure is a `DrainError`."""
    try:
        scratch_run.run_in_scratch_tree(
            ctx.root, main, cmd, log, drain_config.WALL_CLOCK_SECONDS, head=head
        )
    except scratch_run.ScratchError as exc:
        if exc.code == DEFER_EXIT:
            raise drain_errors.Deferred(last_line(log)) from None
        if exc.code is not None and started(log):
            raise drain_errors.SeamRed(str(exc)) from None
        if exc.code is not None:
            # no `RUNNING` line: the command never started (the resolver refused, or
            # the log is unreadable), so a push of the worker's is not awaited
            raise drain_errors.Hold(str(exc)) from None
        raise drain_errors.DrainError(str(exc)) from None


def started(log):
    try:
        with Path(log).open(errors="replace") as f:
            return any(x.startswith(RUNNING) for x in f.read().splitlines())
    except OSError:
        return False


def last_line(log):
    try:
        with Path(log).open(errors="replace") as f:
            lines = f.read().splitlines()
    except OSError as exc:
        return f"the seam exited {DEFER_EXIT}; its log could not be read ({one_line(exc, 150)})"
    start = max((i for i, x in enumerate(lines) if x.startswith(RUNNING)), default=-1)
    said = [x for x in lines[start + 1 :] if x.strip()]
    return (
        one_line(said[-1], 200)
        if said
        else f"the seam exited {DEFER_EXIT} with no output"
    )


SELECTOR_CHECK = str(
    Path(__file__).absolute().parent / ".." / "implement" / "selector_check.py"
)
RUNNING = "per-change command: "


# `tests/all.sh`'s `linked_cap`, the width an undeclared run in a linked
# worktree gets. A test holds the two equal.
SEAM_JOBS = 4
# The seam exit that defers a PR instead of failing it: sysexits.h's `EX_TEMPFAIL`,
# "try again later". `drain/SKILL.md` § The seam's exit codes states it for the repos
# that declare a seam; every other non-zero exit is a failed build.
DEFER_EXIT = drain_config.DEFER_EXIT
DEFERRED_NOTE = "deferred:"
SEAM_RUN_AT = re.compile(r"^Seam run at:(.*)$", re.MULTILINE)
SEAM_RUN_SHA = re.compile(r" ([0-9a-f]{40})\s*")


def seam_jobs():
    try:
        asked = int(os.environ.get("TESTS_JOBS", ""))
    except ValueError:
        return SEAM_JOBS
    return asked if 0 < asked < SEAM_JOBS else SEAM_JOBS


def worker_ran_on(body):
    """The full sha every `Seam run at:` line of the PR body names, else
    `None`: no line, any line that is not a bare full sha (even beside a valid one),
    or two lines naming different shas is no green run."""
    found = [SEAM_RUN_SHA.fullmatch(x) for x in SEAM_RUN_AT.findall(body or "")]
    shas = {m.group(1) for m in found if m}
    return shas.pop() if len(shas) == 1 and all(found) else None


def worker_run_stands(ctx, head, body, main):
    """Whether the worker's green run is the merge's (`implement/references/merge-seam.md`):
    the body's `Seam run at:` sha is `head`, the PR leaves its seam section's gate text alone,
    and `main`'s section resolves a command. Where main is now is not asked: what two PRs
    break together is the nightly backstop's to report. A check that cannot answer is a no."""
    if worker_ran_on(body) != head:
        return False
    tool, root = [sys.executable, SELECTOR_CHECK], ["--root", ctx.root]
    revs = ["--base-rev", main, "--head-rev", head]
    same = subprocess.run(
        [*tool, "seam-section", *root, *revs], capture_output=True, text=True
    )
    if same.returncode or same.stdout.strip() != "same":
        return False
    return not subprocess.run(
        [*tool, "command", *root, "--rev", main], capture_output=True
    ).returncode


def seam(ctx, head, log, pr, body, branch):
    """What the merge owes the seam (`drain/CONTRACT.md`): nothing when
    `worker_run_stands`, else the per-change command once, on the PR head merged
    into current main. The command's own exit status is what comes out, never the
    `selector:` comment's. Then each extra run owed runs, but one the PR body
    vouches for beside a worker's run that stands. A slice under a declared `Slice`
    scope runs that command, and owes its extra runs to the integration PR."""
    drain_shell.git(["fetch", "-q", "origin"], cwd=ctx.root)
    main = drain_shell.git(["rev-parse", ctx.default], cwd=ctx.root)
    # the commands run in the scratch tree, not in drain's cwd
    log = str(Path(log).absolute())
    stem = str(Path(log).with_suffix(""))
    scope = slice_command(ctx, main)
    stands = worker_run_stands(ctx, head, body, main)
    if stands:
        drain_shell.say(f"seam: the worker's green run at {head} stands")
    else:
        per_change_run(ctx, head, main, log, pr, branch, scope)
    owed = (
        []
        if scope
        else extra_runs_owed(ctx, main, head, body, stem + "-extra-judge.log")
    )
    for i, command in enumerate(owed, 1):
        counts = vouched(ctx, main, head, command, body) if stands else None
        if counts:
            drain_shell.say(f"extra run not repeated: {command} ({counts} at {head})")
        else:
            extra_run(ctx, head, main, command, f"{stem}-extra-{i}.log", pr)


def slice_command(ctx, main):
    """The `Slice` command `main`'s section declares when the PR merges into a
    spec's branch, a `--changed <ref>` in it pointed at that branch, else `None`.
    A line that names no one command, or a section that cannot be read, is a
    `Hold`."""
    if not drain_config.into_spec(ctx):
        return None
    command, why = seam_declaration.slice_scope(ctx.root, main, ctx.default)
    if why:
        raise drain_errors.Hold(f"seam: the slice command is refused: {why}")
    return command


def per_change_run(ctx, head, main, log, pr, branch, scope):
    """The per-change command, or the slice's `scope` in its place, on `head`
    merged into `main`, read from `main`'s section so a PR that edits it does not
    choose its own gate."""
    state = shlex.quote(str(Path(log).with_suffix("")) + "-selector.json")
    tool = (
        f"{shlex.quote(sys.executable)} {shlex.quote(os.path.normpath(SELECTOR_CHECK))}"
    )
    base = f"--root . --rev {shlex.quote(main)}"
    # not `command --slice`, which prints no command under a declared CI
    resolve = f"cmd=$({tool} command {base}) || exit 1"
    if scope:
        resolve = f"cmd={shlex.quote(scope)}"
        if seam_declaration.unnarrowable(scope, ctx.default):
            drain_shell.say(
                f"seam: `{scope}` has no `--changed <ref>`, so it runs as "
                f"declared, not against {ctx.default}"
            )
        base += f" --slice --base {shlex.quote(ctx.default)}"
    cmd = (
        f"export TESTS_JOBS={seam_jobs()}; {resolve}; "
        f"{tool} list {base} --state {state}; listed=$?; "
        f"printf '{RUNNING}%s\\n' \"$cmd\"; "
        'sh -c "$cmd"; ran=$?; '
        # A deferral's last line is read as the run's own (`last_line`), and
        # merges nothing: it posts no comment.
        f'if [ "$listed" = 0 ] && [ "$ran" != {DEFER_EXIT} ]; then '
        f"{tool} comment {base} --state {state} --pr {pr} "
        f"--repo {shlex.quote(ctx.repo)}; fi; "
        'exit "$ran"'
    )
    with live_gate_watch(log, branch):
        run_on_merged(ctx, "seam", cmd, log, head, main)


LIVE_GATE_LOOK_SECONDS = 1.0


@contextlib.contextmanager
def live_gate_watch(log, branch):
    """While the run inside runs, look at its `log` every second and write
    `step: live gate` once, the first time the command's own output has a
    line starting `live gate`. A gate that ran inside the last second is
    named as the run returns. The first look waits a second, since the run
    removes an earlier run's log before it starts."""
    done, said = threading.Event(), threading.Event()

    def say_once():
        if not said.is_set() and live_gate_ran(log):
            said.set()
            drain_shell.say_where("step", "live gate", branch)

    def look():
        while not done.wait(LIVE_GATE_LOOK_SECONDS) and not said.is_set():
            say_once()

    watcher = threading.Thread(target=look, daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join()
        say_once()


def live_gate_ran(log):
    try:
        text = Path(log).read_text(errors="replace")
    except OSError:
        return False
    return any(x.lower().startswith("live gate") for x in text.splitlines())


def run_on_merged(ctx, what, cmd, log, head, main):
    """`cmd` on `head` merged into `main` (`run_in_scratch_tree`), its failure
    named as `what`'s. A failed run's log is kept (`keep_red_log`)."""
    with contextlib.suppress(FileNotFoundError):
        # a conflict writes no log, and an earlier drain's must not answer for it
        Path(log).unlink()
    try:
        run_in_scratch_tree(ctx, cmd, log, head, main)
    except drain_errors.SeamRed as exc:
        said = f"{what} {kept_failure(exc, log)} on the PR merged into main"
        split, *found = against_main(ctx, log, head, main)
        raise drain_errors.SeamRed(
            f"{said}; {split}" if split else said, *found
        ) from exc
    except drain_errors.DrainError as exc:
        hold = isinstance(exc, drain_errors.Hold)
        raise (drain_errors.Hold if hold else drain_errors.DrainError)(
            f"{what} {kept_failure(exc, log)} on the PR merged into main"
        ) from exc


def kept_failure(exc, log):
    kept = keep_red_log(log)
    return seam_failure(kept) or str(exc).replace(log, kept)


def keep_red_log(log):
    """A copy of the failed run's `log` as `<stem>-red-<k>.log`, the first `k`
    not taken, so no later run of this branch overwrites it. `log` itself when
    there is none to copy (a merge conflict) or the copy fails, which is said and
    never replaces the run's own failure."""
    stem, k = Path(log).with_suffix(""), 1
    while (kept := Path(f"{stem}-red-{k}.log")).exists():
        k += 1
    try:
        shutil.copyfile(log, kept)
    except FileNotFoundError:
        return log
    except OSError as exc:
        drain_shell.say(f"seam failed: log not kept: {one_line(exc, 150)}")
        return log
    drain_shell.say(f"seam failed: log kept at {kept}")
    return str(kept)


def against_main(ctx, log, head, main):
    """`main_red.compare` for the red run `log` holds, `("",)` when no command got
    as far as running (no `RUNNING` line): the failure is then not the command's."""
    try:
        text = Path(log).read_text(errors="replace")
    except OSError as exc:
        return (f"main not checked: {one_line(exc, 150)}",)
    lines = text.split("\n")
    start = max((i for i, x in enumerate(lines) if x.startswith(RUNNING)), default=None)
    if start is None:
        return ("",)
    command = lines[start][len(RUNNING) :]
    env = f"export TESTS_JOBS={seam_jobs()}; "
    drain_shell.say(f"seam red: running `{command}` on {ctx.default} to compare")
    return main_red.compare(
        ctx.root,
        main,
        head,
        command,
        "\n".join(lines[start + 1 :]),
        str(Path(log).with_suffix("")) + "-main.log",
        drain_config.WALL_CLOCK_SECONDS,
        env,
    )


def extra_runs_owed(ctx, main, head, body, log):
    """The extra-run commands the PR owes: those a headless judge reads its diff as
    triggering in `main`'s seam section (`extra_runs.py`), and those the PR `body`
    reports; `[]` with no judge asked when the section names none. An unreadable
    section, or a judge that fails or answers unreadably, is a `Hold`, never "none
    triggered"."""
    text, why = seam_declaration.agents_text(ctx.root, main)
    section = None if why else seam_gate.seam_section(text)
    if section is None:
        raise drain_errors.Hold(
            f"extra runs: {why or 'AGENTS.md has no `## End-to-end seam` section'}"
        )
    if not extra_runs.named(section):
        return []
    changed = drain_shell.git(
        ["diff", "--name-status", f"{main}...{head}"], cwd=ctx.root
    )
    prompt = extra_runs.judge_prompt(section, main, head, changed)
    answer = drain_dispatch.run_judge(
        ctx, prompt, log, drain_errors.Hold, "extra runs: "
    )
    commands, why = extra_runs.triggered(answer, section)
    if why:
        raise drain_errors.Hold(
            f"extra runs: the judge's answer is unreadable: {why} (log {log})"
        )
    commands += [c for c in extra_runs.reported(body, section) if c not in commands]
    drain_shell.say(f"extra runs owed: {'; '.join(commands) or 'none'}")
    return commands


def vouched(ctx, main, head, command, body):
    out = subprocess.run(
        [
            sys.executable,
            SELECTOR_CHECK,
            "extra-ran",
            "--head",
            head,
            "--command",
            command,
            "--root",
            ctx.root,
            "--rev",
            main,
        ],
        input=body or "",
        capture_output=True,
        text=True,
    )
    return None if out.returncode else out.stdout.strip() or None


def extra_run(ctx, head, main, command, log, pr):
    """One extra run on `head` merged into `main`, named in a PR comment when
    it passes. A comment that cannot be posted is said, never a reason to
    fail a run that passed."""
    cmd = (
        f"export TESTS_JOBS={seam_jobs()}; "
        f"printf '{RUNNING}%s\\n' {shlex.quote(command)}; sh -c {shlex.quote(command)}"
    )
    run_on_merged(ctx, "extra run", cmd, log, head, main)
    try:
        ctx.tracker.comment(
            pr,
            f"extra run passed: {command} (on {head} merged into {ctx.default} {main})",
        )
    except tracker_core.TrackerError as exc:
        drain_shell.say(
            f"extra run comment not posted: {command}: {one_line(exc, 150)}"
        )


def seam_failure(log):
    try:
        with Path(log).open(errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith(UNDECLARED):
            return "the repo declares no per-change command: " + line[len(UNDECLARED) :]
    ran = [x[len(RUNNING) :] for x in lines if x.startswith(RUNNING)]
    return f"`{ran[-1]}` failed (output in {log})" if ran else None
