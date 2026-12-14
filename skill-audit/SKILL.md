---
name: skill-audit
description: "Audit ~/.agents/skills for model-invocable skills that cost context but go unused, so you can flip stale ones to `disable-model-invocation: true`."
disable-model-invocation: true
argument-hint: "[stale-days]"
---

Find skills whose `name`+`description` load into every context window (model-invocable)
but which are never actually used — prime candidates to flip to
`disable-model-invocation: true` (drops them from context, keeps `/slash`).

## Run

```bash
uv run --no-project python ~/.agents/skills/skill-audit/audit.py [stale-days]
```

`stale-days` defaults to 45. Prints a table of every skill under `~/.agents/skills`:
invoke type (model / slash-only), last-used date, age. Below the table it prints a
**numbered list** of the model-invocable skills unused past the threshold — the
stale candidates, nothing auto-decided.

In `agy`, run this command and the `--flip` one below with `BypassSandbox: true`:
its shell sandbox can hide `~/.agents`, depending on the session's read rules.

## Flip the ones you pick

Staleness is a signal, not a verdict, so the report never flips anything on its own.
A flip edits a `SKILL.md`, so it ships through the code lane
(`~/.agents/skills/flow/claude/WORKFLOW.md` § Gate 2): open a workspace of the
skills repo, read the numbered list, then re-run with the numbers you choose and
that workspace's root:

```bash
uv run --no-project python ~/.agents/skills/skill-audit/audit.py [stale-days] --flip 1,3 --skills-dir <workspace>
```

That adds `disable-model-invocation: true` to each picked skill's frontmatter in
the workspace (keeps `/slash`, drops it from every context window). `--flip`
without `--skills-dir` is refused, and so is the live tree `~/.agents/skills`.
It is idempotent: a skill already slash-only is left alone. The numbers come from
the current report; pass the same `stale-days` so they line up. The report reads
the live tree, so it lists a flipped skill until the workspace merges.

## How it reads usage

Both harnesses are scanned, and each skill takes the newest timestamp of the
two.

- **Claude Code**: invocations log as `"skill":"<name>"` under
  `~/.claude/projects/**/*.jsonl`, **including subagent logs nested two dirs
  deeper**, which is why the scan recurses.
- **agy**: the `.system_generated/logs/transcript.jsonl` of each conversation
  under `~/.gemini/antigravity-cli/brain/`. A slash command names the skill's
  `SKILL.md` in the user's message; a model invocation is a `read_file` of it.
  Any such read counts, an audit's included, so an agy date can be newer than
  the last real use. A read of a workspace's copy does not count.

The line above the table says how many transcripts each gave, and names any
`agy` one it could not read, with the cause. "NEVER" means no use in retained
transcript history (logs get pruned, so treat NEVER as "not lately", not "not
ever").

## Which numbers to pick

Don't blanket-flip. Per candidate, ask: *would I want the model to auto-fire this?*
- **No — I'll call it by hand** (setup/convert/niche skills): pick its number.
- **Yes — broadly useful, just hasn't come up** (`diagnosing-bugs`,
  `resolving-merge-conflicts`, `read-the-damn-docs`): leave it. Unused ≠ useless.

Also leave anything the model *chains* — a skill another skill invokes by
name. Check the candidate's name against every other skill's body, not just
its own frontmatter: `implement`, `wayfinder`, and `ww` are the current
callers, but the roster changes as skills change, so grep for the name
rather than trusting a fixed list. `disable-model-invocation: true` blocks
that call, so flipping a chained skill breaks its caller even if the skill
itself looks unused.

Flipping = add one frontmatter line; no symlink or reinstall change needed.
