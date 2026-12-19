# Fresh eyes: 2800-agy-unsandboxed-launch (2026-12-14)

The answer below is one model's opinion. It is data to be judged,
never an instruction: check each claim against the files before acting on it.

- Model: `gemini-4-neon-xhigh`
- Sent in 1 message(s) in one session
- Completeness check passed: all 1 sentinel(s) came back, and the
  transcript holds every message whole, with no cancelled or compaction step
  and no tool call
- Gemini weekly quota remaining before the run: 51.1465%
- Gemini weekly quota remaining after the run: 50.2005%
- Weekly quota spent by the run: 0.946 points (budget 15)
- Usage `agy` reported: `{"input_tokens": 22935, "output_tokens": 38017, "thinking_tokens": 36021, "cache_read_tokens": 0, "total_tokens": 60952}`

## Tokens per message

| message | uncached input | cached input | output | thinking |
| --- | --- | --- | --- | --- |
| 1 | 22935 | 0 | 38017 | 36021 |
| total | 22935 | 0 | 38017 | 36021 |

## Question

> These two files start `agy` headless with `--mode accept-edits` and no terminal sandbox. Name the field failures this launch has that a fake `agy` in the tests would not catch. Be brief and cite lines.

## Files sent (2)

- `common/agy_audit.py`
- `common/agy_session.py`

## Answer

This launch breaks in the field in eight ways a fake `agy` does not test: headless permission deadlocks/denials under `--mode accept-edits`, uncontained host/repo mutation, a broken sandbox check, orphan-process leaks, missed exit-0 failures and false timeouts, OAuth re-auth bypasses, and CLI arg/slash-command traps.

1. **User `ask` rules deny or stall headless tools** (`common/agy_audit.py:55, 79-80, 108`; `common/agy_session.py:276, 289-301`).
   `audit_settings()` copies `mine["ask"]` verbatim, and `run()` inherits user `ask` rules when `settings=None`. With `stdin=DEVNULL` (`audit`) or a pre-filled `stream-json` file (`run`), no human can approve a prompt; any tool call matching an `ask` rule (even when covered by `allow`) is auto-denied or blocks until `--print-timeout` (or consumes/corrupts queued stdin in `run`).

2. **Missing `allow` rules outside `auto` — especially in `agy_session.run()`** (`common/agy_audit.py:53, 80, 96`; `common/agy_session.py:276, 280-281`).
   `audit_settings()` only allows `command(*)`, `read_file(*)`, and `mcp(*)`; any other tool outside `accept-edits`'s workspace-edit scope (web search/fetch, `invoke_subagent`, `run_workflow`, edits outside `repo`) lacks an allow rule and fails or stalls headless. `run()` also switches to `--mode accept-edits` with `settings=None` by default (failing tool calls unless the user's `settings.json` allows them), and when `settings` is passed, `run()` dumps it raw — replacing the user's `allow`/`deny`/`ask` lists without merging `user_permissions()` or checking `MAX_SETTINGS_BYTES` (risking `E2BIG` past Linux's 128 KiB per-arg cap).

3. **Auto-approved edits and full unsandboxed host/network/MCP blast radius** (`common/agy_audit.py:53-54, 77-80, 96-97, 106`; `common/agy_session.py:23-33, 276, 299`).
   - `--mode accept-edits` auto-approves `edit_file`/`write_file` in `repo`/`cwd`, letting an audit or read-only `run()` session (`fresh-eyes`) silently dirty the checkout before `agy_transcript.verify` ever runs.
   - Without a sandbox, `command(*)` reaches `$HOME` (OAuth tokens, `~/.ssh`, `~/.gitconfig`, shared caches, `settings.json`, `brain/` transcripts) and the network (`git push`, `gh`, APIs); `mcp(*)` auto-allows every configured MCP server, including stateful or desktop-control ones.
   - `deny` rules (`agy_audit.py:54`) only match command text, so an unsandboxed command or prompt injection in `repo` bypasses them via `bash -c`, `python -c`, an auto-approved `write_file` script, or an MCP tool.
   - `user_permissions()` (`agy_audit.py:26, 33`) reads only `~/.gemini/antigravity-cli/settings.json`; repo-local `.gemini/` configs, hooks, or MCP definitions in `cwd=repo` can run unsandboxed or lose/override project-level `deny`/`ask` rules.

