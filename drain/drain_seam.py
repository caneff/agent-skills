"""The merge's run: scratch tree, skip rule, per-change run, extra runs. The contract:
`drain/CONTRACT.md`.
"""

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
import drain_errors
import drain_merge
import drain_shell
import extra_runs
import main_red
import scratch_run
import seam_declaration
import seam_gate
import shellcmd
import tracker_core
from scratch_run import one_line
from selector_check import UNDECLARED


def run_in_scratch_tree(ctx, cmd, log, head, main):
    """`scratch_run.run_in_scratch_tree` on `main` (current main's sha) with
    `head` merged in, under the worker's wall clock. The command exiting
    `DEFER_EXIT` is a `Deferred` carrying the log's last line; any other
    failure there is a `DrainError`."""
    try:
        scratch_run.run_in_scratch_tree(
            ctx.root, main, cmd, log, drain_config.WALL_CLOCK_SECONDS, head=head
        )
    except scratch_run.ScratchError as exc:
        if exc.code == DEFER_EXIT:
            raise drain_errors.Deferred(last_line(log)) from None
        if exc.code is not None:  # it ran and was red, so main can be asked the same
            raise drain_errors.SeamRed(str(exc)) from None
        raise drain_errors.DrainError(str(exc)) from None


def last_line(log):
    """The per-change command's last non-blank output line (what the log holds
    after its `RUNNING` line), cut to one short line; what stands for it when
    the command printed nothing, or when the log cannot be read."""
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
# What the run writes to its log before the per-change command, so a failure
# names the command that ran, not the shell around it.
RUNNING = "per-change command: "


# The most `TESTS_JOBS` the run gets: `tests/all.sh`'s `linked_cap`, the
# width an undeclared run in a linked worktree gets (#1808). The scratch
# tree's run is no declared job either (#1949). A test holds the two equal.
SEAM_JOBS = 4
# How many times main may move under the merge's check before drain gives up:
# each move means the checked tree is not the one the merge would land.
BASE_CHECKS = 3
# The seam exit that defers a PR instead of failing it (#2035): sysexits.h's
# `EX_TEMPFAIL`, "try again later". `drain/SKILL.md` § The seam's exit codes states it
# for the repos that declare a seam; every other non-zero exit is a failed build.
DEFER_EXIT = drain_config.DEFER_EXIT
# What opens drain's one note on a deferred PR, kept current rather than posted again.
DEFERRED_NOTE = "deferred:"
# The PR body line a worker under drain writes for the commit its green run
# covered (#1949).
SEAM_RUN_AT = re.compile(r"^Seam run at:(.*)$", re.MULTILINE)
SEAM_RUN_SHA = re.compile(r" ([0-9a-f]{40})\s*")


def seam_jobs():
    """`TESTS_JOBS` for the run: drain's own `TESTS_JOBS` when it is a smaller
    positive number, else `SEAM_JOBS`. The cap only ever lowers the width."""
    try:
        asked = int(os.environ.get("TESTS_JOBS", ""))
    except ValueError:
        return SEAM_JOBS
    return asked if 0 < asked < SEAM_JOBS else SEAM_JOBS


def worker_ran_on(body):
    """The full sha every `Seam run at:` line of the PR body names, else
    `None`: no line, any line that is not a bare full sha (even beside a valid one),
    or two lines naming different shas all keep the rerun."""
    found = [SEAM_RUN_SHA.fullmatch(x) for x in SEAM_RUN_AT.findall(body or "")]
    shas = {m.group(1) for m in found if m}
    return shas.pop() if len(shas) == 1 and all(found) else None


def skip_reason(ctx, head, body, main):
    """The `seam rerun skipped:` comment when the rerun would repeat the
    worker's green run, else `None`. These are #1616's three checks
    (`implement/references/merge-seam.md`): current main (`main`, read
    after the fetch) is in `head`, the body's `Seam run at:` sha is `head`,
    and the seam section is the same at both. A fourth keeps the
    rule, in `drain/CONTRACT.md`, that a section declaring no command merges nothing:
    main's section must resolve a command. Any check that cannot answer
    keeps the rerun. The skip never passes over a step that would defer
    (`DEFER_EXIT`): the worker's run is the same command on the same tree,
    and a deferral there is no green run, so it writes no `Seam run at:`."""
    if worker_ran_on(body) != head:
        return None
    try:
        if shellcmd.git(
            ["merge-base", "--is-ancestor", main, head], cwd=ctx.root, ok=(0, 1)
        ).returncode:
            return None
    except shellcmd.CmdError:
        return None
    tool = [sys.executable, SELECTOR_CHECK]
    same = subprocess.run(
        [
            *tool,
            "seam-section",
            "--root",
            ctx.root,
            "--base-rev",
            main,
            "--head-rev",
            head,
        ],
        capture_output=True,
        text=True,
    )
    if same.returncode or same.stdout.strip() != "same":
        return None
    if subprocess.run(
        [*tool, "command", "--root", ctx.root, "--rev", main], capture_output=True
    ).returncode:
        return None
    return f"seam rerun skipped: {ctx.default} {main} is in the head {head}, worker's run at {head}"


