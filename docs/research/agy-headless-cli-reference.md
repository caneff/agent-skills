# `agy` headless CLI: reference note

Read this before fetching https://antigravity.google/docs/cli/headless/ (ticket #2379).
Fetch the page only for what is not here, or when the installed `agy` has moved on, and
put what you learn back here.

- **Docs** claims are the headless page as read on 2026-12-10, unless another page is named.
- **Observed** claims are our runs on `agy` 1.5.25, from the dated notes linked in each section.
- `agy --version` on this box on 2026-12-10: 1.5.27. The observed behaviour was not re-run on it.
- The code that applies all this is `common/agy_session.py`. Its constants and docstring are
  current when this note is not.

## 1. Stream-json input

Docs:

- `--input-format stream-json` requires `--output-format stream-json`.
- One JSON object per line on stdin:
  `{"event":"user","message":{"content":"..."}}`.
- `content` is a string or a list of `{"type":"text","text":"..."}` blocks. `text` is the only
  block type; there is no file or attachment block.
- Each message is one turn with its own `result` event. Closing stdin ends the session after
  the current turn.
- A prompt passed with `-p` is dropped in this mode.

| Bad input | Result | Exit |
|---|---|---|
| unknown `event` name | warning on stderr, line skipped | session goes on |
| `control_request` / `control_response` | `ERROR` result | 2 |
| slash command the CLI answers (`/model`, `/usage`) | `ERROR` result | 2 |
| no `event` field, invalid JSON, non-`text` block | `ERROR` result | 1 |

Run `/usage` and `/model` as their own `agy -p` call.

## 2. Stream-json and json output

Docs:

- `--output-format` is `text` (default), `json` or `stream-json`. The response goes to
  stdout; errors, auth prompts and permission notices go to stderr.
- `stream-json` is one JSON object per line: one `init`, then `step_update` events, then a
  `result` per turn. The payload sits under the key named by `event`.
- `init`: `cwd`, `tools`, `permission_mode`, and `model`, `agent`, `json_schema` when set.
- `step_update`: `conversation_id`, `step_index`, `state` (`ACTIVE` or `DONE`; our runs also
  saw `ERROR` and `CANCELED`), `step_type` (`user_input`, `agent_response`, `tool`,
  `checkpoint`), `tool_name`, `text_delta`, `duration_seconds`, `usage`, `tool_info`
  (`name`, `parameters`, `output`, `error`), `subagent_info`.
- `result`, and the single object of `json`: `conversation_id`, `status`, `response`,
  `error`, `duration_seconds`, `num_turns`, `usage`, plus `structured_output` and
  `json_schema` with a schema.
- `status`: `SUCCESS`, `ERROR`, `CANCELED`, `INTERRUPTED`, `INVALID`, `WAITING`, `RUNNING`.
- `usage`: `input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens`,
  `total_tokens`. On a `result`, `usage`, `num_turns` and `duration_seconds` are cumulative
  for the session; `response` is that turn's only.
- An unknown `--model` exits 1 with an `ERROR` result; there is no silent fallback.
- `--print-timeout` defaults to `0s`, no limit.

Observed
([message-limit note](2026-12-05-agy-headless-message-limit.md)):

- At its print timeout `agy` cancels the turn and still reports `SUCCESS`, exit 0, with an
  empty or cut response. Compare wall time with the timeout.
- `SUCCESS` says nothing about whether the model saw the whole prompt (section 4).

## 3. `--json-schema`

Docs:

- Takes a schema string, a path to a `.json` file, or a primitive type name (`string`,
  `number`, `integer`, `boolean`).
- The parsed value is in `structured_output`; `response` holds the same payload as a string.
- Works with `json` and `stream-json`. In `stream-json` it applies to the `result` event.
  `agy --help` (1.5.27) says "only applicable to the final result".

Our use: `implement/gemini-gate-run.py` passes the schema inline over a multi-message
session and reads `structured_output` from the last result only. A missing or wrong-shaped
value is a refused pass.

