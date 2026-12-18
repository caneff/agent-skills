"""The bundle chooser and the dispatch of a worker. The contract: `drain/CONTRACT.md`."""

import os
import re
import subprocess
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import agy_audit
import agy_session
import drain_config
import drain_errors
import drain_session
import drain_shell
import runfile
import shellcmd
from scratch_run import one_line


def agent_name(ctx, lead, kind):
    """The herdr agent `implement-dispatch` names its worker: the checkout's
    directory name cut to fit 32 characters with `-<lead>` (`-spec-<lead>` for a
    spec run), as that command does (`implement_dispatch/caps.rs`)."""
    suffix = f"-spec-{lead}" if kind == drain_config.SPEC else f"-{lead}"
    return suffixed(ctx, suffix)


def suffixed(ctx, suffix):
    """The checkout's directory name cut so that it and `suffix` fit 32 characters."""
    return Path(ctx.root).name[: 32 - len(suffix)] + suffix


def host_name(ctx):
    """The herdr agent of the repo's one controller session, the host of every plain
    bundle's subagent worker (`<repo-short>-host` on `claude`, `<repo-short>-host-agy`
    on `agy`)."""
    suffix = (
        "-host-agy"
        if getattr(ctx, "backend", drain_config.CLAUDE) == drain_config.AGY
        else "-host"
    )
    return suffixed(ctx, suffix)


def run_id(anchor):
    """The run file a plain bundle's worker is recorded in: one per anchor."""
    return f"drain-{anchor}"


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


def prompt(ctx, agent, text):
    """Submit `text` to herdr agent `agent` and wait for it to start working or block."""
    code, out = drain_shell.run_group(
        [
            "herdr",
            "agent",
            "prompt",
            agent,
            text,
            "--wait",
            "--until",
            "working",
            "--until",
            "blocked",
            "--timeout",
            "30000",
        ],
        ctx.root,
        60,
    )
    if code:
        raise drain_errors.DrainError(
            f"herdr agent prompt {agent} failed: {one_line(out, 150)}"
        )


def prompt_file(ctx, anchor):
    """The host prompt a plain bundle was handed, kept so a restarted host is handed it again."""
    return Path(ctx.log_dir, f"{ctx.repo.replace('/', '__')}-{run_id(anchor)}.prompt")


def ensure_host(ctx):
    """The repo's controller session: the herdr agent `host_name` when one is there, else a
    `claude` or `agy` in a new tab of the repo's workspace, resuming the session last
    recorded for it when there is one and starting a fresh one only when none can be resumed.
    A missing `agy` precondition or a herdr that cannot be asked or started is a `DrainStop`."""
    is_agy = getattr(ctx, "backend", drain_config.CLAUDE) == drain_config.AGY
    if is_agy:
        drain_session.agy_preconditions()
    name = host_name(ctx)
    for look in range(drain_config.LOOK_ERRORS):  # a look that errors is tried again
        try:
            info = agent_info(name)
            if info:
                drain_session.record_session(ctx, info)
                return name
            break
        except drain_errors.DrainStop:
            if look == drain_config.LOOK_ERRORS - 1:
                raise
    try:
        drain_session.start_host(ctx, name, is_agy)
        drain_session.record_session(ctx, agent_info(name))
    except (shellcmd.CmdError, ValueError, KeyError, OSError) as exc:
        raise drain_errors.DrainStop(
            f"the host session {name} could not be started: {one_line(exc, 150)}"
        ) from None
    return name


def via_host(text, backend=drain_config.CLAUDE):
    """`text`, written to a worker, put to the host session that holds it (spec #2583): a
    plain bundle's worker is a subagent, reached by `SendMessage` (`send_message` on `agy`)
    to its id."""
    if backend == drain_config.AGY:
        return (
            "Unattended drain host: the bundle's worker is a subagent of yours, and it is not "
            "done. Run `python3 ~/.agents/skills/implement-spec/runfile.py resume` to list your "
            "unsettled workers with their `conversationId` (agent id), call `send_message` with "
            f"`Recipient` set to each one's `conversationId` and this text, then end your turn: {text}"
        )
    return (
        "Unattended drain host: the bundle's worker is a subagent of yours, and it is not "
        "done. Run `python3 ~/.agents/skills/implement-spec/runfile.py resume` to list your "
        "unsettled workers with their agent ids, `SendMessage` each one this text, then end "
        f"your turn: {text}"
    )


