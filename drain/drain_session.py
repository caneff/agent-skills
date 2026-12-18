"""Host-session startup, session-id recording, and `agy` preconditions for `drain`.
The contract: `drain/CONTRACT.md`.
"""

import json
import os
import shutil
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import agy_session
import drain_config
import drain_errors
import shellcmd

ONBOARDING = Path(".gemini") / "antigravity-cli" / "cache" / "onboarding.json"


def pane_of(info):
    """The pane id in a `herdr tab create` answer, else `None`."""
    result = (info or {}).get("result", {})
    for key in ("root_pane", "pane"):
        if isinstance(result.get(key), dict) and result[key].get("pane_id"):
            return result[key]["pane_id"]
    return None


def session_file(ctx):
    """Where the host session's id is kept, so a lost host is resumed (`claude --resume`
    or `agy --conversation`) and not replaced."""
    suffix = (
        "-agy"
        if getattr(ctx, "backend", drain_config.CLAUDE) == drain_config.AGY
        else ""
    )
    return Path(ctx.log_dir, f"host-{ctx.repo.replace('/', '__')}{suffix}.session")


def record_session(ctx, info):
    """Keep the host's session id from its herdr record. Best effort: a host with none
    recorded is started fresh when it is lost."""
    try:
        sid = info["agent_session"]["value"]
        session_file(ctx).write_text(str(sid))
    except (KeyError, TypeError, OSError):
        pass


def recorded_session(ctx):
    try:
        return session_file(ctx).read_text().strip() or None
    except OSError:
        return None


def agy_preconditions():
    """Verify `agy` is on PATH, logged in with a refresh token, and onboarded; raise
    `DrainStop` before any ticket is claimed when any precondition is missing."""
    if not shutil.which("agy"):
        raise drain_errors.DrainStop("agy is not on PATH")
    problem = agy_session.login_problem()
    if problem:
        raise drain_errors.DrainStop(problem)
    onboarding = Path.home() / ONBOARDING
    if not onboarding.is_file():
        raise drain_errors.DrainStop(
            f"agy onboarding is incomplete: {onboarding} is missing"
        )


def start_claude(name, pane, mods, resume):
    """`herdr agent start` of the host's `claude` in `pane`, resuming session `resume` when
    one is given; a resume that fails starts a fresh session in the same pane."""
    base = ["agent", "start", name, "--kind", "claude", "--pane", pane, "--"]
    tail = ["--model", "sonnet", "--plugin-dir", mods]
    if resume:
        try:
            shellcmd.herdr(
                [*base, "--resume", resume, *tail], timeout=drain_config.HERDR_SECONDS
            )
        except shellcmd.CmdError:
            pass
        else:
            return
    shellcmd.herdr([*base, *tail], timeout=drain_config.HERDR_SECONDS)


def start_agy(name, pane, root, resume):
    """`herdr agent start` of the host's `agy` in `pane` with session-only trust for
    `root` (leaving settings files untouched), resuming `resume` with `--conversation`
    when recorded; a failed resume falls back to a fresh session in the same pane."""
    base = ["agent", "start", name, "--kind", "agy", "--pane", pane, "--"]
    settings = json.dumps({"trustedWorkspaces": [root]}, separators=(",", ":"))
    tail = [
        "--mode",
        "accept-edits",
        "--model",
        drain_config.AGY_HOST_MODEL,
        "--settings",
        settings,
    ]
    if resume:
        try:
            shellcmd.herdr(
                [*base, "--conversation", resume, *tail],
                timeout=drain_config.HERDR_SECONDS,
            )
        except shellcmd.CmdError:
            pass
        else:
            return
    shellcmd.herdr([*base, *tail], timeout=drain_config.HERDR_SECONDS)


def start_host(ctx, name, is_agy):
    """Create a host tab in `ctx.root`'s herdr workspace and launch `claude` or `agy`."""
    listing = json.loads(
        shellcmd.herdr(["workspace", "list"], timeout=drain_config.HERDR_SECONDS).stdout
    )
    root = os.path.realpath(ctx.root)
    workspace = next(
        (
            w["workspace_id"]
            for w in listing["result"]["workspaces"]
            if os.path.realpath(
                (w.get("worktree") or {}).get("checkout_path") or "/nonexistent"
            )
            == root
        ),
        None,
    )
    made = shellcmd.herdr(
        [
            "tab",
            "create",
            *(["--workspace", workspace] if workspace else []),
            "--cwd",
            ctx.root,
            "--label",
            "host-agy" if is_agy else "host",
            "--no-focus",
        ],
        timeout=drain_config.HERDR_SECONDS,
    )
    pane = pane_of(json.loads(made.stdout))
    if not pane:
        raise drain_errors.DrainStop(
            f"herdr tab create named no pane: {made.stdout[:150]}"
        )
    resume = recorded_session(ctx)
    if is_agy:
        start_agy(name, pane, root, resume)
    else:
        start_claude(name, pane, str(Path.home() / ".agents/skills/flow/mods"), resume)
    # best effort: a prompt typed while the host boots waits in its input
    shellcmd.herdr(
        ["agent", "wait", name, "--until", "idle", "--timeout", "60000"],
        ok=(0, 1),
        timeout=90,
    )