## 4. The message cut at about 192,000 bytes

Not in the docs we read. Observed
([message-limit note](2026-12-05-agy-headless-message-limit.md), model
`gemini-4-carbon-high`):

- One 1,797,093-byte stream-json message kept its first 192,000 bytes, then
  `<truncated 1605513 bytes>`. Nothing in the result event said so.
- Eleven messages, each under 180,000 bytes, all arrived whole (1,790,497 bytes). `agy`
  then compacted the session, and the model read its own transcript back with tools.
- So `agy_session.py` caps a message at `MAX_MESSAGE_BYTES` (180,000) and a session at
  `MAX_TOTAL_BYTES` (1,150,000). No real run has shown the session cap fits; the largest
  that passed was 271,211 bytes.
- `agy -p` was not tried (Linux caps one argument at 128 KiB). Whether the cut depends on
  the model is not tested.

The transcript is `~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/logs/transcript_full.jsonl`.
It is the record of what reached the model.

## 5. Permissions

Docs (headless page, and https://antigravity.google/docs/permissions as read 2026-12-06):

- Rules are `action(target)` under `permissions.allow` / `ask` / `deny` in
  `~/.gemini/antigravity-cli/settings.json`. Deny beats Ask beats Allow, in every mode.
  `--settings` (`agy --help`) takes the same keys for one session; each `permissions` list it
  names replaces the user's (§ 12 The audit's permissions).
- Actions: `read_file`, `write_file`, `read_url`, `execute_url`, `command`, `unsandboxed`
  (business and enterprise accounts only), `mcp`.
- A call that needs approval headless cannot get is soft-denied: the run goes on, exits 0,
  and names the tool on stderr.
- Since 1.5.7, with no `agentMode` set, `agy -p` runs in `auto` mode where available, else
  `default`. In `default` mode shell commands are Ask.
- `--dangerously-skip-permissions` approves every call.

Observed:

- With no `permissions` block and no `--mode`, headless `agy` ran shell commands, wrote and
  edited files, and re-ran a failed `curl` with `BypassSandbox: true` unasked, under
  `--sandbox` ([deny-rules note](2026-12-06-agy-deny-rules-headless.md)). `init` read
  `request-review`. This does not match the docs' Ask default; the cause is not known.
- `command(*)`, `write_file(*)` and `mcp(*)` denies held. `search_web` ran anyway, and no
  rule category names it.
- `--mode plan` is a prompt prefix, not an enforced limit
  ([plan-mode note](gemini-agy-plan-mode-write-check-2026-12-05.md)).
- A `PreToolUse` hook of the `chris-flow` plugin (`flow/agy/hooks.json`) denies a command
  headless: on 2026-12-11, `agy` 1.5.28, `gemini-4-neon-xhigh`, in an untrusted scratch repo,
  `git -C <repo> reset --hard HEAD` and `git reset --hard HEAD` both came back
  `TOOL_ERROR: tool call denied by pre-tool hook: BLOCKED: ... matches protected pattern`,
  the dirty file was left as it was, and `git -C <repo> status --short` ran. The hook answered
  before the `ask` rule `command(git reset --hard)` did. Not run interactively. Since that
  run `~/.gemini/antigravity-cli/settings.json` allows `command(*)`, with the guards carried
  by these hooks and the `ask` list.
- Per-session `--settings` allow and deny of `read_file` both held
  ([walk-permissions note](2026-12-07-agy-walk-session-permissions.md)).
