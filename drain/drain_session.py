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
from scratch_run import one_line

# No drain, implement or spec path calls these; each costs a server per host (#3130).
MCP_HOST_DENY = ("windows-mcp", "nvidia-broadcast", "google-docs")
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
    suffix = "-agy" if drain_config.backend_of(ctx) == drain_config.AGY else ""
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
    `DrainStop` before any ticket is claimed or chosen when any precondition is missing."""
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


def host_mcp_args():
    """`--strict-mcp-config --mcp-config <file>` for a claude host: `~/.claude.json`'s
    user-scope servers minus `MCP_HOST_DENY`, built now so no second copy of the
    registrations exists. The file is 0600: a server's headers and env hold keys that
    must stay off the host's command line. An unreadable `~/.claude.json` says so and
    gives `[]`: the host loads every server. Project-scope and `.mcp.json` servers
    are not loaded by a strict host."""
    path = Path.home() / ".claude.json"
    try:
        servers = json.loads(path.read_text())["mcpServers"]
        if not isinstance(servers, dict):
            raise ValueError("mcpServers is not an object")
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(
            f"drain: cannot read MCP servers from {path} ({one_line(str(e))}); "
            "the host starts with all of them",
            file=sys.stderr,
        )
        return []
    kept = {k: v for k, v in servers.items() if k not in MCP_HOST_DENY}
    out = Path.home() / ".cache" / "drain-host-mcp.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"mcpServers": kept}, f)
    return ["--strict-mcp-config", "--mcp-config", str(out)]


def _start_agent(name, kind, pane, resume_flag, resume, tail):
    """`herdr agent start` of `kind` in `pane`, resuming `resume` via `resume_flag` when
    recorded and falling back to a fresh session in the same pane on failure."""
    base = ["agent", "start", name, "--kind", kind, "--pane", pane, "--"]
    if resume:
        try:
            shellcmd.herdr(
                [*base, resume_flag, resume, *tail],
                timeout=drain_config.HERDR_SECONDS,
            )
        except shellcmd.CmdError:
            pass
        else:
            return
    shellcmd.herdr([*base, *tail], timeout=drain_config.HERDR_SECONDS)


def start_host(ctx, name):
    """Create a host tab in `ctx.root`'s herdr workspace and launch `claude` or `agy`."""
    is_agy = drain_config.backend_of(ctx) == drain_config.AGY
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
        settings = json.dumps({"trustedWorkspaces": [root]}, separators=(",", ":"))
        tail = [
            "--mode",
            "accept-edits",
            "--model",
            drain_config.AGY_HOST_MODEL,
            "--settings",
            settings,
        ]
        _start_agent(name, drain_config.AGY, pane, "--conversation", resume, tail)
    else:
        mods = str(Path.home() / ".agents/skills/flow/mods")
        _start_agent(
            name,
            drain_config.CLAUDE,
            pane,
            "--resume",
            resume,
            ["--model", "sonnet", "--plugin-dir", mods, *host_mcp_args()],
        )
    # best effort: a prompt typed while the host boots waits in its input
    shellcmd.herdr(
        ["agent", "wait", name, "--until", "idle", "--timeout", "60000"],
        ok=(0, 1),
        timeout=90,
    )


def ensure_host(ctx, name, get_info):
    """Ensure the repo's controller session `name` is live (reusing an active one or
    starting/resuming one in a new tab), checking `agy` preconditions first on `agy`."""
    if drain_config.backend_of(ctx) == drain_config.AGY:
        agy_preconditions()
    for look in range(drain_config.LOOK_ERRORS):  # a look that errors is tried again
        try:
            info = get_info(name)
            if info:
                record_session(ctx, info)
                return name
            break
        except drain_errors.DrainStop:
            if look == drain_config.LOOK_ERRORS - 1:
                raise
    try:
        start_host(ctx, name)
        record_session(ctx, get_info(name))
    except (shellcmd.CmdError, ValueError, KeyError, OSError) as exc:
        raise drain_errors.DrainStop(
            f"the host session {name} could not be started: {one_line(exc, 150)}"
        ) from None
    return name