def seam(ctx, head, log, pr, body, branch):
    """The merge's run, as `drain/CONTRACT.md` states it, on the PR head
    merged into current main in a throwaway worktree; returns the main sha
    it checked against. The command's own exit status is what comes out,
    never the `selector:` comment's; a resolver refusal raises with its
    reason, before anything runs. Skipped, with its comment on the PR, when
    `skip_reason` finds the worker's run covered this tree; a comment that
    cannot be posted runs it anyway, so no merge lands with neither
    record. Then each extra run the diff triggers (`extra_runs_owed`) runs,
    but one the skip covers and the PR body vouches for, which the skip
    comment names (#2211). A slice under a declared `Slice` scope (#2601) owes
    its extra runs to the integration PR."""
    drain_shell.git(["fetch", "-q", "origin"], cwd=ctx.root)
    main = drain_shell.git(["rev-parse", ctx.default], cwd=ctx.root)
    # the commands run in the scratch tree, not in drain's cwd
    log = str(Path(log).absolute())
    stem = str(Path(log).with_suffix(""))
    scoped = slice_scoped(ctx, main)
    owed, done = [] if scoped else None, set()
    judge_log = stem + "-extra-judge.log"
    skipped = skip_reason(ctx, head, body, main)
    if skipped:
        if owed is None:
            owed = extra_runs_owed(ctx, main, head, body, judge_log)
        counts = {c: n for c in owed if (n := vouched(ctx, main, head, c, body))}
        note = "".join(
            f"; extra run skipped: {c} ({n} at {head})" for c, n in counts.items()
        )
        try:
            ctx.tracker.comment(pr, skipped + note)
            done = set(counts)
        except tracker_core.TrackerError:
            skipped = None
    if not skipped:
        per_change_run(ctx, head, main, log, pr, branch)
    if owed is None:
        owed = extra_runs_owed(ctx, main, head, body, judge_log)
    for i, command in enumerate(owed, 1):
        if command not in done:
            extra_run(ctx, head, main, command, f"{stem}-extra-{i}.log", pr)
    return main


def slice_scoped(ctx, main):
    """Whether the run is a slice's under the `Slice` command `main`'s seam section declares
    (`implement/references/slice.md`); a CI declaration outranks it."""
    return bool(
        drain_config.into_spec(ctx)
        and not seam_declaration.ci_of(ctx.root, main)[0]
        and seam_declaration.slice_scope(ctx.root, main)[0]
    )


def per_change_run(ctx, head, main, log, pr, branch):
    """The per-change command on `head` merged into `main`. A slice's diffs against its
    integration branch, not what the repo declares (#1895); a declared `Slice` scope is run
    whole and owes no listing. Under a CI declaration (no check on the head brought it here)
    `--slice` would name no command, so the ordinary one runs."""
    state = shlex.quote(str(Path(log).with_suffix("")) + "-selector.json")
    tool = (
        f"{shlex.quote(sys.executable)} {shlex.quote(os.path.normpath(SELECTOR_CHECK))}"
    )
    base = f"--root . --rev {shlex.quote(main)}"
    scope = ""
    if drain_config.into_spec(ctx):
        base += f" --base {shlex.quote(main)}"
        scope = "" if seam_declaration.ci_of(ctx.root, main)[0] else " --slice"
    listing = (
        "listed=3"
        if slice_scoped(ctx, main)
        else f"{tool} list {base} --state {state}; listed=$?"
    )
    cmd = (
        f"export TESTS_JOBS={seam_jobs()}; cmd=$({tool} command {base}{scope}) || exit 1; "
        f"{listing}; "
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
    line starting `live gate` (`drain/CONTRACT.md` § Progress lines), so the
    step is named while the gate runs. A gate that ran inside the last second
    is named as the run returns. The first look waits a second, since the run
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
    """Whether the command's own output (`log`) says its live gate ran: a
    line starting `live gate`. Nothing else names the step, so a repo whose
    command prints no such line has only the seam (`drain/CONTRACT.md`
    § Progress lines)."""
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
        raise drain_errors.DrainError(
            f"{what} {kept_failure(exc, log)} on the PR merged into main"
        ) from exc


def kept_failure(exc, log):
    """What failed in the run `log` holds, `exc` when the log does not say,
    naming the copy `keep_red_log` made and not the log a later run overwrites."""
    kept = keep_red_log(log)
    return seam_failure(kept) or str(exc).replace(log, kept)


def keep_red_log(log):
    """A copy of the failed run's `log` as `<stem>-red-<k>.log`, the first `k`
    not taken, so no later run of this branch overwrites it (#2803); says where
    and returns it. `log` itself when there is none to copy (a merge conflict)
    or the copy fails, which is said and never replaces the run's own failure."""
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
    """The extra-run commands the PR owes: those its diff triggers, as a
    headless judge reads `main`'s seam section (`extra_runs.py`), and those the
    PR `body` reports; `[]` with no judge asked when the section names none. A section that cannot be read and a judge that
    fails or answers unreadably are a `Hold`, never "none triggered"."""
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
    answer = drain_merge.run_judge(ctx, prompt, log, drain_errors.Hold, "extra runs: ")
    commands, why = extra_runs.triggered(answer, section)
    if why:
        raise drain_errors.Hold(
            f"extra runs: the judge's answer is unreadable: {why} (log {log})"
        )
    commands += [c for c in extra_runs.reported(body, section) if c not in commands]
    drain_shell.say(f"extra runs owed: {'; '.join(commands) or 'none'}")
    return commands


def vouched(ctx, main, head, command, body):
    """The counts `selector_check.py extra-ran` reads for `command` at `head`
    in the PR body, else `None`: only the caller's skip makes them count."""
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
    it passes. Red is a `DrainError` and `DEFER_EXIT` a `Deferred`, as the
    per-change run's are. A comment that cannot be posted is said, never a
    reason to fail a run that passed."""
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
    """What a failed `seam` run's log says failed: the resolver's reason, the
    per-change command that ran, or `None` when neither got that far (a
    conflict, an install), whose own error then stands."""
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
