"""The bundle chooser and the dispatch of a worker. The contract: `drain/CONTRACT.md`."""

import re
import subprocess
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_errors
import drain_shell
import shellcmd
from scratch_run import one_line


def agent_name(ctx, lead, kind):
    """The herdr agent `implement-dispatch` names its worker: the checkout's
    directory name cut to fit 32 characters with `-<lead>` (`-spec-<lead>` for a
    spec run), as that command does (`implement_dispatch/caps.rs`)."""
    suffix = f"-spec-{lead}" if kind == drain_config.SPEC else f"-{lead}"
    return Path(ctx.root).name[: 32 - len(suffix)] + suffix


def agent_info(name):
    """The worker's herdr record (`agent_status`, `pane_id`, ...), or `None` when
    herdr has no such agent. Any other herdr failure is a `DrainStop`: a herdr
    that cannot be asked is not a worker that is gone."""
    try:
        return shellcmd.herdr_agent(name, timeout=drain_config.HERDR_SECONDS)
    except shellcmd.CmdError as exc:
        raise drain_errors.DrainStop(str(exc)) from None


def agent_status(name):
    info = agent_info(name)
    return info and info["agent_status"]


def stop_worker(name):
    """Close the worker's pane, so a bundle handed to Chris does not keep working
    beside the next one. The workspace stays for inspection; the session's
    transcript stays with claude. Best effort, and it says what happened: `True` when
    the pane is closed or the worker is already gone, `False` when herdr could not be
    asked or could not close it, so a worker that may still be working is never worded
    as a closed pane."""
    try:
        info = agent_info(name)
        if info:
            shellcmd.herdr(
                ["pane", "close", info["pane_id"]], timeout=drain_config.HERDR_SECONDS
            )
    except (
        drain_errors.DrainStop,
        drain_errors.DrainError,
        KeyError,
        OSError,
        shellcmd.CmdError,
    ):
        return False
    return True


def ticket_text(view, limit):
    """A ticket view's body and comments as one line cut to `limit`; a ticket
    with neither says so rather than rendering blank."""
    text = " ".join([view["body"] or "", *(c["body"] or "" for c in view["comments"])])
    return one_line(text, limit) or "(empty body, no comments)"


def excerpt(ctx, n):
    """A candidate's body and comments, read live and cut to `EXCERPT_CHARS`, so
    the chooser judges from text and the log shows what it judged from. A ticket
    that cannot be read says so: a blank excerpt would read as an empty ticket.
    A ticket unblocked by GitHub's native dependencies alone may have no body and
    no comments, and says so rather than rendering blank."""
    try:
        view = drain_shell.issue_view(ctx, n, "body,comments")
    except drain_errors.DrainError as exc:
        return f"(body not read: {one_line(exc, 80)})"
    return ticket_text(view, drain_config.EXCERPT_CHARS)


def chooser_prompt(anchor, others, bundle_max):
    """`others` is `(number, title, excerpt)` per candidate."""
    listing = (
        "\n".join(f"- #{n} {title}: {text}" for n, title, text in others) or "- (none)"
    )
    return (
        f"Bundle choice for an unattended drain. #{anchor} is the anchor ticket to build next. Other unblocked "
        f"ready tickets, each with the start of its body and comments:\n{listing}\n"
        f"Open any that look related to #{anchor} in full (`gh issue view <n>`, body and comments) and pick those "
        f"you would naturally fix in the same PR, at most {bundle_max - 1} of them. Change nothing. "
        f"Your last line is exactly `{drain_config.BUNDLE_NOTE} <numbers, the anchor first>`, with no other numbers; "
        f"`{drain_config.BUNDLE_NOTE} {anchor}` when none belong."
    )


def ask_claude(ctx, prompt, log):
    """`(exit code, output)` of one headless `claude -p` turn, as the chooser and
    the visual judge run it: `log` already holds the prompt, and gets the output
    appended. A turn past `CHOOSER_SECONDS` is a `DrainError`."""
    code, text = drain_shell.run_group(
        ["claude", "-p", prompt, "--permission-mode", drain_config.PERMISSION_MODE],
        ctx.root,
        drain_config.CHOOSER_SECONDS,
        preexec=drain_shell._cap_session,
    )
    with Path(log).open("a") as out:
        out.write(text)
    return code, text


