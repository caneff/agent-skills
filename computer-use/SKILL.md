---
name: computer-use
description: Drive or inspect a visible Windows window from WSL — read a window's title or content, click, type, or screenshot it. Use when Chris says "look at that window", "click X in <app>", "what does <window> say", or otherwise names a specific visible window or app to inspect or control, and when your own task needs a visible window on his desktop inspected or driven.
---

# computer-use

Chris's desktop is Windows; WSL is the shell only. This skill reaches the real
Windows desktop from here — two backends, in order of preference. Load it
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

**1. `winapp ui` — primary.** Microsoft's `winapp` CLI (MIT, checked at
`0.9.0`): a plain command with no server, run through this skill's
`winapp-ui.sh`, which starts it in the signed-in session with telemetry off.

```bash
wa=~/.agents/skills/computer-use/winapp-ui.sh
$wa list-windows                          # HWNDs and titles; -a <app> filters
$wa inspect -w <hwnd> --interactive       # the controls and their selectors
$wa get-value <selector> -w <hwnd>        # also: search <text>
$wa invoke <selector> -w <hwnd>           # press by name: no mouse, no focus
$wa set-value <selector> "<text>" -w <hwnd>
$wa screenshot -w <hwnd> -o "$(wslpath -w <png>)"   # also when covered
$wa click <selector> -w <hwnd>            # or --at x,y for what is not in the tree
$wa send-keys "ctrl+s" -w <hwnd> --via send-input
```

Name the window with `-w <hwnd>` on every call. `$wa <verb> --help` has the
rest. A missing exe names its own fix:
`winget.exe install --id Microsoft.WinAppCli`.

- **Raise first for real input.** `click`, `drag` and
  `send-keys --via send-input` are refused (exit 1, `foreground_not_target`)
  while their window is not in front, and `winapp` cannot raise it here:
  § Before each Type. `inspect`, `search`, `get-value`, `invoke` and
  `set-value` need no raise.
- **Send keys with `--via send-input`.** The default does not check that the
  window came to the front.
- **A key name it does not know is typed as text**, and the call exits 0.
  Named keys stop at `f16`: `send-keys f24` types the letters `f24`. Write
  `enter`, not `{Enter}`.
- **A Chrome checkbox can report failure and be on.**
  `invoke <box> --action toggle-on` exits 1 with "did not reach the requested
  ToggleState_On state". Read the state with `search` before repeating, or the
  second try switches it off.
- **Reading a Chrome window turns on its accessibility mode**, probably until
  that Chrome restarts: do not read a browser this way while timing it.
- **No move or resize verb.** Use a few lines of PowerShell.

**2. PowerShell UI Automation — the zero-install floor.** In-box on Windows
PowerShell 5.1, nothing to install. Reaches window
enumeration, control-pattern inspection, `SendKeys` input, and
`System.Drawing` capture — window-level only, no browser DOM. Use this when
`winapp` isn't installed, or for anything that's just "is the window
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

## Before each Type

Real input lands on the desktop Chris may be using. Before **each** real input
(a `click` or `drag`, and each send of keys, `send-keys` or PowerShell
`SendKeys`), check the window in front.

With `winapp`, raise the target by its handle, which also confirms it is the
one in front:

```bash
~/.agents/skills/computer-use/foreground-title.sh --window <hwnd>
```

Exit 0: that handle is in front. 1: it is not, naming what is. 2: the handle is
not an open window, or the front could not be read. `winapp` cannot raise it
itself (microsoft/winappCli 1451): remove this form when winappCli 1451 is
fixed and `winapp ui focus` works here.

PowerShell `SendKeys` names no window, so compare the title in front with the
window you mean to type into:

```bash
~/.agents/skills/computer-use/foreground-title.sh "<part of the target's title>"
```

Give the most specific part of the title (the page or file name, not `Chrome`).

Either way, go on only on exit 0. **On any other exit, stop**: send no input,
and tell Chris which window the command says is in front. A title that could
not be read is not a match. Run the check again before the next input: an
earlier pass says nothing about focus now.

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

Further off than it looked. On build `26300.10253` (2026-12-25) `odr.exe` was
not found and the `Windowing` and `WindowUnderstanding` files were gone, and
Microsoft's containment runs its servers in a separate session with no access to
the windows the user is using
(`docs/research/2026-12-25-windows-desktop-control.md`).
