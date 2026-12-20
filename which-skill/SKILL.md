---
name: which-skill
description: Say which of our skills fits the situation, and the order they run in.
disable-model-invocation: true
---

Find the situation below and answer with the skill to type and why it fits.
Before you describe what a skill does, read its
`~/.agents/skills/<name>/SKILL.md`: the lines here only say where to look.
Most of these are user-invoked, so name the command for the user to type.

## Main flow

Non-trivial work runs these in order (the rule is
`~/.agents/skills/flow/RULES.md` § Work):

1. `/grilling` + `/domain-modeling`: sharpen the plan, writing the glossary
   and ADRs as it goes.
2. `/to-spec`: publish the conversation as a spec.
3. `/to-tickets`: slice the spec into tickets with blocking edges.
4. `/implement`: build a ticket. `/implement-spec` drives a whole sliced spec
   as one run.

## On-ramps, by situation

- Issues or requests are piling up untriaged: `/triage`.
- Something is broken, failing, hanging or slow: `/diagnosing-bugs`.
- The work is too big for one session and the route is unclear: `/wayfinder`.
- Tickets are ready and should be worked unattended: `/drain`.
- One finding or conclusion should become a ticket: `/file-ticket`.
- A repo needs a health check: `/all-audits` runs them together, or pick one
  under Audits.

## Audits

- Comments, tests and test strength: `/comment-audit`, `/test-audit`,
  `/mutation-audit`.
- Dead weight: `/dead-code`, `/orphan-files`, `/duplication`, `/dependencies`,
  `/ponytail-audit`.
- Code quality: `/crap-audit`, `/error-handling`, `/type-tightness`,
  `/docstring-coverage`, `/thermo-nuclear-code-quality-review`.
- Names, stated rules and instruction text: `/domain-drift`,
  `/mechanism-audit`, `/audit-instructions`, `/skill-audit`.
- Speed, CI and shipped products: `/performance`, `/ci-downloads`,
  `/polish-audit`.

## By job

### Think a decision through

- `/grilling`, `/grill-me`: be questioned until the plan holds.
- `/loop-me`: grill out specs for recurring workflows.
- `/to-questionnaire`: ask someone else what only they know.
- `/fresh-eyes`: a second view from another model family.
- `/re-review`: start a re-review from an audit's findings, or answer the other
  model family's latest research note.
- `/visual-plan`: a plan as a visual document.

### Design and build

- `/codebase-design`, `/improve-codebase-architecture`: deeper modules.
- `/domain-modeling`, `/prune-domain-docs`: grow or prune the glossary and
  ADRs.
- `/prototype`: throwaway code that answers a design question.
- `/tdd`, `/python-testing-patterns`: tests first, and tests worth keeping.

### Review and read what landed

- `/multi-axis-code-review`: standards, spec and correctness review of a diff.
- `/visual-recap`: a diff or PR as a visual document.
- `/landed`: recent commits across repos as one page.

### Research

- `/research`: a question answered from primary sources and saved in the repo.
- `/read-the-damn-docs`: current docs before a version-sensitive change.

### Session

- `/handoff`, `/pickup`: carry work into a fresh session.
- What to do with the session between phases:
  `references/phase-boundaries.md` § Order of moves.
- `/wait-what`, `/ww`: re-pitch a message that did not land.
- `/session-retro`: retro on one session's transcript.

### Skills and agent instructions

- `/writing-for-agents`, `/prompt-master`: write instructions or prompts.
- `/find-skills`, `/skills-safe-update`, `/skills-sync`: find, update and
  relink skills.
- `/extract-coding-standards`: write down the standards a repo already
  enforces.

### Writing and learning

- `/writing-fragments`, `/writing-shape`, `/writing-beats`: mine raw material,
  then shape it.
- `/humanizer`: take the AI tells out of prose.
- `/teach`, `/visual-teach`: lessons, and the styling under them.

### Repo and machine setup

- `/setup-python-repo`, `/setup-matt-pocock-skills`, `/setup-pre-commit`,
  `/setup-ts-deep-modules`, `/setup-python-deep-modules`,
  `/setup-peacock-color`.
- `/wizard`: a bash walkthrough for steps only a person can do.
- `/computer-use`: drive or read a Windows window.

### Puzzles

- `/sm-link`: inspect or edit a SudokuMaker link.
- `/sp-link`: a SudokuPad short link to hand over.
- `/solve-guide`: a solve guide page for a puzzle.
- `/create-lmd-page`: post a puzzle to Logic Masters Deutschland.

### Marimo notebooks

- `/marimo-notebook`, `/marimo-pair`, `/marimo-batch`: write, pair on, or
  schedule one.
- `/jupyter-to-marimo`, `/streamlit-to-marimo`: convert to one.
- `/anywidget-generator`, `/wasm-compatibility`, `/add-molab-badge`: widgets,
  WASM check, molab badge.
- `/implement-paper`, `/implement-paper-auto`, `/auto-paper-demo`: a paper as
  a notebook.
