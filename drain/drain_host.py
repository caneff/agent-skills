"""The repo's host session when it is lost, and a spec parent handed to it as a spec run
(spec #2583). The contract: `drain/CONTRACT.md`."""

import subprocess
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


def spec_brief(n, resume=False):
    """The line a spec run starts from, as the host session is typed it."""
    return (
        f'/implement-spec {n} --slots {SPEC_SLOTS} --controller "{drain_config.CONTROLLER}"'
        + (RESUME_NOTE if resume else "")
    )


def ignore_workspaces(ctx):
    """Make git ignore the workspace under the repo, as the dispatcher does for every
    workspace it makes: `/.claude/worktrees/` in `info/exclude`, or `/.claude` when that is a
    symlink. Said, never silent, when it cannot."""
    link = Path(ctx.root, ".claude").is_symlink()
    path = ".claude" if link else ".claude/worktrees/x"
    line = "/.claude" if link else "/.claude/worktrees/"
    if not drain_shell.run_group(["git", "check-ignore", "-q", path], ctx.root, 30)[0]:
        return
    code, rel = drain_shell.run_group(
        ["git", "rev-parse", "--git-path", "info/exclude"], ctx.root, 30
    )
    try:
        if code:
            raise OSError(rel)
        exclude = Path(ctx.root, rel.strip())
        old = exclude.read_text() if exclude.exists() else ""
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(
            old + ("" if old.endswith("\n") or not old else "\n") + line + "\n"
        )
    except OSError as exc:
        raise drain_errors.DrainError(
            f"git does not ignore {path}: {one_line(exc, 150)}"
        ) from None


def prepare_spec(ctx, n):
    """The spec's integration branch, then its claim and its workspace `spec-<n>`, as
    a spec run needs them: a hosted spec run has no dispatcher to make them. A refusal before the claim claims nothing."""
    out = subprocess.run(
        ["implement-dispatch", "--repo", ctx.root, "--spec", str(n), "--branch-only"],
        capture_output=True,
        text=True,
    )
    said = one_line(out.stderr or out.stdout, 250)
    if out.returncode == drain_dispatch.READ_FAILED_EXIT:
        raise drain_errors.ReadFailed(said)
    if out.returncode:
        raise drain_errors.DrainStop(
            f"implement-dispatch --branch-only refused: {said}"
        )
    branch = drain_claims.branch_of(n, drain_config.SPEC)
    start = "origin/" + (ctx.default if "none (1 slice)" in out.stdout else branch)
    with drain_claims.claim_lock(ctx):  # the lock `implement-dispatch` claims under
        view = drain_shell.issue_view(ctx, n, "labels")
        if drain_config.CLAIMED in drain_shell.labels_of(view):
            raise drain_errors.DrainStop(
                f"#{n} was claimed while drain was starting it"
            )
        drain_shell.asked(  # as `implement-dispatch`'s claim: labelled and assigned
            lambda: ctx.tracker.relabel(
                n, [drain_config.CLAIMED], [drain_config.READY], assign="@me"
            )
        )
    tree = drain_claims.workspace_of(ctx, branch)
    ignore_workspaces(ctx)
    code, text = drain_shell.run_group(
        ["git", "worktree", "add", "-q", "--no-track", "-b", branch, tree, start],
        ctx.root,
        120,
    )
    if not code:  # where the branch started, which merge-cleanup reads (#1464)
        code, text = drain_shell.run_group(["git", "rev-parse", start], ctx.root, 30)
        if not code:
            code, text = drain_shell.run_group(
                ["git", "config", f"branch.{branch}.forkpoint", text.strip()],
                ctx.root,
                30,
            )
    if code:
        raise drain_errors.DrainError(
            f"making the workspace {branch} failed: {one_line(text, 150)}"
        )
    if Path(tree, "package-lock.json").is_file():  # as the dispatcher does (#1624)
        script = str(Path.home() / ".agents/skills/common/scratch_run.py")
        code, text = drain_shell.run_group(
            ["python3", script, "install", tree, "900"], tree, 1000
        )
        if code:
            raise drain_errors.DrainError(f"npm install failed: {one_line(text, 150)}")


def hand_spec(ctx, n, resume=False):
    """Hand spec parent `n` to the repo's host session as a spec run: the host is started
    (or resumed) first, the spec claimed and its workspace made, then the host is typed the
    spec run's brief. With `resume` the workspace is kept and nothing is claimed: the brief
    tells the run to reopen its run file. A claim that stands after a failure is the
    bundle's failed build."""
    host = drain_dispatch.ensure_host(ctx)
    if not resume:
        # the spec-run and box caps hold as for a dispatched spec run (#2152)
        while drain_dispatch.await_slot(ctx, spec=n) == drain_dispatch.AT_CAP_EXIT:
            drain_shell.say(f"waiting: #{n} no spec-run slot yet")
        prepare_spec(ctx, n)
    try:
        drain_dispatch.prompt(ctx, host, spec_brief(n, resume))
    except drain_errors.DrainError as exc:
        # a resumed run's claim is the stopped drain's: the failure is the environment's
        fail = drain_errors.DrainStop if resume else drain_errors.DrainError
        raise fail(f"the host session {host} took no prompt: {exc}") from None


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
        hand_spec(ctx, anchor, resume=True)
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