def choose_bundle(ctx, anchor, others, log):
    """`([anchor, ...], why)`: the tickets one headless session picks from the
    other unblocked ready ones, read from its last `drain bundle:` line, and a
    reason when it did not answer. It is one turn with no reviewer to wait for,
    so `-p` is safe here. A chooser that fails, times out or answers with nothing
    usable gives the anchor alone and the reason: bundling is an optimization,
    never a reason not to build, and the reason is left on the ticket."""
    if not others:
        return [anchor], None
    prompt = chooser_prompt(
        anchor, [(n, t, excerpt(ctx, n)) for n, t in others], ctx.bundle_max
    )
    with (
        Path(log).open("w") as out
    ):  # the prompt first, so a chooser that fails still leaves what it was given
        out.write(prompt + "\n\n--- chooser output ---\n")
    try:
        code, text = ask_claude(ctx, prompt, log)
    except drain_errors.DrainError as exc:
        return [anchor], one_line(exc, 120)
    lines = [
        x for x in text.splitlines() if x.strip().startswith(drain_config.BUNDLE_NOTE)
    ]
    if code or not lines:
        return (
            [anchor],
            f"the chooser exited {code} and gave no `{drain_config.BUNDLE_NOTE}` line (log {log})",
        )
    allowed = {n for n, _ in others}
    answer = drain_config.CANDIDATES.sub("", lines[-1]).strip()[
        len(drain_config.BUNDLE_NOTE) :
    ]
    if not drain_config.BARE_NUMBERS.fullmatch(answer):
        return [anchor], (
            f"the chooser's `{drain_config.BUNDLE_NOTE}` line is not bare ticket numbers: "
            f"{one_line(lines[-1], 120)} (log {log})"
        )
    numbers = [int(x) for x in re.findall(r"\d+", answer)]
    if numbers[0] != anchor:
        return [anchor], (
            f"the chooser's `{drain_config.BUNDLE_NOTE}` line does not start with the anchor #{anchor}: "
            f"{one_line(lines[-1], 120)} (log {log})"
        )
    picked = []
    for n in numbers[1:]:
        if n in allowed and n not in picked:
            picked.append(n)
    if numbers[1:] and not picked:
        return [anchor], (
            f"none of the chooser's other numbers is a candidate: "
            f"{one_line(lines[-1], 120)} (log {log})"
        )
    return [anchor, *picked[: ctx.bundle_max - 1]], None


# `implement-dispatch`'s exit for a refusal whose cause is a failed GitHub read (EX_TEMPFAIL).
READ_FAILED_EXIT = 75
# Its exit for a refusal only waiting clears: the session cap or the repo's
# worker cap (EX_UNAVAILABLE).
AT_CAP_EXIT = 69


def dispatch(ctx, bundle, kind, resume=False):
    """Start the bundle's worker through `implement-dispatch`, the one dispatch
    path: claim, worktree, herdr pane, brief. A refusal claims and creates
    nothing, so it is the environment's (herdr down, onboarding) and stops the
    drain rather than looping over one ticket. A failure after the claim (herdr
    failing once the workspace exists) leaves the claim and the workspace in
    place: that is this bundle's failed build, not the environment's. A refusal
    whose cause is a failed GitHub read (exit `READ_FAILED_EXIT`) is `ReadFailed`:
    the ticket was never judged, so it is passed over, not a stop. With `resume`
    (a spec run's kept workspace, #2131) any other failure is a `DrainStop`: the spec was
    claimed by the run being resumed, so the failure is the environment's and
    the bundle stays resumable. A refusal at a cap (exit `AT_CAP_EXIT`) is
    neither: drain says `waiting:`, waits in `implement-dispatch --await-slot`
    and dispatches again; a wait that fails stops the drain."""
    # Several numbers are one clump only when the caller says so (#1701).
    if kind == drain_config.SPEC:
        which = ["--spec", str(bundle[0])] + (["--resume"] if resume else [])
    else:  # a clump is several numbers and says so
        which = (["--clump"] if len(bundle) > 1 else []) + [str(n) for n in bundle]
    while True:
        out = subprocess.run(
            [
                "implement-dispatch",
                "--repo",
                ctx.root,
                "--controller",
                drain_config.CONTROLLER,
                *which,
            ],
            capture_output=True,
            text=True,
        )
        if out.returncode != AT_CAP_EXIT:
            break
        drain_shell.say(
            f"waiting: #{bundle[0]} {one_line(out.stderr or out.stdout, 250)}"
        )
        await_slot(ctx, bundle, kind)
    if out.returncode:
        reason = "implement-dispatch failed: " + one_line(out.stderr or out.stdout, 250)
        if out.returncode == READ_FAILED_EXIT:
            raise drain_errors.ReadFailed(one_line(out.stderr or out.stdout, 250))
        if resume:
            raise drain_errors.DrainStop(
                f"implement-dispatch --resume failed: {one_line(out.stderr or out.stdout, 250)}"
            )
        view = drain_shell.issue_view(ctx, bundle[0], "labels")
        if drain_config.CLAIMED in drain_shell.labels_of(view):
            raise drain_errors.DrainError(reason)
        raise drain_errors.DrainStop(reason.replace("failed", "refused", 1))


def await_slot(ctx, bundle, kind):
    """Block until `implement-dispatch` has room for this bundle, or until its
    wait reaches its own bound (exit `AT_CAP_EXIT`): the caller dispatches
    again either way, and a box still full is said again."""
    spec = ["--spec", str(bundle[0])] if kind == drain_config.SPEC else []
    out = subprocess.run(
        ["implement-dispatch", "--repo", ctx.root, "--await-slot", *spec],
        capture_output=True,
        text=True,
    )
    if out.returncode not in (0, AT_CAP_EXIT):
        raise drain_errors.DrainStop(
            f"implement-dispatch --await-slot failed: {one_line(out.stderr or out.stdout, 250)}"
        )
