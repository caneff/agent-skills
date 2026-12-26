---
name: computer-use
description: Drive or inspect a visible Windows window from WSL — read a window's title or content, click, type, or screenshot it. Use when Chris says "look at that window", "click X in <app>", "what does <window> say", or otherwise names a specific visible window or app to inspect or control, and when your own task needs a visible window on his desktop inspected or driven.
---

# computer-use

Chris's desktop is Windows; WSL is the shell only. This skill reaches the real
Windows desktop from here — three backends, in order of preference. Load it
when Chris names a window, app, or on-screen thing for you to look at or
drive, and on your own when your task needs a visible window inspected or
driven (`~/.agents/skills/flow/claude/VISUAL-INSPECTION.md` § A visible
window on my monitor). It is not how Chris is shown something (see
`~/.agents/skills/flow/claude/VISUAL-INSPECTION.md` § Showing me a file).
A rendered HTML page you need to read yourself goes through `shot-scraper`
(see below).

Never `xdotool`, WSLg, or any Linux-GUI approach: it acts on a display Chris
can't see. Never `wsl --shutdown`.

## Backends

**1. Windows-MCP — primary.** MCP server (CursorTouch, MIT, pinned `0.8.5`)
run as `windows-mcp.exe` over WSL interop. Covers both native windows and, via
`use_dom=True`, the DOM of a real Chrome/Edge/Firefox window — the one thing
PowerShell UI Automation can't do. Tools: `Snapshot`/`Screenshot` for state,
`Click`/`Type`/`Scroll`/`Move`/`Shortcut`/`WaitFor` for input, `App` for
launching and resizing. Install it on the Windows side with
`uv.exe tool install windows-mcp==0.8.5`, then register it from WSL (get
`<user>` with `powershell.exe -NoProfile -Command '$env:USERNAME'`):

```
claude mcp add windows-mcp --transport stdio -s user \
  -e OPENBLAS_NUM_THREADS=1 -e WSLENV=OPENBLAS_NUM_THREADS -- "$HOME/.agents/skills/flow/bin/windows-session-exec" "$HOME/.agents/skills/flow/bin/mcp-exit-log" windows-mcp /mnt/c/Users/<user>/.local/bin/windows-mcp.exe serve
```

`windows-session-exec` puts the server on a socket reaching the signed-in
session; without it a session-0 server finds no desktop (#2201).
The two `-e` values stop numpy's OpenBLAS (imported by the server's
`dxcam`) from committing about 0.9 GB of Windows memory per server, 171 MB
with them (#3129).
`flow/install-check.sh` names a Windows MCP server registered without the
launcher, and `windows-mcp` registered without those two values.

**When a call fails with `Connection closed`**, the server has ended. Read
`~/.cache/mcp-exit/windows-mcp.log` before reconnecting. Every session appends
to it, so take the line whose `client` is your Claude process (`echo $PPID` in
a Bash call). It holds the time, the exit code or signal and the last stderr
lines (`flow/bin/mcp-exit-log`'s docstring names the fields). No line for that
death means the wrapper was killed, never ran or could not write the log.

It also ships `PowerShell`, `Registry`, `Process` and `FileSystem` tools — a
wide grant. Treat those four as arbitrary-code-execution-on-Windows; don't
reach for them casually. First run installs Windows-side dependencies and can
time out — that's not a broken server, restart it.

**2. PowerShell UI Automation — the zero-install floor.** In-box on Windows
PowerShell 5.1, no `uv`, no MCP, nothing to register. Reaches window
enumeration, control-pattern inspection, `SendKeys` input, and
`System.Drawing` capture — window-level only, no browser DOM. Use this when
Windows-MCP isn't registered yet, or for anything that's just "is the window
there / bring it forward / read its title / screenshot it." `inspect-windows.ps1`
in this skill's own directory enumerates every top-level window's
`Name`/`ClassName`; run it (or any other `.ps1`) with an absolute path so the
command isn't cwd-dependent:

```bash
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w ~/.agents/skills/computer-use/inspect-windows.ps1)"
```

A one-liner works too, but heredoc quoting crosses the WSL/Windows boundary
badly — write the script to a file and pass `-File` rather than fighting
`-Command` quoting.

**3. Terminator (mediar-ai) — second choice for the browser half.** Rust
UI-automation engine with an MCP server and a Chrome extension that drives
the real, already-logged-in browser session — no relogin, keeps cookies and
auth, and sidesteps both Chrome 136+'s default-profile block and the NAT
loopback problem that rules out CDP. Reach for it only if Windows-MCP's
`use_dom=True` doesn't read a page well enough. No documented WSL bridge (its
README never mentions WSL); the Windows-side npm package trails its own repo
by two tags. Register with the Windows-side npm binary through the same
`powershell.exe` bridge pattern as Windows-MCP:

```
claude mcp add terminator --transport stdio -s user -- powershell.exe -Command "npx.cmd -y terminator-mcp-agent@0.24.28"
```

Pinned to the npm version the line actually fetches (`0.24.28`, itself two
tags behind the repo's `v0.24.32`) rather than `@latest` — the skew is the
whole reason this is second choice, and `@latest` would silently outrun the
number this file cites.

## Before each Type

Keystrokes land in whatever window has focus, and Chris may be using the
desktop. Before **each** `Type` (and each `Shortcut` or `SendKeys` that sends
keys), whichever backend sends it, read the foreground window title and
compare it with the window you mean to type into:

```bash
~/.agents/skills/computer-use/foreground-title.sh "<part of the target's title>"
```

Type only on exit 0. **On any other exit, stop**: send no keys, and tell Chris
which window the command says is in front. Exit 2 means the title could not be
read, which is not a match. Give the most specific part of the title (the page
or file name, not `Chrome`), and run the check again before the next `Type`:
an earlier pass says nothing about focus now.

To bring any program's window to the front by its handle (for `winapp ui`, which
refuses keys and clicks to a window behind another; microsoft/winappCli 1451),
run `foreground-title.sh --window <hwnd>`: exit 0 when that same handle is in
front, 1 naming what is, 2 for a handle that is not an open window. Remove
this form when winappCli 1451 is fixed and `winapp ui focus` works here.

## What doesn't apply here

- **Claude Code's built-in `computer-use` MCP server** — macOS only, absent
  from `claude mcp list` on this machine.
- **Claude in Chrome** — states WSL is unsupported.
- **Playwright/CDP** — browser-only, and the Windows loopback port is
  unreachable under this machine's `nat` WSL networking mode; would need
  Windows-side `node.exe` even if it worked.
- **shot-scraper** — covers rendering an HTML page you produced, headless.
  Can't read the real logged-in visible Chrome window or a native window;
  that gap is what this skill fills.

## The destination: Windows' own first-party MCP servers

Build `26200.9445` staged first-party `WindowUnderstanding` and
`Windowing` MCP manifests (MIT, Microsoft) declaring `get_window_list`,
`get_window_ui_context`, `invoke_control`, `invoke_action`, `snap_window`,
`close_window` — real window inspection and input, no third party. Not
reachable on 2026-12-23: the build, now `26300.10253`, meets the MCP-host
quickstart's `26220.7262+`, but `odr.exe` is still absent. No first-party
server covers a browser DOM. Re-check when `Get-Command odr.exe` finds it, and
drop Windows-MCP and Terminator in its favor if it clears the same bar.
