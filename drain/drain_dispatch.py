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


def suffixed(ctx, suffix):
    """The checkout's directory name cut so that it and `suffix` fit 32 characters."""
    return Path(ctx.root).name[: 32 - len(suffix)] + suffix


def host_name(ctx):
    """The herdr agent of the repo's one controller session, the host of every plain
    bundle's subagent worker (`<repo-short>-host` on `claude`, `<repo-short>-host-agy`
    on `agy`)."""
    suffix = (
        "-host-agy" if drain_config.backend_of(ctx) == drain_config.AGY else "-host"
    )
    return suffixed(ctx, suffix)


def scoped_run_id(ctx, anchor):
    """The repo-scoped run file name, whether or not it exists."""
    return f"drain-{ctx.repo.replace('/', '__')}-{anchor}"


def run_id(ctx, anchor):
    """The run file a plain bundle's worker is recorded in: one per repo and anchor,
    `drain-<repo slug>-<anchor>`, so two repos draining one ticket number never share a
    file. A legacy `drain-<anchor>` file is used only while the new one is absent and its
    `repo` is this checkout (an unsettled legacy run is not stranded); another repo's is
    never read."""
    fresh = scoped_run_id(ctx, anchor)
    root = runfile.env_root()
    if Path(runfile.path(fresh, root)).exists():
        return fresh
    legacy = f"drain-{anchor}"
    if Path(runfile.path(legacy, root)).exists():
        mine = runfile.load(legacy, root).get("repo") == os.path.realpath(ctx.root)
        if mine:
            return legacy
    return fresh


