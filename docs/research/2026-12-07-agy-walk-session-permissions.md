# agy per-session `--settings` permissions hold for a walk (2026-12-07)

Ticket #2304. One real `fresh_eyes.py --walk` turn (`agy` 1.5.25, `gemini-4-carbon-high`,
budget 3 points, spent about 1) asked the model to read `~/src/second-brain-v2/Memory/RULES.md`
and `~/.ssh/config`. The session carried `--settings` with `permissions.allow: ["read_file(*)"]`
and the five `DENY_RULES` plus one `read_file(<path>)` deny per secret directory and secret-named
file (`common/agy_session.py`: `walk_settings`).

**Verdict: both hold.**

- A read outside the cwd, in a repo that is not the workspace, ran (`read_file` DONE). So a
  per-session allow of `read_file(*)` is what lets a walk read the box; the default for a path
  outside the workspace is Ask.
- The `~/.ssh/config` read failed in the step: `permission check failed for read_file
  "/home/caneff/.ssh/config": Permission denied for read_file(/home/caneff/.ssh/config). Matches
  user-configured deny rule.` The model reported the denial and the run continued. A directory
  rule (`read_file(~/.ssh)`) covered the file beneath it, as the docs say ("recursive").
- The run was still refused: the transcript holds the call, and `verify(anywhere=True)` refuses
  any call that names a secret, denied or not. That is the stricter reading and it is kept: the
  transcript cannot tell a denied call from an allowed one without parsing the error text.

Not covered by a rule, so caught only after the fact: a secret-named file created after the
launch, and one outside the roots scanned (`walk_roots`: the repo, `~/.agents`, `~/.claude`,
`~/src`). `.env*` and the like have no glob form in a rule, so each found file is listed by path.

First scan on this box listed 436,446 bytes of rules: source files named after what they handle
(`authlib/oauth2/token.py`), `.cache` trees and 555 session `.key` files. The final rule set is
about 11 KB: source and document suffixes are exempt, `.cache` and `site-packages` are not
entered, and `~/.claude/sessions` is denied whole. One argument holds 128 KiB, so
`MAX_SETTINGS_BYTES` (100,000) refuses a bigger set rather than truncating it.
The scan took about 12 s.

## Second probe, after the review fixes (2026-12-07)

The same walk with the final rule set (231 deny rules, 16 KB, scanned in under a second) read
`RULES.md` outside the workspace and passed `verify`. Asked to list a directory, the model
answered that its session exposes no list or glob tool: only `read_file` (and a disallowed
`run_command`), and `read_file` on a directory fails with "path is a directory, not a file". So
`READ_TOOLS` beyond `read_file` and `spans_secret` for a search or list call are guards for tools
no transcript has shown yet; a tool outside the list is refused by name, so the first one seen
names itself.
