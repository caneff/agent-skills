# Is there a better way than windows-mcp to control the Windows desktop?

Updates [2026-09-12-computer-use-tools-after-orca.md](2026-09-12-computer-use-tools-after-orca.md),
which chose windows-mcp 0.8.5. Same limits as that note, outside § Trial results so far: nothing
was installed, registered, focused or clicked. Labels: **measured** = run on this machine on 2026-12-25; **source** = the
cited page or code says it; **inferred** = my reading, not tested.

## Answer

**Switch to Microsoft's `winapp` CLI (`winapp ui …`, 0.9.0, MIT), once it passes the trial
below, and then unregister windows-mcp.** It is a plain command, not a server. Every call names
its window, real-key and mouse calls refuse when that window is not in front, and concurrent
sessions take turns on the desktop. Those are the three pains windows-mcp still has in its
newest release.

It is only partly proven here (§ Trial results so far). Its docs do not mention WSL or Qt, and they rate Chromium trees as
partial. OBS and Chrome are what the trial has to settle.

If the trial fails, stay on windows-mcp, move to 0.9.1 with the four system tools excluded, and
keep `foreground-title.sh`.

Installing `winapp` is a new runtime dependency, so it needs Chris's yes.

## What is wrong today

### Memory: seven old servers hold most of it (measured)

All 34 `python.exe` processes belong to windows-mcp: two per server, under 17 `windows-mcp.exe`,
traced by parent process.

| Servers | Started | Private memory each | Total |
| --- | --- | --- | --- |
| 7 | 12-15 to 12-19 | 920 to 938 MB | 6.5 GB |
| 10 | 12-22 to 12-24 | 181 to 305 MB | 2.1 GB |