def forward_prompt(run, tickets=(), backend=drain_config.CLAUDE):
    """What both host briefs say about a stray nested-agent report (#3001,
    docs/research/2026-12-16-nested-agent-report-routing.md): scoped to this
    bundle's run file so earlier handed-over or deferred clumps never take it."""
    scope = (
        " for " + ", ".join(f"#{n}" for n in sorted(tickets))
        if tickets
        else f" for run `{run}`"
    )
    if backend == drain_config.AGY:
        return (
            f"A report{scope} from any agent other than your worker is your worker's: "
            "call `send_message` with it whole and `Recipient` set to the worker's "
            f"`conversationId` (`python3 ~/.agents/skills/implement-spec/runfile.py show {run}` "
            "lists it as `agent`), then end your turn."
        )
    return (
        f"A report{scope} from any agent other than your worker is your worker's: "
        "`SendMessage` it whole to the worker's agent id "
        f"(`python3 ~/.agents/skills/implement-spec/runfile.py show {run}` lists it), "
        "then end your turn."
    )


def host_prompt(ctx, bundle, model, worker_prompt):
    """What the host session is handed for a bundle: the dispatcher's steps 3 and 4
    (`implement/references/dispatch.md`), which `implement-dispatch --subagent` leaves to the
    session, and nothing else."""
    run = run_id(min(bundle))
    tickets = ",".join(str(n) for n in sorted(bundle))
    if getattr(ctx, "backend", drain_config.CLAUDE) == drain_config.AGY:
        return (
            "Unattended drain, no controller above you: you host this bundle's worker. "
            f'Step 1: call `invoke_subagent` with `TypeName: "self"`, `Workspace: "share"`, '
            f'`Model: "{model}"`, `Role: "Worker {min(bundle)}"` and `Prompt` set to exactly this '
            f"text:\n<<<\n{worker_prompt}\n>>>\n"
            "Step 2: `invoke_subagent` returns `conversationId` and `workspaceUris[0]`; take the "
            "directory path (strip `file://` if present) and its basename (`subagent-...`, verified "
            "in `refs/heads/`) as the initial `subagent-*` branch, then run "
            f"`python3 ~/.agents/skills/implement-spec/runfile.py clump {run} --tickets {tickets} "
            "--agent <conversationId> --workspace <workspace path> --backend agy "
            "--subagent-branch <subagent-* branch>`. "
            "Step 3: end your turn. The worker's return wakes you; do nothing then but end the "
            "turn again, since drain reads the run file and the PR and merges. Never kill a "
            "subagent before its clump is settled and `merge-cleanup` has run: "
            "`manage_subagents(kill)` removes the worktree and its initial branch, so kill a "
            "subagent (`manage_subagents(kill)`) only after its clump is settled and `merge-cleanup` "
            "has run on it (`landed` or `closed` in its run file), never before. One "
            f"exception. {forward_prompt(run, bundle, drain_config.AGY)} Ask nobody."
        )
    return (
        "Unattended drain, no controller above you: you host this bundle's worker. "
        'Step 1: make one Agent call with isolation "worktree", run_in_background true, '
        f"model {model} and exactly this prompt:\n<<<\n{worker_prompt}\n>>>\n"
        "Step 2: read the new worktree off `git worktree list` (`.claude/worktrees/agent-<agent id>`), "
        f"then run `python3 ~/.agents/skills/implement-spec/runfile.py clump {run} "
        f"--tickets {tickets} --agent <agent id> --workspace <that worktree>`. "
        "Step 3: end your turn. The worker's return wakes you; do nothing then but end the turn "
        "again, since drain reads the run file and the PR and merges. One exception. "
        f"{forward_prompt(run, bundle)} Ask nobody."
    )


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


def ask_backend(ctx, prompt, log):
    """`(exit code, output)` of one headless chooser/judge turn on `ctx.backend`: `log`
    already holds the prompt, and gets the output appended. A turn past `CHOOSER_SECONDS`
    is a `DrainError`; an `agy` quota exhaustion or missing login is a `DrainStop`."""
    if getattr(ctx, "backend", drain_config.CLAUDE) == drain_config.AGY:
        try:
            return agy_audit.ask(
                prompt,
                ctx.root,
                log,
                drain_config.CHOOSER_SECONDS,
                model=drain_config.AGY_JUDGE_MODEL,
            )
        except agy_session.QuotaReached as exc:
            raise drain_errors.DrainStop(str(exc)) from None
        except agy_session.Refused as exc:
            if str(exc) == agy_session.NOT_LOGGED_IN:
                raise drain_errors.DrainStop(str(exc)) from None
            raise drain_errors.DrainError(str(exc)) from None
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
        code, text = ask_backend(ctx, prompt, log)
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