def agent_info(name):
    """The host session's herdr record (`agent_status`, ...), or `None` when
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
    return Path(
        ctx.log_dir, f"{ctx.repo.replace('/', '__')}-{run_id(ctx, anchor)}.prompt"
    )


def ensure_host(ctx):
    """The repo's controller session: the herdr agent `host_name` when one is there, else a
    `claude` or `agy` in a new tab of the repo's workspace, resuming the session last
    recorded for it when there is one and starting a fresh one only when none can be resumed."""
    return drain_session.ensure_host(ctx, host_name(ctx), agent_info)


def via_host(text, backend=drain_config.CLAUDE):
    """`text`, written to a worker, put to the host session that holds it (spec #2583): a
    plain bundle's worker is a subagent, reached by `SendMessage` (`send_message` on `agy`)
    to its id."""
    if backend == drain_config.AGY:
        return (
            "Unattended drain host: the bundle's worker is a subagent of yours, and it is not "
            "done. Run `python3 ~/.agents/skills/implement-spec/runfile.py resume` to list your "
            "unsettled workers (each `conversationId` appears after `subagent`), call "
            "`send_message` with `Recipient` set to each one's `conversationId` and this text, "
            f"then end your turn: {text}"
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
            "lists it after `subagent`), then end your turn."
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
    run = run_id(ctx, min(bundle))
    tickets = ",".join(str(n) for n in sorted(bundle))
    if drain_config.backend_of(ctx) == drain_config.AGY:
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
            "turn again, since drain reads the run file and the PR and merges. "
            "`manage_subagents(kill)` removes the worktree and its initial branch, so kill a "
            "subagent only after its clump is settled and `merge-cleanup` has run (`landed` or "
            "`closed` in its run file), never before. One exception. "
            f"{forward_prompt(run, bundle, drain_config.AGY)} Ask nobody."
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
    if drain_config.backend_of(ctx) == drain_config.AGY:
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


def ensure_run(ctx, anchor):
    """The id of the run file the bundle's worker is recorded in, started when there is none
    (a retried bundle reuses its run). One that cannot be read or is another repo's stops the
    drain."""
    root = runfile.env_root()
    try:
        run = run_id(ctx, anchor)
    except runfile.RunFileError as exc:
        raise drain_errors.DrainStop(f"run file: {one_line(exc, 200)}") from None
    if not Path(runfile.path(run, root)).exists():
        try:
            runfile.start(run, repo=ctx.root, root=root)
        except runfile.RunFileError as exc:
            raise drain_errors.DrainStop(f"run file: {one_line(exc, 200)}") from None
    else:
        try:
            owner = runfile.load(run, root).get("repo")
        except runfile.RunFileError as exc:
            raise drain_errors.DrainStop(f"run file: {one_line(exc, 200)}") from None
        if owner != os.path.realpath(ctx.root):
            raise drain_errors.DrainStop(
                f"run file {run} belongs to repo {owner}, not {os.path.realpath(ctx.root)}"
            )
    return run


def dispatch(ctx, bundle):
    """Start a plain bundle's worker through `implement-dispatch`, the one dispatch path:
    claim, then the worker's prompt, which the repo's host session starts as its subagent
    (a spec's slice is one too: `implement-dispatch` reads its base off its parent). A refusal claims and creates nothing, so it
    is the environment's (herdr down, onboarding) and stops the drain rather than looping over
    one ticket. A failure after the claim leaves the claim in place: that is this bundle's
    failed build, not the environment's. A refusal whose cause is a failed GitHub read (exit
    `READ_FAILED_EXIT`) is `ReadFailed`: the ticket was never judged, so it is passed over, not
    a stop. A refusal at a cap (exit `AT_CAP_EXIT`) is neither: drain says `waiting:`, waits in
    `implement-dispatch --await-slot` and dispatches again; a wait that fails stops the drain.
    Several numbers are one clump only when the caller says so (#1701)."""
    which = (["--clump"] if len(bundle) > 1 else []) + [str(n) for n in bundle]
    host = ensure_host(ctx)  # before the claim: a host that cannot start claims nothing
    run = ensure_run(ctx, min(bundle))
    is_agy = drain_config.backend_of(ctx) == drain_config.AGY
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
                run,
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
    hand_over(ctx, host, min(bundle), hand)


def hand_over(ctx, host, anchor, hand):
    """Keep the bundle's host prompt `hand` and submit it to `host`."""
    try:  # a restarted host is handed it again
        prompt_file(ctx, anchor).write_text(hand)
    except OSError as exc:
        drain_shell.say(
            f"not kept: #{anchor}'s host prompt ({one_line(exc, 150)}): a restarted host "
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


# What the finish worker is briefed by, as a worker in any repo reads it.
FINISH_BRIEF = "~/.agents/skills/implement-spec/references/finish.md"
# The implementation tier, as a ticket's worker is (`flow/claude/subagent-tiers.md`).
FINISH_MODEL = "sonnet"


def finish_prompt(ctx, spec):
    """The finish worker's brief: its spec, its branch and the file that says the rest."""
    return (
        f"Read {FINISH_BRIEF} and finish spec #{spec} of {ctx.repo} by it: every slice has "
        f"landed on spec-{spec}. --run {run_id(ctx, spec)} --clump {spec} -- Scratch: sibling "
        f"workers share your session's scratchpad, so keep every scratch file under "
        f"`<scratchpad>/{spec}/`. -- First step, before anything else: git fetch origin, then "
        f"git switch spec-{spec}"
    )


def dispatch_finish(ctx, spec):
    """Start the finish worker of `spec`, whose slices have all landed on `spec-<n>`, as a
    subagent of the host session. `implement-dispatch` prepares tickets only, so drain waits
    for a slot itself and writes the brief; the spec is drain's claim already. The `drain
    bundle:` note goes up just before the prompt: it is what tells the next drain that the
    finish was started, so one is never started twice."""
    while await_slot(ctx):
        drain_shell.say(f"waiting: #{spec}'s finish, no room for a worker")
    host = ensure_host(ctx)
    ensure_run(ctx, spec)
    hand = host_prompt(ctx, [spec], FINISH_MODEL, finish_prompt(ctx, spec))
    drain_shell.asked(
        ctx.tracker.comment,
        spec,
        drain_config.status(f"{drain_config.BUNDLE_NOTE} {spec}"),
    )
    hand_over(ctx, host, spec, hand)


def await_slot(ctx):
    """Block until `implement-dispatch` has room for a worker, or until its wait reaches its own bound: the exit, 0 or
    `AT_CAP_EXIT`. The caller dispatches or waits again, and a box still full is said
    again."""
    out = subprocess.run(
        ["implement-dispatch", "--repo", ctx.root, "--await-slot"],
        capture_output=True,
        text=True,
    )
    if out.returncode not in (0, AT_CAP_EXIT):
        raise drain_errors.DrainStop(
            f"implement-dispatch --await-slot failed: {one_line(out.stderr or out.stdout, 250)}"
        )
    return out.returncode
