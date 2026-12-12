---
name: handoff
description: Compact the current conversation into a self-contained handoff document a fresh session can pick up. Default writes it to ~/.cache/handoff/ and tells you to /clear and /pickup; a leading mode word (agent / sub / side) instead launches an independent session, a sub-agent, or a background side-agent seeded with it.
argument-hint: "What the next session will focus on (prefix with agent | sub | side to launch instead of writing)"
disable-model-invocation: true
---

Write a self-contained handoff summary of the current conversation so a fresh agent can continue with only this summary — no dependency on the current session.

Where `/handoff` sits among the moves between phases: `~/.agents/skills/which-skill/references/phase-boundaries.md` § Order of moves.

All modes share these rules:

- **Standalone.** Reference specs, plans, ADRs, issues, commits, and diffs by path or URL — do not duplicate them, and do not lean on context only this session holds.
- Include a **"Suggested skills"** section naming skills the next session should invoke.
- **Redact secrets** (API keys, passwords, PII).
- If the user passed a focus description, tailor the summary to it.

## Write the file (every mode)

Write the summary to `~/.cache/handoff/handoff-<slug>.md` with the file-write tool (it creates the directory), where `<slug>` is a short kebab-case name for the work. Keep the word `handoff` in the filename so `/pickup` finds it. Why not `/tmp`: a WSL restart wipes it (`~/.agents/skills/flow/claude/OPERATIONS.md`, the scratch convention).

Open the file with these two lines, before anything else. Take the date and time from `date '+%Y-%m-%d %H:%M %Z'`, run now, never from memory:

```
Written: <date and time>
Every claim below about branches, PRs and issues was true at that moment and may have changed since: check its live state (`git`, `gh`) before you act on it.
```

Below, `<handoff>` is that file's absolute path, `~` expanded.

## Then, depending on mode

Read the first word of the argument: `agent`, `sub`, or `side` selects that mode; anything else means File mode (the default). Remaining words are the focus description.

The three launch modes all seed the fresh agent the same cheap way — its prompt is just `Read the handoff at <handoff> and continue the work.` — so the summary lives in one place.

### File mode (default)

Tell the user to run these two commands, in order:

```
/clear
/pickup
```

`/pickup` finds this file (newest `*handoff*.md` in `~/.cache/handoff/`) and resumes the work. Don't do anything else — the current session is done once the file is written.

### Agent mode (`agent ...`) — independent, outlives this session

Hand the user a ready launch line that starts a fresh, top-level session — not a child of this one:

```
! claude --bg --name "<descriptive name>" "Read the handoff at <handoff> and continue the work."
```

Fill in a descriptive `--name`. It runs in the current working directory, outlives this session, and the user manages it with `claude agents`.

### Sub mode (`sub ...`) — child that reports back here

Spawn a fire-and-return subagent with the Agent tool: **no** `name`, a `model` (the agent-model guard refuses an Agent call without one), prompt = the seed line above. It does the handed-off work and its result returns into *this* session as a completion notification. Use when you want the answer back in the current thread.

### Side mode (`side ...`) — background teammate alongside this session

Spawn a persistent side-agent with the Agent tool: pass a descriptive `name` and a `model` (the agent-model guard refuses an Agent call without one), prompt = the seed line above. The name makes it addressable; you keep working and reach it later with SendMessage. Use when the handed-off work should proceed in parallel without blocking you.
