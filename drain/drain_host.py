"""The repo's host session when it is lost, and a spec parent handed to it as a spec run
(spec #2583). The contract: `drain/CONTRACT.md`."""

import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_shell
import runfile
from scratch_run import one_line

# A spec run's slots: `/implement-spec`'s own default.
SPEC_SLOTS = 5
# What a resumed spec run's brief ends with.
RESUME_NOTE = (
    " -- Resumed run: its workspace and run file are kept; "
    "implement-spec/SKILL.md § Open the run says how to reopen it."
)


def spec_brief(n):
    """The line a spec run starts from, as the host session is typed it."""
    return (
        f'/implement-spec {n} --slots {SPEC_SLOTS} --controller "{drain_config.CONTROLLER}"'
        + RESUME_NOTE
    )


def hand_spec(ctx, n):
    """Hand spec parent `n` to the repo's host session as a resumed spec run: the host is
    started (or resumed) first, then typed the run's brief, which tells it to reopen its run
    file. The claim is the stopped drain's, so a failure is the environment's."""
    host = drain_dispatch.ensure_host(ctx)
    try:
        drain_dispatch.prompt(ctx, host, spec_brief(n))
    except drain_errors.DrainError as exc:
        raise drain_errors.DrainStop(
            f"the host session {host} took no prompt: {exc}"
        ) from None


def restart_text(ctx, anchor):
    """What a host session started again is told about a plain bundle: its run file, where its
    worker is listed, and how to start a worker that died with the old session again: in the
    dead worker's kept worktree, which holds the branch `implement-<anchor>` and its commits,
    since a new isolation worktree could not check that branch out (git refuses a branch
    another worktree holds). A first prompt that was not kept, or a clump that cannot be read,
    is said in the text, never left out."""
    backend = drain_config.backend_of(ctx)
    is_agy = backend == drain_config.AGY
    branch = drain_claims.branch_of(anchor, drain_config.TICKET)
    missing = "its run file has no clump for it"
    run = drain_dispatch.scoped_run_id(ctx, anchor)
    try:
        run = drain_dispatch.run_id(ctx, anchor)
        first = drain_dispatch.prompt_file(ctx, anchor).read_text()
        worker = drain_claims.subagent_clump(ctx, branch)
    except OSError as exc:
        first, worker = "", None
        missing = f"its first prompt was not kept ({one_line(exc, 100)})"
    except runfile.RunFileError as exc:
        first, worker = "", None
        missing = f"its run file cannot be read ({one_line(exc, 100)})"
    if first and worker:
        tree = worker[1]["workspace"]
        tickets = ",".join(map(str, worker[1]["tickets"]))
        if is_agy:
            sb_branch = worker[1].get("subagent_branch")
            if not sb_branch:
                first, missing = "", "its clump has no subagent_branch"
            else:
                again = (
                    " A worker that does not answer died with the old session. Start it again with "
                    f'`invoke_subagent` (`TypeName: "self"`, `Workspace: "inherit"`, `Model: "flash"`, '
                    f'`Role: "Worker {anchor}"`), its `Prompt` this line followed by the prompt below: '
                    f"`Your workspace is {tree}, already on {branch} with the last worker's commits: "
                    "work only there, and skip your brief's step that creates the branch.` Then run "
                    f"`python3 ~/.agents/skills/implement-spec/runfile.py clump {run} --tickets "
                    f"{tickets} --agent <new conversationId> --workspace {tree} --backend agy "
                    f"--subagent-branch {sb_branch}`. The prompt:\n<<<\n{first}\n>>>"
                )
        else:
            again = (
                " A worker that does not answer died with the old session. Start it again with one Agent "
                "call, run_in_background true and NO isolation, its prompt this line followed by the "
                f"prompt below: `Your workspace is {tree}, already on {branch} with the last worker's "
                "commits: cd there and work only there, and skip your brief's step that creates the "
                "branch.` Then run `python3 ~/.agents/skills/implement-spec/runfile.py clump "
                f"{run} --tickets {tickets} "
                f"--agent <new agent id> --workspace {tree}`. The prompt:\n<<<\n{first}\n>>>"
            )
    if not (first and worker):
        again = (
            f" A worker that does not answer died with the old session, and {missing}: say so in "
            "one line and end your turn, starting nothing."
        )
    forward = drain_dispatch.forward_prompt(
        run, worker[1]["tickets"] if worker else (), backend=backend
    )
    if is_agy:
        return (
            "Unattended drain host, started again: the session that held this bundle's worker was lost. "
            f"Run `python3 ~/.agents/skills/implement-spec/runfile.py resume --repo {ctx.root}` to list "
            f"the unsettled workers of run `{run}` (each `conversationId` appears after `subagent`), "
            "call `send_message` with `Recipient` set to each one's `conversationId` to carry on, "
            f"then end your turn.{again} Kill a subagent (`manage_subagents(kill)`) only after its "
            f"clump is settled and `merge-cleanup` has run, never before. {forward} Ask nobody: "
            "drain reads the run file and the PR."
        )
    return (
        "Unattended drain host, started again: the session that held this bundle's worker was lost. "
        f"Run `python3 ~/.agents/skills/implement-spec/runfile.py resume --repo {ctx.root}` to list "
        f"the unsettled workers of run `{run}` with their agent ids "
        "(`implement/SKILL.md` § After a compaction or `claude --resume`), `SendMessage` each one to "
        f"carry on, then end your turn.{again} {forward} Ask nobody: drain reads the run "
        "file and the PR."
    )


def restart(ctx, anchor, spec):
    """Start the lost host session again, resuming its claude session when one is recorded
    (`ensure_host`), and hand it the bundle's run file to continue from. For a spec parent
    the run file is the spec run's own: it is briefed as a resumed run. Said, never silent."""
    if spec:
        hand_spec(ctx, anchor)
    else:
        host = drain_dispatch.ensure_host(ctx)
        try:
            drain_dispatch.prompt(ctx, host, restart_text(ctx, anchor))
        except drain_errors.DrainError as exc:
            raise drain_errors.DrainError(
                f"the host session {host} took no prompt after it was restarted: {exc}"
            ) from None
    drain_shell.say(
        f"restarted: the host session {drain_dispatch.host_name(ctx)} was gone with #{anchor} "
        "unfinished; started it again and sent it the run file to resume from"
    )