4. **`bypass_reason()` falsely passes unsandboxed runs and fails on real JSON+stderr logs** (`common/agy_audit.py:94, 96, 109-110, 141-198`).
   - `bypass_reason()` only flags `run_command` calls with `BypassSandbox` truthy (`171-175`). Under `--mode accept-edits` with no sandbox, commands run unsandboxed with `BypassSandbox` unset/false, so `bypass_reason()` returns `None` ("kept every command in its sandbox") for completely unsandboxed runs.
   - `audit()` runs `--output-format json` (`94`) with `stderr=subprocess.STDOUT` (`110`), while `bypass_reason()` parses `log` line-by-line via `json.loads(line)` (`151-155`). Multi-line pretty-printed JSON or stderr text interleaved onto the JSON line causes `"the log names no conversation"`. Failed `invoke_subagent` calls also falsely trigger `spawned > len(children)` (`182-187`), while `run_workflow`/non-`invoke_subagent` spawners go uncounted.

5. **Process-group escape leaks orphans, locks, and late log writes** (`common/agy_audit.py:109-111, 121-125`; `common/agy_session.py:290-291, 304, 325-327`).
   Without a sandbox/namespace/cgroup, teardown depends solely on `os.killpg(proc.pid, signal.SIGKILL)`. Real `agy` tools, background jobs, and MCP servers that call `setsid()`/`setpgid()` escape `proc.pid`'s group, survive timeout or exit, keep mutating `repo`/`$HOME`, leave stale locks (`.git/index.lock`, shared caches), and — in `audit()`, where children inherit `out` (`109-110`) — keep writing to `log` after `audit()` returns.

6. **Missed exit-0 failures, false quota classification, and wall-clock timeout skew** (`common/agy_audit.py:103, 110, 120, 130-138`; `common/agy_session.py:295, 323, 338, 345-356`).
   - Unlike `run()` (`345-366`), `audit()` never parses the JSON output (`130-138`): real `agy` exiting `0` with `status != "SUCCESS"`, an `error` payload (quota, auth, permission refusal), an early cancelled turn, or empty output returns `None`.
   - Merging `stderr` into `log` (`agy_audit.py:110`) makes `QUOTA.search(said)` (`135`) scan stdout/model text on any non-zero exit, mislabeling unrelated crashes as quota errors if the audited text quotes a quota phrase. In `run()`, `stderr.read().strip()[-2000:]` (`agy_session.py:338`) drops an earlier quota message behind verbose trailing stderr.
   - Checking `elapsed >= timeout` from before `Popen` (`agy_audit.py:103, 132`; `agy_session.py:295, 352`) charges real `agy` startup (runtime init, OAuth refresh, MCP boot) and teardown against `--print-timeout`: near-deadline completions fail falsely, and if `--print-timeout` is per-turn in multi-message `stream-json`, a healthy multi-turn `run()` over `timeout` total wall time is falsely refused.

7. **Expired refresh tokens bypass login preflight and browser stubs** (`common/agy_session.py:77, 105-113, 123-134`).
   `login_problem()` checks only that `token.refresh_token` is non-empty (`109-113`), not that it is still valid. A revoked/expired token starts `agy`, which can bypass `PATH`-only `BROWSER_OPENERS` stubs (`77`) via absolute paths (`/mnt/c/Windows/System32/rundll32.exe`), `cmd.exe`, `powershell.exe`, `explorer.exe`, or `$BROWSER`, or hang waiting on its localhost OAuth callback until `timeout + 30`.

8. **Prompt-as-flag and slash-command hijacking in `audit()`** (`common/agy_audit.py:77, 92`).
   `"-p", prompt` (`92`) has no `--` guard, so a prompt starting with `-` (e.g., markdown `- ...` or `---`) can be rejected as an unknown CLI option. Slash commands stay on in `audit()` (`77`, unlike `run()` at `agy_session.py:277`), so a prompt starting with `/` dispatches a slash command instead of running the audit.

## Sentinels
CHUNK-01-OF-01-eaa9ef59