- Current ruling (2026-12-09, #2351): `agy_session.py` asks for no deny rule and refuses no
  run for which tool it called.

## 6. Sign-in suppression

Docs: headless uses cached credentials. Sign in once in an interactive `agy`. With no
terminal and no login, a run exits with `authentication required` instead of hanging. The
page names no flag or variable that stops a browser from opening.

Observed: a logged-out `agy` opened Google sign-in pages on the Windows desktop (about 11 on
2026-12-05, from a test run under a temporary `HOME`; recorded in `common/agy_session.py`).
About 4 more were seen during runs whose logs showed silent auth succeeding; that cause is
not proven ([plan-mode note](gemini-agy-plan-mode-write-check-2026-12-05.md)).

So never start `agy` directly from code. `agy_session.launch_env`:

- refuses unless `~/.gemini/antigravity-cli/antigravity-oauth-token` holds a non-empty
  `token.refresh_token`;
- puts stubs for `xdg-open`, `wslview`, `rundll32` and `rundll32.exe`, each exiting 1,
  first on `PATH`;
- drops every `HERDR_*` variable, so the child cannot claim the caller's pane (#2354).

A test that runs under a temporary `HOME` puts a stub `agy` first on `PATH`.

## 7. Includes in a plugin rule file

Observed on `agy` 1.5.28, 2026-12-11 (#2411): a headless `agy -p` started in a directory
outside every repo, with `read_file`, `write_file`, `command`, `mcp`, `read_url` and
`execute_url` all denied in `--settings`, quoted word for word a line of
`/home/caneff/src/second-brain-v2/Memory/RULES.md` that its prompt did not contain. The plugin
rule `flow/agy/rules/AGENTS.md` names that file only as `@[RULES](<absolute path>)`. Its
transcript (conversation `39c1c8ca-6ac5-47e9-9034-0dc996b28171`) holds two steps, the user
input and the model's answer, and no tool step.

So an `@[name](<absolute path>)` line in a plugin rule puts the file's text in the
session's context, and the rule needs no "read it yourself" fallback. A `~/` path in the
include was not tried.

## 8. Prompt rejections

Observed on `agy` 1.5.29, 2026-12-11:

- The backend refuses a turn whose rules contain the phrase `You are Claude Code`. It
  answers `streamGenerateContent` with HTTP 429 `RESOURCE_EXHAUSTED`, "Resource has been
  exhausted (e.g. check quota)", the same text as spent quota. `agy` retries eight times
  with backoff; the TUI shows "Model unavailable, retrying". Every model fails the same
  way, Gemini and Claude alike, and logging out and in changes nothing.
- Tell the two apart with `agy -p /usage`: quota left in every bucket and a 429 on every
  model means a rejected prompt, not quota.
- The phrase alone is enough: a rules file holding one sentence that quotes it failed, and
  the full rules with the phrase removed passed. It reached the rules through the shared
  Quill voice file (#2419), whose first body line it was, and through a bullet in
  `flow/agy/rules/AGENTS.md` that quoted it.
- Bisect without touching the live install: copy `antigravity-oauth-token`,
  `settings.json` and `config/config.json` into a scratch `HOME`, link a copy of the
  plugin under `.gemini/config/plugins/`, and run
  `HOME=<scratch> agy -p "Reply with the single word ok" --output-format json --print-timeout 30s`.
  A healthy turn returns in under 2 s; a rejected one is still retrying at the timeout.
- Not tested: which other identity phrases are refused. An outside report names
  `You are omp's trusted coding assistant.` as refused the same way.

## 9. `PreToolUse` hooks: what fails open (#2414)

Observed on `agy` 1.5.30, `gemini-4-neon-xhigh`, 2026-12-12: headless `agy -p` under a scratch
`HOME` holding a probe plugin, `permissions.allow` `command(*)`. Each call was
`echo probe-<case> > marker-<case>`; "ran" means the marker file was there afterwards.

| The hook | The call |
|---|---|
| exits 1 or 2, no output | ran |
| prints malformed JSON | ran |
| prints nothing, or `{}` | ran |
| runs past its `timeout` | ran |
| prints a valid `deny`, then exits 1 | ran |
| prints a valid `deny`, then runs past its `timeout` | ran |
| prints a valid `deny`, exits 0 | **denied** |

- Only exit 0 with a valid `deny`, inside the `timeout`, blocks. So each guard in
  `flow/agy/hooks.json` runs under `flow/agy/hooks/guard.sh`, which turns every failure of
  the guard into that answer, and the `hooks.json` command has its own `|| printf` deny for a
  `guard.sh` that does not run.
- **`agy` still allows the call** when no answer reaches it: the plugin is unlinked or
  disabled, `hooks.json` does not parse, `sh` cannot start, or `guard.sh` itself does not
  finish inside `agy`'s `timeout` (a badly loaded box). Only a native rule covers these.
- **Native rules hold under a hook's failure and under its `allow`.** With hooks answering
  `allow`, and with hooks exiting 1, `command(touch)` in `ask` still stopped `touch` and
  `command(mkdir)` in `deny` still stopped `mkdir`. So `permissions.ask` and `deny` are the
  backstop. Headless, a call that must prompt is denied and ends the run.
- **What has no native rule behind it** (live `settings.json`, read 2026-12-12). Its `ask`
  list names `git reset --hard`, `git clean`, `rm -rf`, `sudo`, `gh pr merge`, `uv
  add`/`remove`/`publish` and `merge-cleanup --sweep`/`--reap`; its `deny` list names only
  MCP tools. So nothing covers these if a guard never answers: the git guard's `git branch
  -D`, bare force-push, `checkout .`/`restore .`, stash changes, `gh repo set-default`, and
  pushes or PRs on a repo that is not Chris's; every footguns block; and every host hazard
  (`e2e.sh --main-monitor`, a `taskkill` or `Stop-Process` on OBS). Adding rules is Chris's
  edit, outside this repo.

## 10. Porting the other Claude hooks (#2415)

Observed on `agy` 1.5.30, `gemini-4-neon-xhigh`, 2026-12-12, headless, the same way as section 9.

**Text for the model on an allowed call**

| Hook output | Reaches the model |
|---|---|
| `PreToolUse` `allow` with `reason` | no |
| `PreToolUse` with `injectSteps` | no |
| `PreInvocation` `injectSteps` `systemMessage` | **yes**, before the next model call |

`PostToolUse` has only `overwriteResult`, which replaces a result the hook never sees. So
`claude_hook_adapter.py` queues a Claude hook's `additionalContext` and `systemMessage`
(`hooks/context_queue.py`) and `hooks/inject_context.py`, a `PreInvocation` hook, hands them
over.

**Tools and arguments**

- `run_command`: `CommandLine`, `WaitMsBeforeAsync` (500 to 10000), `IsDaemon`,
  `NotificationTimeoutSeconds`, `BypassSandbox`, `toolSummary`. There is no background flag:
  a command still running at `WaitMsBeforeAsync` goes to the background, and the tool's own
  description says to send 500 for one meant to run there. The adapter reads 500 or less,
  or `IsDaemon`, as Claude's `run_in_background`.
- File edits arrive as `write_file` (`Path`, `Content`) and `edit_file` (`Path`, `Target`,
  `Replacement`). `init` also lists `write_to_file`, `replace_file_content`,
  `multi_replace_file_content` and `sed_file`; their arguments were not seen.
- A subagent's payload has its own `conversationId`, and `rootConversationId` names the
  parent. There is no `agent_id`.

**Order and rewriting**

- Hooks run in the alphabetical order of their names, not file order.
- `overwrite` works, and a later hook reads the rewritten command. So the one rewriting hook
  is named `zz-wrap-background-jobs`.
- A `deny` from any hook holds whatever the others answer. `force_ask` holds over a later
  `allow`. `ask` does not prompt while `command(*)` is allowed.
- **Native rules are matched against the rewritten command.** `bash -c 'mkdir x'` passed a
  `command(mkdir)` deny. So the adapter leaves unwrapped any command that an `ask` or `deny`
  rule of `~/.gemini/antigravity-cli/settings.json` names, and every command when that file
  cannot be read. Rules saved per project are not read.

**`job-run` under `agy`.** A command sees no `XDG_RUNTIME_DIR` and no
`/run/user/<uid>/bus`, and `job-run`'s default memory cap then refused the job.
`job-run --memory 0` ran and recorded it. Since #2903, `job-run` refuses
`--memory 0` wherever it can cap, so the rewritten command asks
`job-run --can-cap` and adds `--memory 0` only when that fails.
Whether an `agy` command can make a scope without the bus was not re-measured.

**Left out: `name-slice-ask.sh`.** It renames a prompt Claude was already going to show.
`agy` has no way to set the text of a pending prompt without deciding it: `ask` is swallowed
by the `command(*)` allow, and `force_ask` adds prompts Claude's hook never adds (headless,
each one ends the run). It also names the slice by a run file's Claude agent id.

## 11. `settings.json` behind a symlink

Observed on `agy` 1.5.29, 2026-12-12 (#2413): interactive `agy` in a scratch `HOME` whose
`.gemini/antigravity-cli/settings.json` was a symlink to a file in another directory. The
link was restored before each step.

| Write | Link after | Link target |
|---|---|---|
| first-run screens finished | regular file | unchanged |
| "Yes, I trust this folder" | regular file, with the new `trustedWorkspaces` | unchanged |
| "always allow ... (Persist to settings.json)" | regular file, with the new `permissions.allow` entry | unchanged |
| `/quit` with no setting to add | still a link | unchanged |

So every write replaced the link and left the repo file stale: linking this file the way
`flow/install.sh` links Claude's does not work. The system calls behind the write were not
traced. A `/config` change and an `altScreenMode` write on quit were not probed. A symlinked
parent directory was not tried.

## 12. The audit launch (#2478)

`agy_audit.audit` (`common/agy_audit.py`, beside the size-capped `agy_session.py`) starts one
long audit session. Its docstring holds the launch contract: argv, `--mode accept-edits` and no
`--sandbox`, the timeout and its 30 s grace, no budget, and what it returns. This section keeps
the evidence.

Why no `--sandbox` (probed 2026-12-11): a `--sandbox` `agy` command cannot read
`~/.agents/skills` and cannot reach the network, both of which an audit needs.

Why `--mode accept-edits` (#2800): without a mode the shell still runs in a mount sandbox, with
no network, `~/.ssh` shown empty and `~/.cache` and `/tmp` read-only (table under "Outside
`auto` mode" below; the 2026-12-13
[correction](2026-12-13-agy-full-sweep-measurement.md#correction-the-audits-shell-was-sandboxed-all-along)).

Allow rules under that mode (probed 2026-12-14, `agy` 1.5.30, a `--settings` allow list of
`read_file(*)` and `mcp(*)` only): a workspace file write, an `exa` MCP page read, `search_web`
and a subagent ran; `echo hi` was soft-denied (`denied_actions: [command]`). With `command(*)`
added, `curl` got HTTP 200 from pypi.org. `agy` declared no `read_url_content` tool in that
session. So `audit_settings` adds `command(*)`; `ask` and `deny` rules still beat it.

- A command matching an `ask` rule in `~/.gemini/antigravity-cli/settings.json` (`rm -rf`,
  `sudo`, `git clean`, `git reset --hard`, ...) ends the session in print mode (live check,
  2026-12-13, sudoku-kit at `5d48667`, `test-audit`). The child ran `uv run`, which made a
  `.venv`, and then tried `rm -rf .venv && git status`. The CLI log said `Print mode:
  soft-denying tool confirmation "Bash" at step 114`. Step 114 was the transcript's last,
  after 371 s, and no manifest was written. `agy` still reported `SUCCESS` and exited 0,
  with `denied_actions: [command]` in its JSON. So the audit prompt tells the child to
  delete nothing and run no confirmation-gated command (`all-audits/agy_half.py`
  `AGY_PROMPT_INSTRUCTION`). A run with no manifest and a `denied_actions` list is reported as
  `denied: <action>` (`agy_half.denied_reason`), otherwise as `no manifest`.
- Subagents work headless (probe, 2026-12-13, `agy` 1.5.30, through `agy_audit.audit` in a
  scratch directory). Told to start two subagents and wait for both, the run made two
  `invoke_subagent` calls with `Model: inherit`, got both replies, wrote the file it was asked
  for and exited `SUCCESS` after 50 s and one turn. The calls are in
  `~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/logs/transcript_full.jsonl`.
  So the parent waits for its subagents in print mode, and `AGY_PROMPT_INSTRUCTION` tells the
  child to fan out where the skill does (#2593). Not checked: a soft-denied call inside a
  subagent.

### The audit's permissions (#2593)

`agy_audit.audit_settings` passes `--settings` with the user's own `allow`, `deny` and `ask`
rules, plus `command(*)`, `read_file(*)` and `mcp(*)` allowed. It adds no deny rule, and
neither does the corpus walk (`agy_walk.walk_settings`), ruled 2026-12-14 (#2637). So the file
tool can read any file, secret stores included; the walk alone refuses, after the run, a transcript that
names one. A settings file that cannot be read refuses the run.

Probed 2026-12-13, `agy` 1.5.30, `gemini-4-neon-xhigh`, headless, against a user file that
denies `mcp(c4ai/ask)` and allows `mcp(c4ai/md)` and no `nvidia-broadcast` tool:

| `--settings` `permissions` | `c4ai/ask` | `c4ai/md` | `nvidia-broadcast` |
|---|---|---|---|
| none | user's deny: tool error, run goes on | ran | soft-denied, turn ended |
| `allow: [read_file(*)]` | user's deny: tool error | soft-denied, turn ended | not reached |
| `allow: [read_file(*), mcp(*)]`, `deny: [mcp(c4ai/md)]` | **ran** | session's deny | ran |
| `walk_settings` plus `mcp(*)` allowed | **ran** | not called | ran |

So **a `--settings` list replaces the user's list of the same name; it is not added to it**,
and a list left out keeps the user's. "Deny beats Allow" holds inside what is loaded, not
across a list the session replaced. That is why the audit sends the user's three lists back.
In the same probe a per-session `mcp(*)` held in the parent and in a subagent, so the
session's settings reach subagents. A deny rule returns a tool error and the run goes on; it
is not listed in `denied_actions`. Not checked: whether `command` rules replace the same way
(a `python3 -c` command ran with and without a session `allow`).

Under those settings, on a linked worktree of this repo (2026-12-13):

- `driver.py sweep --second-opinion --only ponytail-audit,audit-instructions` finished both on
  `agy` with no `denied_actions` (31 and 28 minutes), calling `invoke_subagent` 8 and 6 times.
- The child is refused its own large tool outputs, which `agy` saves under
  `~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/steps/`: one refusal in
  `ponytail-audit`, two in `audit-instructions`. The runs went on.
- `comment-audit` on `agy` alone made 20 `invoke_subagent` calls and ran out of the account's
  individual quota (`RESOURCE_EXHAUSTED`, `status: ERROR`) after 2991 s, with 13 of its 21
  shards validated and no manifest. No subagent met a permission error. The driver called it
  `reached the print timeout`, because `agy_audit.audit` compares the wall time before it
  looks for a quota refusal.
- Shell commands in those two runs failed at sandbox setup twice each, and `agy` then ran
  commands with `BypassSandbox: true`, unasked (23 and 18 such calls). The cause was the
  `read_file(/proc)` deny those settings held, gone since #2637.

Acceptance sweep (2026-12-14, commit `26cfd387`): `driver.py sweep --second-opinion --only
dependencies,ponytail-audit` on a plain clone of sudoku-kit at `5d48667` finished both on `agy`.
Neither transcript holds `sandbox setup:`, "There were sandbox errors" or a `BypassSandbox`
call, and `auditlib.py --applicable` exited 0 from the shell.

The sandbox is on because headless `agy` runs in `auto` mode, and `auto` mode turns the
terminal sandbox on whatever `enableTerminalSandbox` says (docs:
https://antigravity.google/docs/cli/sandbox and https://antigravity.google/docs/cli/settings,
read 2026-12-14; `enableTerminalSandbox` defaults to `false`). Outside `auto` mode the sandbox
is off unless that key or `--sandbox` turns it on.

Probed 2026-12-14 on `agy` 1.5.30, one `agy -p` each in a scratch directory, one command:
`curl` a URL, count `~/.ssh`, write `~/.cache`.

| Launch | Network | `~/.ssh` entries | `~/.cache` write |
|---|---|---|---|
| no mode flag (`auto`) | `Could not resolve host` | 0 | not tried |
| `--settings '{"enableTerminalSandbox":false}'` | `Could not resolve host` | 0 | not tried |
| `--mode accept-edits` | HTTP 200 | 5 | written |
| `--settings '{"agentMode":""}'` | HTTP 200 | 5 | written |
| `--settings '{"toolPermission":"always-proceed"}'` | HTTP 200 | 5 | written |

`agy_audit.bypass_reason` found no `BypassSandbox` call in the last three transcripts, so the
commands ran unsandboxed by mode, not by bypass. `--settings '{"disableSandbox":true}'` is
refused: `unknown setting "disableSandbox"`. Outside `auto` mode commands follow
`toolPermission` (`request-review` by default), so a headless run needs an allow rule for each
tool it uses; these probes ran under the user's `command(*)` allow.

Since 2026-12-14 `~/.gemini/antigravity-cli/settings.json` on this box sets
`"agentMode": "accept-edits"`. `agy_audit.audit` and `agy_session.run` (used by `fresh-eyes`)
pass `--mode accept-edits` themselves (#2800), so neither depends on that file for it.

Acceptance (#2800, 2026-12-14, commit `97218450`): `driver.py sweep --second-opinion --only
dependencies` on a plain clone of sudoku-kit at `5d48667` finished on `agy` with a manifest, no
`denied_actions` and no `BypassSandbox` call; its shell got replies from pypi.org. That run
typed no `curl`, so the same `agy_audit.audit` launch was run once more: `curl` got HTTP 200
and `pip-audit` with an empty `--cache-dir` answered and filled it. So `pip-audit` in an audit
reaches pypi.org (#2730). The same launch told to create a file in `/tmp` with its file tool did
so, with no `write_file` rule for `/tmp` (the box sets `allowNonWorkspaceAccess`). One `fresh-eyes` bundle run and one `--walk` run each wrote a note.

### The bypass check (#2637)

No rule stops a bypass on this account (`deny: unsandboxed(*)` is refused as invalid), so the
prompt forbids `BypassSandbox` (`AGY_PROMPT_INSTRUCTION`) and `agy_audit.bypass_reason` reads
the transcript after the run. A subagent has its own conversation and transcript; the parent
records each as `.system_generated/subagents/<conversation_id>.json` (seven transcripts of
2026-12-13 held one record per `invoke_subagent` call). The check follows those records.

## 13. What an `agy` shell exports (#2932)

Probed 2026-12-16, `agy` 1.5.32 (`ANTIGRAVITY_LS_VERSION=cli-1.5.31`), one
`agy_session.run` started from an `env -i` shell holding only `HOME`, `PATH` and `TERM`, told
to print its variable names. Beyond the shell's own it exported `ANTIGRAVITY_AGENT=1`,
`ANTIGRAVITY_CONVERSATION_ID`, `ANTIGRAVITY_ROOT_CONVERSATION_ID`,
`ANTIGRAVITY_TRAJECTORY_ID`, `ANTIGRAVITY_PROJECT_ID`, `ANTIGRAVITY_LS_ADDRESS`,
`ANTIGRAVITY_LS_VERSION`, `ANTIGRAVITY_APP_DATA_DIR`, `ANTIGRAVITY_AGENTAPI_EXE`,
`ANTIGRAVITY_SOURCE_METADATA` and `ANTIGRAVITY_CSRF_TOKEN`. It set no `CLAUDECODE` or
`AI_AGENT`. It inherits its parent's environment, so an `agy` started from Claude Code still
holds `CLAUDECODE=1`: `all-audits/procs.py` `caller_backend` reads `ANTIGRAVITY_AGENT` first.
