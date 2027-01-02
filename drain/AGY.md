# The `agy` backend (`--backend agy`)

The `--backend agy` contract (`drain/CONTRACT.md`), defaulted when `ANTIGRAVITY_AGENT` is
non-empty and `--backend` is omitted.

## Host session (`<repo-short>-host-agy`)

`drain --backend agy` ensures the repo's `agy` host session `<repo-short>-host-agy` (cut to
herdr's 32-character limit) in a new tab of the repo's herdr workspace when none is live.
Before starting it, `drain` checks that `agy` is on `PATH`,
`~/.gemini/antigravity-cli/antigravity-oauth-token` holds a non-empty `token.refresh_token`
(`common/agy_session.py`, `login_problem`), and `~/.gemini/antigravity-cli/cache/onboarding.json`
exists; any failure stops `drain` (`DrainStop`) before claiming a ticket.

The host starts via `herdr agent start <host> --kind agy --pane <pane> -- --mode
accept-edits --model <host-model> --settings '{"trustedWorkspaces":["<root>"]}'` (default
`gemini-helium-high`, overridable via `DRAIN_AGY_HOST_MODEL`), skipping the folder-trust
prompt without editing `flow/agy/settings.json` or `~/.gemini/antigravity-cli/settings.json`.
Its session id is recorded beside `<repo-short>-host`'s in `host-<owner>__<repo>-agy.session`;
a lost host is resumed once per bundle wait with `--conversation <id>`, falling back to a fresh
session in the same pane when resume fails (`drain/CONTRACT.md` § After a crash or a stop).

## Subagent dispatch and cleanup

`drain --backend agy` dispatches plain bundles with `implement-dispatch --backend agy --model inherit
--subagent --run drain-<repo>-<anchor>` (the worker spawns with `Model: "inherit"`,
so every drained ticket runs the host's own model) and prompts
`<repo-short>-host-agy` to spawn the worker via `invoke_subagent(TypeName="self",
Workspace="share", Model="inherit")` and register `conversationId`, `workspaceUris[0]`, the
initial `subagent-*` branch, and `--backend agy` in `runfile.py clump`. Nudges, idle resumes,
and stray nested-agent report forwarding tell `<repo-short>-host-agy` to call `send_message`
with `Recipient` set to the worker's `conversationId` (`runfile.py resume` / `runfile.py
show`). A refusal on the Gemini quota gate (`implement-dispatch` or `agy -p` `QuotaReached`)
stops `drain` cleanly before claiming anything further.

Because `manage_subagents(kill)` removes the subagent's worktree and initial branch, the host
prompt instructs `<repo-short>-host-agy` to call `manage_subagents(kill)` only after a clump is
settled (`landed` or `closed`) and `merge-cleanup` has run on it, never before. `merge-cleanup`
cleans unlocked `agy` `share` worktrees and their recorded `subagent-*` branches without
`--unlock-agent`.

## Live shells, judges, specs, and mixed backends

- **Live command shells (`live_shell`):** recognizes `agy` command shells per `#3019` P2 — direct
  children of an `agy` process (`ppid` is `agy`) that are their own session leaders (`pid == sid`)
  with `/proc/<pid>/cwd` inside the worker's worktree and age at most `BACKGROUND_SHELL_SECONDS`,
  ignoring `comm`/`argv[0]` exec-optimization.
- **Headless judges:** the bundle chooser, extra-runs judge, and visual judge run via
  `common/agy_audit.py` (`agy -p`, `--model gemini-helium-high`, `--mode accept-edits`)
  with `HERDR_*` scrubbed and user settings merged cleanly into session-only `--settings`.
- **Spec-parent pass-over:** spec parents are passed over on `--backend agy` (`spec runs are not
  supported on --backend agy`) both in the ready queue (including `--anchor`) and on resume.
- **Mixed-backend resume guard:** when `drain` finds an in-flight ticket whose `drain-<repo>-<anchor>`
  run-file clump belongs to the other backend (`backend` field, defaulting older files to
  `claude`), it finishes checking, merging, and cleaning up (using the clump's own `backend`)
  if the PR is already open without sending cross-backend nudges; when no PR is open, it passes
  over the ticket naming the owning backend (`passed over: #<n> in-progress under --backend
  <owner> with no open PR`).
- **Two drains on a repo:** an `agy` drain runs under the job name `drain-<repo-short>-agy`
  beside the `claude` one's `drain-<repo-short>`; while the drain that owns a ticket is live the
  other leaves it alone in every state, and the guard above applies only once that drain is dead
  (`CONTRACT.md` § Two drains on one repo).
