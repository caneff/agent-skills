# ccstatusline-table

Bordered ASCII-table statusline for Claude Code and Antigravity CLI (`agy`).
Replaces the `ccstatusline` segment bar with a colored box-drawing grid.

## Wiring

`~/.claude/settings.json`:

```json
"statusLine": {
  "type": "command",
  "command": "python3 $HOME/.agents/skills/flow/ccstatusline-table/table-statusline.py",
  "padding": 0,
  "refreshInterval": 10
}
```

Antigravity CLI (`~/.gemini/antigravity-cli/settings.json`, or run
`/statusline /home/caneff/.agents/skills/flow/ccstatusline-table/table-statusline.py`
in the TUI — do not symlink `settings.json`, since `agy` rewrites it
atomically):

```json
"statusLine": {
  "type": "command",
  "command": "python3 /home/caneff/.agents/skills/flow/ccstatusline-table/table-statusline.py",
  "padding": 0
}
```

## Layout

```
╭───────────┬──────────┬───────────┬────────────────┬──────────────╮
│ O 4.8 (M) │ gridfind │ Ctx 60.0k │ 94% 2d · 6% 3h │ ⎇ main +0,-0 │
╰───────────┴──────────┴───────────┴────────────────┴──────────────╯
```

Frame color signals context fill: green <140k, yellow ≥140k, red ≥180k,
purple when no transcript yet.

The path cell shows the **project name** only — `Path(root).name`, matching the
blind-test toast's `Path(cwd).name` convention. `root` is the main worktree
(`git-common-dir`'s parent), so a linked worktree collapses to the project name
too, never the worktree's.

## Dependencies

Reads the session JSON on stdin, then fans it out to helper scripts vendored
in `helpers/` (versioned here):

- `helpers/effort-abbrev.py` — thinking-effort abbreviation (`effort.level`,
  then `model.effort` for `agy`; skips `~/.claude/settings.json` under `agy`)
- `helpers/usage-segment.sh` — weekly/session %, resets (Claude only; omitted
  under `agy`). The usage cell calls its `all` mode once per tick and splits
  the tab-separated line; the single-field modes
  (`weekly`/`session`/`wreset`/`breset`) still work standalone for
  compatibility.
- `helpers/gemini-usage.py` — the Gemini quota, preferring live `quota`
  buckets on stdin under `agy` with per-bucket fallback to
  `~/.cache/agent-skills/gemini-usage.json`. Renders as `Gem 5h 3% · 7d 12% 6d`
  in Claude (labelled because Claude's unlabelled cell sits beside it) and as
  unlabelled `5h 3% · 7d 12% 6d` in `PINK` under `agy` so the 5-cell color
  order matches Claude's. A render only reads stdin and that cache file: it
  never calls `agy` and starts no process, since `agy` with no login opens a
  Google sign-in page. The cache is written by `implement/gemini-usage-gate.py`
  (`--refresh`, run every 15 minutes by
  `flow/systemd/gemini-usage-refresh.timer`). With no reading
  under 30 minutes old the cell is `Gem ?` (`?` in `agy`), or `Gem login`
  (`login` in `agy`) when the token file holds no refresh token and no refresh
  can work.

Each Claude render also writes the session JSON's `rate_limits` block to
`~/.cache/agent-skills/claude-usage.json` (`helpers/claude-usage.py`, #1436),
which `multi-axis-code-review/claude-usage-gate.py` reads before the review axes
spawn. An absent or malformed block never replaces a good reading.

In a herdr tab that is not the first of its workspace, one extra line sits
above the table: bold black on hot pink (`#FF1493`), `NOT MAIN` and the tab's
label, padded to the table's width (#3214). "First" is the first tab
`herdr tab list --workspace <id>` prints, never the lowest tab number; the
pane's tab comes from `herdr pane get $HERDR_PANE_ID`, since `HERDR_TAB_ID` is
stale after a tab move. Outside herdr (no `HERDR_PANE_ID`) and in the first tab
the output does not change; a failed or timed-out lookup (1 s) leaves the table
alone and names the cause on stderr.

Git branch/changes, model names (`O 4.8 (M)` in Claude; variant + effort such
as `Neon (H)` or `Carbon (M)` in `agy`), and context tokens
(`context_window.current_usage` when present on stdin, else `transcript_path`)
are computed in-script, using the same 140k/180k frame thresholds for both
CLIs.

## Test

From the repo root, the gate's own runner, which finds every `*_test.py` and
`*.test.sh` here (`helpers/usage-segment.test.sh` covers the shell helper):

```
bash tests/all.sh --changed origin/main
```
