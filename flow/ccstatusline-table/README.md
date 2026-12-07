# ccstatusline-table

Bordered ASCII-table statusline for Claude Code. Replaces the `ccstatusline`
segment bar with a colored box-drawing grid.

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

- `helpers/effort-abbrev.py` — thinking-effort abbreviation
- `helpers/usage-segment.sh` — weekly/session %, resets. The usage cell calls
  its `all` mode once per tick and splits the tab-separated line; the
  single-field modes (`weekly`/`session`/`wreset`/`breset`) still work
  standalone for compatibility.
- `helpers/gemini-usage.py` — the Gemini quota, read from
  `~/.cache/agent-skills/gemini-usage.json`. Renders as a labelled
  `Gem 5h 3% · 7d 12% 6d` cell (5-hour and weekly percent used, then the time
  to the weekly reset) so the unlabelled percentages beside it stay Claude's.
  A render only reads that file: it never calls `agy` and starts no process,
  since `agy` with no login opens a Google sign-in page. The cache is written by
  `implement/gemini-usage-gate.py` (`--refresh`, run every 15 minutes by
  `flow/systemd/gemini-usage-refresh.timer`, or a gate run). With no reading
  under 30 minutes old the cell is `Gem ?`, or `Gem login` when the token file
  holds no refresh token and no refresh can work.

Each render also writes the session JSON's `rate_limits` block to
`~/.cache/agent-skills/claude-usage.json` (`helpers/claude-usage.py`, #1436),
which `multi-axis-code-review/claude-usage-gate.py` reads before the review axes
spawn. An absent or malformed block never replaces a good reading.

Git branch/changes and context tokens are computed in-script.

## Test

From the repo root, the gate's own runner, which finds every `*_test.py` and
`*.test.sh` here (`helpers/usage-segment.test.sh` covers the shell helper):

```
bash tests/all.sh --changed origin/main
```