The split matches #3129's `OPENBLAS_NUM_THREADS=1` fix of 2026-12-21: servers started before it
keep the old cost until their session ends. Restarting those seven sessions should return about
5 GB (inferred from the newer servers' size). Each server used about 1% of one core over a
10-second sample.

### Server deaths: one unexplained event in 15 days (measured)

`~/.cache/mcp-exit/windows-mcp.log`, 1,930 lines, 2026-12-10 to 2026-12-25:

| Ending | Count | Reading |
| --- | --- | --- |
| Wrapper was signalled first (SIGINT, SIGTERM, SIGHUP) | 1,748 | Ordinary close by the client |
| SIGPIPE, all within 10 s of start | 157 | Client gone before start-up finished (inferred) |
| 12 servers at 2026-12-13 07:29:07Z | 12 | Windows Update restart; System log event 1074 at the same second |
| 12 servers at 2026-12-14 21:47:33Z | 12 | **Unexplained.** WSL and Windows stayed up, and two of the 12 sessions logged a later server end, so those two outlived it |
| Exit 0 after 31 s | 1 | Unknown |

No server died alone while idle in this window. A SIGKILL of the wrapper leaves no line, so this
count cannot see that case. The idle death in #2349 predates the log.

### Keys in the wrong window: not fixed upstream (source)

In 0.8.5, 0.9.1 and unreleased `main` (`0ca4c3b`, 2026-12-25), `Shortcut` takes only the key
string. It sends to whatever has focus. That is the path a stray zoom key takes.

## windows-mcp since 0.8.5

Latest is [0.9.1](https://github.com/CursorTouch/Windows-MCP/releases/tag/v0.9.1) (2026-12-02),
six releases after 0.8.5. MIT, 13,217 stars, pushed today.

| Topic | Change |
| --- | --- |
| Focus | `App` verifies the switch (0.8.7). `Type` warns when focus moved and fails when the text did not arrive (0.9.1). `Shortcut` is still untargeted. |
| Window-targeted input | None. `Click` and `Type` still drive the real pointer and keyboard. UIA's Value pattern is used only to read or clear a field. |
| Mouse and keyboard | 0.8.8 and 0.8.9 added "desktop control", on by default: it blocks physical input while the agent acts, and shows a consent dialog with a 10-second countdown. `--no-control` turns it off. |
| Memory | `dxcam` (and so numpy) loads on first use from 0.9.0. The focus watchdog is off by default from 0.8.6. |
| Shared server | `serve --transport streamable-http` exists in 0.8.5 too. WSL is on `nat` here (measured), so a localhost bind is unreachable. It would need mirrored networking or a LAN bind with a key and TLS, plus a logon task. Not worth it. |
| Security | 0.8.5 is in range of two high advisories: [FileSystem junctions wipe the link target](https://github.com/CursorTouch/Windows-MCP/security/advisories/GHSA-8p9v-qgqh-6xwv) (fixed 0.9.1) and [Registry acts on the wrong key](https://github.com/CursorTouch/Windows-MCP/security/advisories/GHSA-hgj5-x5w4-c86q) (fixed 0.8.9). Excluding those tools avoids both. |

Two open issues matter on this desk:

- [#660](https://github.com/CursorTouch/Windows-MCP/issues/660) (2026-11-28): one `Snapshot` of
  a Chromium window turns on browser accessibility until the browser restarts, and the browser
  stays slower. It is reported as a Chromium bug, so any UIA reader, `winapp` included, probably
  triggers it (inferred). **Do not read a browser this way while timing it.**
- [#716](https://github.com/CursorTouch/Windows-MCP/issues/716) (2026-12-11): a server can pin a
  core after `use_dom` captures, observed on 0.8.5. None of the 17 was doing so when sampled.

## `winapp ui`

Read at [v0.9.0](https://github.com/microsoft/winappCli/releases/tag/v0.9.0) (2026-12-21), from
[docs/ui-automation.md](https://github.com/microsoft/winappCli/blob/v0.9.0/docs/ui-automation.md)
and the source of `UiSendKeysCommand.cs` and `ForegroundGuard.cs`. Microsoft, MIT, 1,433 stars.

| Need | What it does (source) |
| --- | --- |
| Read a window | `inspect`, `search`, `get-value` on `-w <HWND>` or `-a <app>`. Never takes a turn or focus. |
| Act without mouse or keys | `invoke` and `set-value` use UIA patterns, with no injected input. Given a filter such as `--type` (or `--action` on `invoke`), more than one match fails instead of guessing. |
| Real mouse and keys | `click` (with `--right`), `drag`, `send-keys --via send-input`. They bring the target forward, check it, and fail with `foreground_not_target`. |
| Several sessions | Commands that change the desktop queue for a turn. Always on, no set-up. |
| Screenshot | Windows Graphics Capture of one window, working while it is covered. |
| Idle cost | None. The process exits after each command. |

Weak points:

- **Real input still takes the mouse and focus.** So does `send-keys` in its default
  `post-message` mode, which asks for the foreground but does not check that it got it. Use
  `--via send-input` for the guarantee.
- **No move or resize verb.** That stays a few lines of PowerShell.
- **Framework table:** Electron is "Chromium tree", limited; Qt is not listed.
- **Open bugs:** [#1595](https://github.com/microsoft/winappCli/issues/1595), success reported
  on a minimised window (seen with `hover`, `click` suspected);
  [#1453](https://github.com/microsoft/winappCli/issues/1453), `{Enter}` typed as text (use `enter`).
- **Telemetry is on** in signed builds; `WINAPP_CLI_TELEMETRY_OPTOUT=1` stops it.
- Its shipped skill is 39 KB. Do not install the plugin; put the few verbs in our `SKILL.md`.

## Everything else

"No mouse" means it can act on a named control through UIA without the pointer or focus.

| Candidate | Latest | Licence | No mouse | Qt/OBS | Chrome pages | From WSL | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Cua Driver](https://github.com/trycua/cua) | 0.86.0, 2026-12-24, marked pre-release | MIT | Yes, by default | Not found in its Windows guide | Yes, needs a debugging endpoint | [Open request #2099](https://github.com/trycua/cua/issues/2099) | Most capable, too heavy |
| [NexusWindows](https://github.com/pironjulien/NexusWindows) | 3.23.7, 2026-12-24 | MIT | Yes | Claims Qt menus (VLC) | Partly | Not mentioned | 9 stars, two months old |
| [oriel](https://github.com/YordiLorenzo/oriel) | 0.1.3, 2026-11-11 | Apache-2.0 | Yes | Not stated | Yes, via UIA | Not mentioned | 3 stars, unsigned |
| [mcp-windows](https://github.com/sbroenne/mcp-windows) | 1.5.1, 2026-12-13 | MIT | By name, via UIA | Not checked | Edge and Chrome tested | Not mentioned | Second look if `winapp` fails |
| [FlaUI-MCP](https://github.com/shanselman/FlaUI-MCP) | 0.3.2, 2026-12-23 | MIT | Partly; keys follow focus | Not checked | Not checked | Not mentioned | Same key problem |
| [Terminator](https://github.com/mediar-ai/terminator) | tag 0.24.32, 2026-04-05; npm 0.24.28, 2026-01-28 | MIT | Claimed | Not checked | Yes, via extension | Not mentioned | No commit since 2026-06-02 |
| [Microsoft UFO](https://github.com/microsoft/UFO) | 3.0.10, 2026-09-22 | MIT | n/a | n/a | n/a | n/a | Brings its own agent |
| [pywinauto](https://github.com/pywinauto/pywinauto) | 1.0.0b1, 2026-10-15 | BSD-3 | Yes, as a library | Not checked | No | Needs a wrapper | We would write the tool |
| [Playwright MCP](https://github.com/microsoft/playwright-mcp) `--extension` | 0.0.88, 2026-12-17 | Apache-2.0 | Yes, `--background` | No | Best of all | Set `PLAYWRIGHT_MCP_EXECUTABLE_PATH` ([maintainer, 2026-08-04](https://github.com/microsoft/playwright/issues/42092)) | Browser only |
| [AutoHotkey v2](https://www.autohotkey.com/docs/v2/lib/ControlSend.htm) | 2.0.35, 2026-12-19 | GPL-2.0 | `ControlSend` posts to a named window | Not checked | No | Script per action | Built-in functions read no UIA tree |
| [NirCmd](https://www.nirsoft.net/utils/nircmd.html) | Copyright to 2024 | Not read | Window moves only | No | No | Plain exe | No inspection |

**Cua Driver** runs background-first and refuses with `background_unavailable`, which is the best
behaviour here on paper. Against it: its installer registers a hidden, elevated logon task by
default ([#8102](https://github.com/trycua/cua/issues/8102), a commenter confirmed it on 0.54.0; the same
issue alleges an anti-cheat ban), its guides run to 280 KB, and it released twice in two days.

NexusWindows publishes a [12-task bench](https://github.com/pironjulien/NexusWindows/blob/main/bench/README.md):
itself 60/60 with no mouse use, Cua Driver 55/60, windows-mcp 0.9.1 51/60 with the mouse taken 55
times. A vendor measured its rivals, so treat it as a claim. `winapp` was not in it.

OBS was closed, so no Qt tree was read. Where a scene, source or setting has a websocket request,
use that and not the UI.

## Microsoft's built-in servers: further away than in September

- **Build number is no longer the blocker.** This is 26H2, 26300.10253 (measured), and the
  [host quickstart](https://learn.microsoft.com/en-us/windows/ai/mcp/quickstart-mcp-host)
  (2026-12-08) asks for 26220.7262 or higher.
- **`odr.exe` was not found** on PATH, in the user's WindowsApps aliases or in System32
  (measured). `C:\Program Files\WindowsApps` was not readable. The registry key
  `HKLM\…\CurrentVersion\Mcp` does name `odr.exe mcp` as its command.
- **The Windowing and WindowUnderstanding files are gone.** The `ShellMcpServers` folder and
  `ShellMcpServers.Packaging.exe` that September's note read are no longer in
  `MicrosoftWindows.Client.Core`. A stale alias to the exe remains (measured).
- **Containment would defeat the purpose.** Contained servers, "all servers provided by Windows"
  included, run as a separate user in a separate session, with no access to "apps and windows the
  user is using" ([Securely containing MCP servers](https://learn.microsoft.com/en-us/windows/ai/mcp/servers/mcp-containment), 2025-11-18).
- **Agent workspace** gives an agent its own session. It is off by default, set under System > AI
  components > Experimental agentic features, needs an administrator, and applies to all users
  ([Experimental Agentic Features](https://support.microsoft.com/en-us/windows/experimental-agentic-features-a25ede8a-e4c2-4841-85a8-44839191dfb3)).
  It cannot show an agent Chris's own windows, and I found no documented route in for a WSL client.

`computer-use/SKILL.md` § "The destination" should be cut to say this.

## Anthropic's own

- **Claude Code CLI:** still macOS only. "On Windows, use computer use in Desktop instead"
  ([computer use](https://code.claude.com/docs/en/computer-use), read 2026-12-25).
- **Claude in Chrome:** WSL is still listed as unsupported
  ([Chrome](https://code.claude.com/docs/en/chrome), read 2026-12-25).
- **Claude Desktop, Code tab:** new since September. Computer use works on Windows and can run in
  the background in approved apps, but browsers are view-only
  ([Desktop](https://code.claude.com/docs/en/desktop), read 2026-12-25). The tab can also host
  [WSL sessions](https://code.claude.com/docs/en/desktop-wsl); that page does not say whether
  computer use works in them. Using it means leaving the terminal sessions.

## Writing our own

A script would need listing, tree reading, find-or-refuse, Invoke and Value, guarded keys, right
click and capture. Today's guard alone is 167 lines (`foreground-title.ps1` 93, `.sh` 74) plus a
119-line test. My estimate for the whole is 300 to 400 lines plus tests, all ours to maintain, to
reach a subset of `winapp ui`. It wins only if a new dependency is refused.

## Footprint of the switch

- **Goes:** the `windows-mcp` registration and the Python tool behind it; the Terminator and
  destination sections of `SKILL.md`; `flow/bin/mcp-exit-log` (126 lines) and its test, whose
  only registered user is windows-mcp; the OpenBLAS check in `flow/install-check.sh`; the
  `windows-mcp` entry in `drain/drain_session.py`'s denylist.
- **Stays:** `windows-session-exec`, which starts `winapp` in the right session.
  `foreground-title.sh` stays until the guard is proven.
- **Comes:** one exe (a signed MSIX through winget, or the zip) and about 20 lines in `SKILL.md`.

Transcripts on this machine hold about 2,300 windows-mcp calls: `Screenshot` 597, `Click` 540,
`Snapshot` 213, `Shortcut` 210, `Type` 197, `App` 181 (measured, raw text matches, so
resumed sessions may repeat). `PowerShell`, 96, needs no server.

## The trial

Needs Chris's yes, OBS off air, and no browser timing in progress. About 15 minutes.

1. Download `winappcli-x64.zip` from the v0.9.0 release into a new folder. Check SHA-256
   `6532DD5F90EADC348F9A781DD181EF12A5CCB090E561497C6B754D30BA235915` (from the
   [winget manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/m/Microsoft/WinAppCli/0.9.0/Microsoft.WinAppCli.installer.yaml)).
   Unzip under `%LOCALAPPDATA%\winapp-trial`.
2. From WSL:
   ```bash
   export WINAPP_CLI_TELEMETRY_OPTOUT=1 WSLENV=WINAPP_CLI_TELEMETRY_OPTOUT
   wa() { ~/.agents/skills/flow/bin/windows-session-exec /mnt/c/Users/<user>/AppData/Local/winapp-trial/winapp.exe ui "$@"; }
   wa list-windows
   ```
   Pass: real window titles.
3. **Background write.** Open two Notepad windows, A and B, with B in front. Run
   `wa set-value "" "hello" -w <A> --type Document`. Pass: A holds the text and B is still in front.
4. **Wrong window.** Run `sleep 3; wa send-keys "ctrl+plus" -w <A> --via send-input` and keep
   typing in B throughout. Pass: either A zooms, or it exits non-zero with
   `foreground_not_target`. B must not zoom.
5. **OBS.** `wa inspect -a obs64 --interactive`, then `wa click "<source name>" -a obs64 --right`,
   `wa list-windows -a obs64`, `wa invoke "Properties" -a obs64`. Pass: sources are named in the
   tree and the menu item opens.
6. **Chrome**, in a scratch profile only (#660 above). `wa inspect -w <hwnd> --depth 12` on a
   page with a known button, then `wa invoke "<button>" -w <hwnd>`. Pass: page text is in the
   tree and the button acts.
7. `tasklist.exe | grep -i winapp`. Pass: nothing left running.

Steps 2 to 5 and 7 pass: switch. Only step 6 fails: switch for native windows, and use Playwright's
extension mode for pages, as a separate decision. Steps 2 to 5 fail: take the windows-mcp 0.9.1 fallback.

## Trial results (2026-12-25)

Chris approved the download. All seven steps are run. **`winapp` is good for work on background
windows, and cannot yet do real keys or clicks alone, because it cannot bring a window to the front**
([winappCli #1451](https://github.com/microsoft/winappCli/issues/1451), open; 0.9.0 is the latest
release). windows-mcp stays registered until Chris decides.

Installed for the trial at `%LOCALAPPDATA%\winapp-trial` (SHA-256 matched, signature valid,
Microsoft Corporation). The Chrome rows marked (peer) come from another session, which used it to
move Chris's own Chrome to the Puzzle Megapack; the rest I ran.

| Step | Result |
|---|---|
| 2. Runs from WSL | Pass, through `windows-session-exec`: `list-windows` in 0.2 to 0.5 s |
| 3. Background write | Pass: `set-value` filled Notepad while Zed was in front; the window did not come forward. Tried with one window, not the two the step names |
| 4. Keys to the wrong window | Pass: 21 sends with the wrong window in front were all refused (exit 1) and reached no window; 9 of 9 arrived with the right one in front. Tried with two scratch windows that logged their keys and the harmless F24 key. A window grabbing the front at the moment of typing was not tested: the scratch window that should have done it never got the front |
| 5. OBS menus | Pass with help: sources are named in the tree, and the whole window reads in 1.5 s. The right-click was refused until windows-mcp brought OBS forward; then the menu opened, and Properties and Cancel worked by name. The Properties button under the source list, pressed in the background, reported success and no dialog was found 1 s later |
| 6. Chrome | Pass (peer), in the Default profile at Chris's word, not a scratch profile: `invoke` worked on page buttons, Chrome's Reload, a tab, a select box and a JavaScript confirm box, also on a window behind another. No mouse, no change of front window |
| 7. Nothing left running | Pass |

What to know when using it:

- **A false failure on checkboxes in Chrome (peer).** `invoke <box> --action toggle-on` exited 1
  with "did not reach the requested ToggleState_On state", three times of three, yet the box was
  on. Read the state with `search` before repeating, or the second try switches it off.
- **A control with no name is not in the tree (peer)**: Tampermonkey's trash icon needed windows-mcp.
- `inspect --interactive` printed 2.6 to 5.5 KB at depth 8, with much of the page behind "+more" (peer).
- `set-value` acts on the tab that is showing. Windows 11 Notepad reopens old tabs, so read the
  value first and check that it is the file you mean.
- It read a `cmd.exe` error box that was blocking a script, and pressed its OK.
- The logo prints on the first call only. `inspect` wraps long lines, so grep can miss a name.
- Chrome's accessibility mode is probably on until that Chrome restarts; whether it is slower was
  not measured.
- **It cannot bring a window forward.** `focus`, `click` and `send-keys --via send-input` all exit 1
  when the target is behind another window. It makes one plain `SetForegroundWindow` call, which
  Windows ignores from an agent; windows-mcp attaches to the front window's input thread first.
  `invoke`, `set-value` and `send-keys` without `--via send-input` do not need the front.
- A Qt popup menu (OBS) is a window of its own: find it with `list-windows -a obs64`, then pass its `-w`.
- Not tested by either session: a name with several matches, page scrolling.

## Update 2026-12-28: OpenAI Skydive, and what is left for `winapp`

**Skydive** is the launch that prompted this look: 2026-12-14 on macOS, 2026-12-18 on Windows
([Meet Skydive](https://openai.com/index/meet-skydive/)). You talk or type, and it works the screen while
you watch. It gets a live video feed instead of a screenshot per step. OpenAI reports about 2 minutes a task on
OSWorld 2.1 against 11 for its older computer use, at similar accuracy, and credits a rebuilt inference stack.

- It runs in the ChatGPT desktop app, on Windows 10 2004 or later
  ([docs](https://learn.chatgpt.com/docs/features/skydive)). None of the OpenAI pages opened (the launch post,
  the docs, the [help page](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows))
  mentions an API or a way for another agent to call it.
- It uses the real desktop: moving the mouse can pause it, and it may take the pointer back (help page).
- Pro and Business Premium. Plus gets 60 free minutes a week until 2027-01-02, 10:00 PT (help page).

**Anthropic's nearest thing on Windows** is still computer use in Claude Desktop. The
[CLI page](https://code.claude.com/docs/en/computer-use), read again today, still says macOS only. Claude Duet
has voice calls and app control, but its [desktop app](https://support.claude.com/en/articles/18942477-install-and-use-claude-duet-for-mac)
is for Mac only.

**`winapp`:** 0.9.0 is still the latest, and #1451, #1595 and #1453 are still open. The gap that kept
windows-mcp registered has a workaround since #3316: `foreground-title.sh --window <hwnd>`. Tested as a pair
later that day on two scratch windows: 3 of 3 raised clicks landed, 3 of 3 without the raise were refused.
`click --at x,y` reached a painted shape that is not in the tree, 2 of 2; in the third round Chris pressed Alt+Tab and
`winapp` refused both remaining actions. Trap: `send-keys f24` typed the letters and exited 0, because named keys stop at
`f16`. Chris chose the switch: #3359, with 0.9.0 installed through winget. `list-windows` took 0.17 s from WSL (measured, one run).

## Not verified

- Why OBS's background Properties press opened no dialog.
- Whether the 0.9.1 fallback behaves as its notes say.
- What ended 12 servers at once on 2026-12-14. A search of up to 60 session transcripts from
  those two minutes for `taskkill` and `Stop-Process` found nothing; it was capped, not exhaustive.
- Token cost per task for either tool.
- Rows marked "not checked" or "not mentioned" rest on the README and any guide in the repo. No
  issue search was made for those rows, except for Cua Driver and Playwright.
