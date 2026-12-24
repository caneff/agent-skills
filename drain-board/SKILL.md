---
name: drain-board
description: Open the drain board, a local page listing every active repo, its waiting tickets and any drain running on it, starting the board first if it is not running.
disable-model-invocation: true
---

`/drain-board` opens the drain board (spec #2868): one page of every active
repo (the Active repos list in `flow/claude/REPOS.md`) with its ready and
triage counts, its drain, the bundle in flight, the tickets done this drain,
and Needs you on top.
`drain-board/board_state.py` decides everything the page shows;
`board_server.py` serves it on `127.0.0.1:4790` (`DRAIN_BOARD_PORT` overrides).
A repo is one row with one status: `running`, `stalled` (its stated deadline
passed, or no line for 30 minutes when it stated none), `failed`, `queued`
(waiting in Drain all for memory), `finished`, `idle` (no drain in three days)
or `unknown` (job-run did not answer; it may be running, so Drain stays
hidden). The server decides the status; the page only draws it.

1. **Is it alive?** `job-run --status board`. A first word of `alive` skips step 2.
2. **Start it** with the Bash tool's `run_in_background`:

   ```
   job-run --name board --timeout 0 --memory 512M -- python3 ~/.agents/skills/drain-board/board_server.py
   ```

   Then wait for it to answer: one `curl -sf http://127.0.0.1:4790/api/state`
   that succeeds. A refusal or an `address already in use` line is reported as
   it stands; never start a second board under another name.
3. **Open it in front:**

   ```
   ~/.agents/skills/computer-use/foreground-title.sh --show http://127.0.0.1:4790/ "drain board"
   ```

   Exit 0 means the page is in front; report any other exit as it stands.

## Reading the board from the phone

View only: the phone sees the page and its live updates, and cannot drain or
triage; its one action is Clear all. The server still binds `127.0.0.1`
only; the Windows `tailscale.exe` forwards a tailnet-only HTTPS port to it.
Never `tailscale funnel`: it is public.

1. **Name the host.** Start the board with `DRAIN_BOARD_VIEW_HOST` set to the
   exact `Host` the phone's browser sends: the machine's tailnet name and the
   port, e.g. `desktop.example.ts.net:8443` (`tailscale serve` passes the
   `Host` through as the browser sent it). The real name goes in your
   environment, never in a tracked file. Unset, the board answers only
   `127.0.0.1` and `localhost`.
2. **Forward once**, in the Windows `tailscale.exe`:

   ```
   tailscale.exe serve --bg --https=8443 http://127.0.0.1:4790
   ```

   Port 443 is in use by another service on this machine: leave its mapping
   alone and use 8443.
3. A `403 foreign Host` on the phone means the variable and the `Host` differ:
   compare them character for character.

A GET on that host reads. The one POST it accepts is `/api/dismiss-all` (Clear
all, which hides the cards the page shows, by their keys): it needs the view
host's own `https://` Origin and the view token put in that page, which is
separate from the board token and good for that path alone. Every other POST
there is 403 with either token. The page it gets carries no board token and no
other action button. Any request carrying `X-Forwarded-For` with a local `Host`
gets the same read-only page with no view token and no POST: `tailscale serve`
sets that header on every request it relays (the board reads it from
Tailscale's docs and issue tracker, not from a run against Tailscale), so a
tailnet client that sends a local `Host` still gets a read-only board. At 700 px
and under the page lays each repo out as a block and cuts a Needs-you reason to
two lines until the card is tapped; above that it is unchanged.
