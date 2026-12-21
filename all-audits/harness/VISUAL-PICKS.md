# Picturing the visual picks

Read from `GRILLING.md` when a pick changes what a person sees.

## Picture the visual picks

Run this once the findings are grilled and before `GRILLING.md` § Land one spec per area,
on every pick that changes what a person sees, whichever audit raised it. A
pick is a finding decided ACT, carried-forward ones included, or in the batch
mode a contested one recommended as ACT. A pick with nothing to see skips it,
and a run with no visual pick skips the step. Why: an idea approved in words
can turn out confusing once seen (Chris, 2026-12-03).

1. **Mock each pick in a throwaway worktree** of the audited repo:
   `git worktree add --detach` at `<repo>/.claude/worktrees/mock-<name>`
   (`<repo>` is the primary checkout, even from inside another worktree),
   never outside the repo, never in the checkout itself and never on a
   branch that ships. Where the repo does not ignore `.claude/worktrees/`,
   first add that line to its `.git/info/exclude`. Not a clone: a clone
   lacks the main checkout's secrets, such as an `obs-password.txt`. Write
   the shots where the audited repo's `AGENTS.md` says shots go, reading a
   path there against the repo's own checkout, not this worktree. When it
   names no place, use `~/.local/share/all-audits-mocks/<repo>/`. Never write
   them under `/tmp`. The mock-up code is thrown away once the user has ruled
   (`git worktree remove --force`); the ticket's worker implements from the
   ruling and the pictures, not from that code.
2. **Shoot before and after through the repo's own live layer**, which its
   `AGENTS.md` names. Both pictures use the same window size and the same
   state, and each theme the product supports gets its own pair. Label every
   picture with the finding's number. Put a pair side by side with the sheet
   tool, [`sheet.py`](sheet.py) (its docstring gives the arguments), in two
   columns, never with a script of your own.
3. **Judge them yourself, then show them to the user.** Judge them by
   `flow/claude/VISUAL-INSPECTION.md` § Judging visual work. Show them by
   `flow/claude/VISUAL-INSPECTION.md` § Showing me a file.
4. **The user rules on each by number: take it, change it, or drop it.** A
   change is drawn and shown again. A drop is written to the ignore file as
   any other rejection (`GRILLING.md` § Grilling a report).

A pick that cannot be mocked (the repo has no live layer, its `AGENTS.md`
limits that layer to uses a mock is not, such as acceptance criteria only, or
the pick needs a login, a live rig or a person) is said to be so, with the
reason, and the user rules on it from words.

The specs and tickets are drafted from what the user ruled on the pictures.
