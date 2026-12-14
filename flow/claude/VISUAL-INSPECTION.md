# Visual inspection (read when showing me a file, or looking at a rendered page, window, or image, or when an image I pasted did not reach you)

The teaching hook `hooks/teach-visual.sh` shows the matching section on a
session's first `zed`, image-opener (the hook lists them) or `shot-scraper`
call;
`CLAUDE.md` no longer points here (#1413). A dispatched worker's brief
(`implement/SKILL.md` § The brief) carries the pointer too (#1531).

## Showing me a file

**On the laptop.** When Chris says they are on the laptop, hand over a URL the laptop can load (for a local server, `job-run --serve <port> --name <n> -- <command binding 127.0.0.1:<port>>`, which publishes it to the tailnet and prints the URL, and `job-run --stop <n>` when Chris is done; otherwise a published page), not a window opened on the desktop, because desktop Chrome and windows-mcp reach only the desktop and Chris never sees what they open. (Promoted from the weekly-retro inbox, Chris 2026-11-23.)

Open it for me; never print a path and ask me to open it. Why: that hands me
a step your own hands can do.

- A source file: `zed <path>[:line[:col]]` — it lands in the Zed window I
  already have open (the ten repos of `~/src/uberworkspace.code-workspace`).
  `zed` on the WSL PATH is a symlink to the
  Windows install's own launcher
  (`/mnt/c/Users/canef/AppData/Local/Programs/Zed/bin/zed`), which runs
  `zed.exe --wsl caneff@Ubuntu-24.04`; never install a Linux Zed over it. A
  path under `.claude/worktrees` still opens, but Zed's
  `file_scan_exclusions` hides those directories from its tree and search --
  and, because the exclusion turns off the file watcher there, **a tab on such
  a path never reloads when you rewrite the file underneath it.** Re-running
  `zed <path>` only focuses the stale tab. So anything Chris is meant to read
  or paste goes in a git-ignored dir OUTSIDE `.claude/worktrees` (the primary
  checkout's own `.scratch/` is watched and survives a WSL restart); the
  worktree `.scratch/` is for your own intermediates. If a stale tab does
  happen, the palette action is `workspace: reload active item`.
  Switched from `code --reuse-window --goto` on 2026-09-17.
- Launching Zed itself (not opening a file): the Start-menu **Zed (WSL)**
  shortcut runs `Zed.exe --wsl caneff@Ubuntu-24.04 /home/caneff/src`, so a
  cold launch comes up on the WSL tree. `restore_on_startup` is not that
  mechanism — it is `last_session` by default, which restores nothing after
  the last window is closed, and a bare launch then shows `empty project`.
  Use `Zed.exe` (GUI subsystem, takes `--wsl`), never `bin/zed.exe` (console
  subsystem, flashes a console window) in a shortcut. The plain `Zed.lnk` is
  rewritten by Zed's installer on update, which wipes its arguments; the
  separately named `Zed (WSL).lnk` is what survives. `/home/caneff/src` is
  also listed under `wsl_connections` in the Windows
  `AppData/Roaming/Zed/settings.json`, so it shows up in the launchpad.
  Added 2026-09-19.
  A second `Zed.exe --wsl …` launch while Zed is already running (Zed
  1.27.0) hands off to the running instance, logs `error parsing path
  argument`, and opens a local `empty project` window whose terminal is
  pwsh, so herdr never attaches. The taskbar pin is therefore
  **Zed (focus)** (Start menu `Programs/Zed/Zed (focus).lnk`), which runs
  `AppData/Local/Programs/ZedFocus/ZedFocus.exe` (source `ZedFocus.cs` beside
  it): focus an open Zed window, else launch on WSL. Giving the pin a shared
  AppUserModelID does not help — Zed's windows carry none — and changing the
  ID on an already-pinned `.lnk` makes Windows drop the pin. 2026-11-11.

- A web link or rendered HTML page I should look at myself opens in my
  **personal** Chrome profile, never through `wslview` or a bare `start`, with
  the one command that opens it, brings it to the front and confirms it:
  `~/.agents/skills/computer-use/foreground-title.sh --show <url-or-file>
  "<title-part>"`, where `<title-part>` is literal text of the page's
  `<title>`. It runs `"/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"
  --profile-directory=Default`, then reads the foreground window title. Only
  exit 0 means I can see it; otherwise report what it printed, not that the
  page is open. `Default` is
  caneff@gmail.com; `Profile 4` is the mercor.expert work profile. Why:
  Chrome hands an outside link to whichever profile window was used last,
  which may be the work profile. A link I click
  in the terminal still goes to the last-used window; only links you open
  are pinned. That is my opener, not your reader — you read the page
  through `shot-scraper` below.

- An image or sheet I should look at: write it under a temporary name and
  rename it into place only once it is complete, give each round a **fresh
  filename** (never overwrite the one I already opened), decode it before
  opening (`python3 -c "from PIL import Image; Image.open('<f>').verify()"`,
  or `file <f>` naming the image type), and open it **once**, with one named
  opener: my personal Chrome profile, through `~/.agents/skills/computer-use/foreground-title.sh
  --show <f> "<file name>"` (it refuses a missing file and confirms by the
  foreground window title, as above). Each image
  lands as a tab in the Chrome window I already have, so a design loop does not stack up one window
  per image (Chris, 2026-11-30). Tried and dropped: `wslview` (a new Photos window each time), `zed`
  and `zed -e` (a new Zed window each time), IrfanView `/one` (one window, but no tabs). Why: a sheet
  opened mid-write shows truncated, a reused filename serves the previous round from cache, and an
  opener on a missing path shows nothing useful (`wslview` opened Explorer, #1231). In a design loop, every reply that
  changes the picture opens the new render without being asked — the whole
  frame, beside the target at the same scale. Why: I can only rule on the
  image.

## Getting a pasted image to an agent as a file

**When paste itself stopped working** (Ctrl+V or Alt+V attaches nothing or
inserts text, while a Claude in a new window pastes fine), check the socket
first: read `WSL_INTEROP` from `/proc/<claude pid>/environ` and test it with
`[ -S ... ]`. Claude reads the image through `powershell.exe`, and on a dead
socket that lands in Windows session 0, where the clipboard reads empty.
`wsl-interop-repoint.sh` repairs shells, Bash tool calls and each `claude`
launch from a pane shell (its `claude` function, #1625), never a Claude already
running. A pane shell started before that function existed lacks it, so a
restart there inherits the dead socket until the shell sources the script again.
**Preferred fix, no restart (worked 2026-11-11):** the dead path is a file
path Claude resolves on each paste, and `/run/WSL/<pid>_interop` for a dead
pid is simply gone. Point it at a live socket and every stuck Claude pastes
again: `sudo ln -s /run/WSL/<live>_interop /run/WSL/<dead>_interop`, where
`<live>` is a socket that passes `[ -S ]` (the repointed shell's own
`$WSL_INTEROP`). `sudo` because `/run/WSL` is root-owned; WSL itself already
links `1_interop -> 2_interop` this way. It lasts until WSL restarts or the
live socket's process dies; undo with `sudo rm`.

The restart fix: `/exit`, then `claude --resume <session id>` at that pane's
shell; the `claude` function repoints before the binary starts. In a pane shell
older than the function (`type -t claude` prints `file`), source it first:

```
source ~/.agents/skills/flow/bin/wsl-interop-repoint.sh && cd <dir> && claude --resume <session id>
```

A new pane needs no sourcing. Not the cause, each tested that day:
`DISPLAY`, an `xclip` that hangs, the `weston` crash loop, herdr itself.

A paste into a teammate or subagent I have entered is not known to reach it
(`docs/research/2026-09-28-teammate-attach.md`). When I say an image is on my
clipboard, or a paste did not arrive, save the clipboard yourself and read the
file; never ask me to save it. From WSL:

```
out=<stable-dir>/clip-$(date +%Y%m%d-%H%M%S).png
/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile -STA -Command "Add-Type -AssemblyName System.Windows.Forms; \$i=[System.Windows.Forms.Clipboard]::GetImage(); if(\$i){\$i.Save('$(wslpath -w "$out")',[System.Drawing.Imaging.ImageFormat]::Png)}else{exit 3}"
```

Exit 3 means no image on the clipboard; a file copied in Explorer is a file,
not an image, so it also gives 3 (use its path). Exit 1 is a failed save:
`<stable-dir>` must already exist and its path must hold no `'`.
`<stable-dir>` is a git-ignored directory outside `.claude/worktrees`
(§ Showing me a file). Read the file
yourself, or message its absolute path to the teammate, which opens it with
`Read`. Tried 2026-10-04: a 64x64 test PNG round-tripped through the clipboard.

## Reading a rendered page yourself

A **rendered** artifact — an HTML page, a report, a lineup — and any page you
need to *look at* go through `shot-scraper`
(`uv tool install shot-scraper && shot-scraper install`), never a browser GUI
and never your own headless Chrome:

- `shot-scraper accessibility <file-or-url>` — the page as a text tree.
  **Reach for this first**: far cheaper to read than an image, and it answers
  most "did this render right" questions on its own.
- `shot-scraper <file-or-url> -o out.png [-w 1280] [-h 900] [--selector SEL]
  [--wait 500] [--wait-for '<expr>']` — a PNG to read. `--selector` shoots one
  element, which is usually the crop you actually wanted. **Add `--silent`
  whenever the URL itself must not reach the transcript**: this subcommand
  writes `Screenshot of '<url>' written to '<file>'` to *stderr*, so a bare run
  or a `2>&1` prints the whole URL. That is how a 10 KB puzzle link has twice
  been echoed into chat against the rule forbidding it. `accessibility`,
  `javascript` and `html` print no such line.
- `shot-scraper javascript <file-or-url> "<expr>"` — JSON out. It wants an
  **expression**, so wrap statements in an IIFE and reach elements through
  `document.getElementById` (a bare `sort` is not a global); that same IIFE is
  how you fill and click before reading. `-i script.js` for anything longer.
- `shot-scraper html` and `shot-scraper pdf` likewise.

Bare paths work — it prefixes `file:` itself. Never stand up an http server
or a screenshot MCP to read a local page. Why: shot-scraper already reads the
file directly, and a server is one more process to leave running.

## A visible window on my monitor

shot-scraper cannot drive it. That is CDP against the real profile (the
twitch-rules-scroller e2e Chrome on 9333), or `computer-use` for OS-level
control. **Load `computer-use` on my own intent, with you having named
nothing**, when your task needs a visible window inspected or driven. Why:
without it that gap sends you building an http server instead.

## Windows and WSL

My desktop is Windows; WSL (distro `Ubuntu-24.04`) is the shell only. VS Code
runs as a Windows build against WSL, and worktree paths reach Windows
as `\\wsl.localhost\Ubuntu-24.04\...`. Never propose a Linux GUI under WSLg,
driving my UI blind (xdotool), or `wsl --shutdown`. When I say "look", take a
PowerShell-interop screenshot from WSL, crop the region, and read it. When
recommending tools, macOS-only is a non-starter and so is anything needing
one window per repo. Why: a Linux GUI or a blind input tool acts on a display
I cannot see, and `wsl --shutdown` kills every session running in WSL.

**An opener's exit status does not prove a window appeared** (#1625). A shell
whose `WSL_INTEROP` socket is gone reaches Windows session 0, which has no
desktop: `wslview` exited 0 and `chrome.exe` exited 21 with nothing on screen,
and `clip.exe` filled a clipboard nobody reads. Check a window with
`(Get-Process | ? MainWindowTitle -match <name>)`, which took Photos 7 s to fill
after launch, and the clipboard with `Get-Clipboard`. To tell this failure, read
`(Get-Process -Id $PID).SessionId` through `powershell.exe`: 0 is this failure.
A live socket does not settle it either, since some live sockets reach session 0.

`flow/bin/wsl-interop-repoint.sh` (its header names what carries it) moves a
dead `WSL_INTEROP` to a socket reaching a user session, in each new shell and at
each `claude` launch. A Windows MCP server starts through
`flow/bin/windows-session-exec`, which also passes over a live socket reaching
session 0, such as the boot-time `/run/WSL/2_interop`. A shell already running
when its socket died, a Claude already running on a dead socket, and a live
socket reaching session 0 all miss the shell repoint; for those, run the one
call through a new shell, which treats unset as dead:

```
env -u WSL_INTEROP BASH_ENV="$HOME/.agents/skills/flow/bin/wsl-interop-repoint.sh" bash -c '<the call>'
```

If that still reads session 0, `/run/user/$UID/wsl-interop-repoint` says why:
`no-user-session` means no socket reaches one, so nothing here can open a window
until I sign in; `unanswered` means a probe failed or ran out of time, retried
after 10 s.

## Judging visual work

- **Drive it before handing it over.** Before handing Chris a UI build or prototype, drive it yourself at 1366x768 and click every control it adds, because a headless render without interaction lets dead clicks and laptop-size overlaps reach Chris to find. (Promoted from the weekly-retro inbox, Chris 2026-11-23.)
- A visual pass or fix is judged from a picture, never from settings or a
  green log: open every screenshot, frame, or rendered grid a test produced.
  When I say a picture looks wrong, screenshot the exact window I named (the
  e2e profile when e2e is the subject) before claiming a fix. Never delete
  evidence artifacts from earlier runs; a new run writes beside them. After
  any multi-attempt visual fix, write the failure path to a durable file
  unprompted. Why: a green log says nothing about what a pixel looks like, and
  a deleted artifact is the only evidence of what an earlier run showed.
- A batch of visual artifacts for me to review — screenshots, frames, audit
  findings — ships as ONE collected HTML page in a durable git-ignored dir
  inside the workspace, never loose files, never under /tmp; long reports use
  expandable sections. Audit reports look like the other audits' reports.
  Why: loose files and /tmp paths get lost or wiped before I review them.
- Dense image (chart, screenshot, board photo): crop and enlarge the region
  of interest before answering — don't squint at the full frame. Pillow and
  OpenCV are installed for bare `python3` (`import PIL, cv2`). Why: detail in
  a full frame is downscaled past reading.
- Any SudokuPad page an agent loads, drives, records or screenshots, in any
  repo, has SudokuPad's peeking Sven turned off: the `hidesvenpeek` setting,
  persisted in the browser profile so it holds however the page is reached (a
  link click, Back, Forward), not only on URLs that carry
  `?setting-hidesvenpeek=1`. Why: Sven peeks from a board corner and lands in
  every crop, frame and golden; I have asked for it off in every repo
  (2026-11-17, twitch-rules-scroller #1339's recording; #701 hid it only on
  fixture URLs).

### Tuning toward a mockup

- The mockup is the whole spec: reproduce its shapes, extents, colours and
  lane order as given, and add no constraint or idea of your own. First
  measure its features from its pixels (where each band enters and leaves
  the frame, lane order per band, width changes along it) and check every
  render against that list. Every claim about a render is read from the
  render's own pixels, never from the parameters meant to produce it; a
  constraint Chris states about the picture (what may sit on which colour)
  is checked by computation over the render and reported as a pass count.
  Why: free-hand edits drift back to shapes he rejected.
- A tuning round changes only what Chris named and holds everything else
  fixed, shown beside the previous version with the exact values changed.
  Every variant he has seen keeps its own name and files and is never
  overwritten; a variant he picks is frozen (source committed, rebuild
  command recorded) and rebuilt once to confirm it reproduces
  byte-identical. Why: a round that moves two things cannot be judged, and
  he often returns to an earlier state.
- When Chris rejects a second attempt at the same target, stop rendering:
  say in plain words what the shape is, how it will be built and what it
  will be checked against, then wait for his go. Why: fast free-hand retries
  move further from the target each round.
