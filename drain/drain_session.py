"""`drain`'s host session and `agy` preconditions. The contract: `drain/CONTRACT.md`."""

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

# No drain, implement or spec path calls these; each costs a server per host.
MCP_HOST_DENY = ("windows-mcp", "nvidia-broadcast", "google-docs")
ONBOARDING = Path(".gemini") / "antigravity-cli" / "cache" / "onboarding.json"


def pane_of(info):
    result = (info or {}).get("result", {})
    for key in ("root_pane", "pane"):
        if isinstance(result.get(key), dict) and result[key].get("pane_id"):
            return result[key]["pane_id"]
    return None


def session_file(ctx):
    suffix = "-agy" if drain_config.backend_of(ctx) == drain_config.AGY else ""
    return Path(ctx.log_dir, f"host-{ctx.repo.replace('/', '__')}{suffix}.session")


def record_session(ctx, info):
    """Best effort: a host with no session recorded is started fresh when it is lost."""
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
    """Raise `DrainStop` unless `agy` is on PATH, logged in and onboarded. Call before any
    ticket is claimed or chosen."""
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
    """`--strict-mcp-config --mcp-config <file>`: `~/.claude.json`'s user-scope servers minus
    `MCP_HOST_DENY`. The file is 0600: headers and env hold keys that must stay off the
    command line. An unreadable `~/.claude.json` gives `[]`: the host loads every server."""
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
    """Return `name` once the repo's controller session is live: an active one reused, else
    one started or resumed in a new tab."""
    if drain_config.backend_of(ctx) == drain_config.AGY:
        agy_preconditions()
    for look in range(drain_config.LOOK_ERRORS):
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