def dispatch(ctx, bundle):
    """Start a plain bundle's worker through `implement-dispatch`, the one dispatch path:
    claim, then the worker's prompt, which the repo's host session starts as its subagent
    (a spec parent is `drain_host.hand_spec`'s). A refusal claims and creates nothing, so it
    is the environment's (herdr down, onboarding) and stops the drain rather than looping over
    one ticket. A failure after the claim leaves the claim in place: that is this bundle's
    failed build, not the environment's. A refusal whose cause is a failed GitHub read (exit
    `READ_FAILED_EXIT`) is `ReadFailed`: the ticket was never judged, so it is passed over, not
    a stop. A refusal at a cap (exit `AT_CAP_EXIT`) is neither: drain says `waiting:`, waits in
    `implement-dispatch --await-slot` and dispatches again; a wait that fails stops the drain.
    Several numbers are one clump only when the caller says so (#1701)."""
    which = (["--clump"] if len(bundle) > 1 else []) + [str(n) for n in bundle]
    host = ensure_host(ctx)  # before the claim: a host that cannot start claims nothing
    root = runfile.env_root()
    if not Path(
        runfile.path(run_id(bundle[0]), root)
    ).exists():  # a retried bundle reuses its run
        try:
            runfile.start(run_id(bundle[0]), repo=ctx.root, root=root)
        except runfile.RunFileError as exc:
            raise drain_errors.DrainStop(f"run file: {one_line(exc, 200)}") from None
    is_agy = getattr(ctx, "backend", drain_config.CLAUDE) == drain_config.AGY
    backend_flag = ["--backend", drain_config.AGY] if is_agy else []
    dispatch_env = (
        None
        if is_agy or "ANTIGRAVITY_AGENT" not in os.environ
        else {k: v for k, v in os.environ.items() if k != "ANTIGRAVITY_AGENT"}
    )
    while True:
        out = subprocess.run(
            [
                "implement-dispatch",
                "--repo",
                ctx.root,
                *backend_flag,
                "--subagent",
                "--run",
                run_id(bundle[0]),
                *which,
            ],
            capture_output=True,
            text=True,
            env=dispatch_env,
        )
        if out.returncode != AT_CAP_EXIT:
            break
        drain_shell.say(
            f"waiting: #{bundle[0]} {one_line(out.stderr or out.stdout, 250)}"
        )
        await_slot(ctx)
    if out.returncode:
        reason = "implement-dispatch failed: " + one_line(out.stderr or out.stdout, 250)
        if out.returncode == READ_FAILED_EXIT:
            raise drain_errors.ReadFailed(one_line(out.stderr or out.stdout, 250))
        view = drain_shell.issue_view(ctx, bundle[0], "labels")
        if drain_config.CLAIMED in drain_shell.labels_of(view):
            raise drain_errors.DrainError(reason)
        raise drain_errors.DrainStop(reason.replace("failed", "refused", 1))
    model = re.search(r"\((\w+), ", out.stdout)
    text = out.stdout.partition("worker prompt:")[2].strip()
    if not model or not text:
        raise drain_errors.DrainError(
            f"implement-dispatch --subagent printed no worker prompt: {one_line(out.stdout, 200)}"
        )
    hand = host_prompt(ctx, bundle, model.group(1), text)
    try:  # a restarted host is handed it again
        prompt_file(ctx, bundle[0]).write_text(hand)
    except OSError as exc:
        drain_shell.say(
            f"not kept: #{bundle[0]}'s host prompt ({one_line(exc, 150)}): a restarted host "
            "cannot start its worker again"
        )
    try:
        prompt(ctx, host, hand)
    except (
        drain_errors.DrainError
    ) as exc:  # the claim stands: this bundle's failed build
        raise drain_errors.DrainError(
            f"the host session {host} took no prompt: {exc}"
        ) from None


def await_slot(ctx, spec=None):
    """Block until `implement-dispatch` has room for a worker (a spec run's slot too when
    `spec` is its number), or until its wait reaches its own bound: the exit, 0 or
    `AT_CAP_EXIT`. The caller dispatches or waits again, and a box still full is said
    again."""
    out = subprocess.run(
        ["implement-dispatch", "--repo", ctx.root, "--await-slot"]
        + (["--spec", str(spec)] if spec else []),
        capture_output=True,
        text=True,
    )
    if out.returncode not in (0, AT_CAP_EXIT):
        raise drain_errors.DrainStop(
            f"implement-dispatch --await-slot failed: {one_line(out.stderr or out.stdout, 250)}"
        )
    return out.returncode
