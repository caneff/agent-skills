# Machine load

Read before launching a solver, hunt, search or any multi-core job. Moved
here from sudokumaker-custom-constraints' `AGENTS.md` when its finders left
for `caneff/grid-hunts` (that repo's #748), so one copy serves every repo.

- **Reason before you search.** Before a hunt, count or exhaustive search, work out what the rules force (counting and parity arguments, impossible placements, symmetries that make two layouts the same), cut the search space with it and report what that reasoning ruled out; a blind sample or brute force runs only after this step, because a few lines of reasoning often prune a search or prove it empty before any core is spent. (Promoted from the weekly-retro inbox, Chris 2026-10-20.)
- **Use the repo's model.** A hunt, check or count for a puzzle type runs on the model and tools the repo already has for it, and a scratch script is written only when the repo has none and is named as scratch in the report, because a throwaway model carries its own bugs and its answers then need a second run on the repo model before Chris can trust them. (Promoted from the weekly-retro inbox, Chris 2026-11-03.)
- **One cut per round is a last resort.** Before starting a search loop that adds one cut per round, state the cost of one round and the expected number of rounds, and first try a formulation that bans whole classes at once (a region layout, a symmetry, a clue pattern), because one-cut-per-round hunts run many rounds without a find. (Promoted from the weekly-retro inbox, Chris 2026-11-23.)
- **One hunt at a time, and `--workers 1` unless told otherwise.** This box is
  a WSL2 VM other agents share; oversubscribing it has hung the desktop. Check
  `uptime` before launching anything, and never let the total worker count
  approach the core count: leave most of the cores for everyone else. The one
  exception is a driver that guards the box itself. grid-hunts'
  `finders/hunt/` driver is one: its own `--workers` flag defaults to 3 and it
  refuses to start above a 1-minute load of 24 unless `--force-load` is given,
  so a hunt built on that protocol and launched with no `--workers` at all is
  already box-safe.
- `job-run --await-memory <s>` also waits, up to `<s>` seconds, while the
  1-minute load is at or above 3/4 of the cores (`JOB_RUN_LOAD_LIMIT` sets
  another number); put it on a seam or browser run's launch line (#3193).
- Long runs go under `job-run --name <n> --timeout <s>` (a run past one hour
  needs it or `--timeout 0`, else the default limit kills it; one that needs
  more than the default memory cap takes `--memory <n>G`, and the browsers a
  job starts count against that cap) and append to a progress file, so a kill
  does not lose the result. A multi-case job prints one line per case as
  it finishes (case, verdict, seconds), in completion order, so the progress
  file answers a status check. Why: a 51-minute enumeration hid finished
  cases behind `imap` ordering, and another run printed nothing for 30 minutes.
- Reprioritise a running hunt with SIGSTOP/SIGCONT rather than kill, and sync
  found results into the repo on a timer so nothing is lost.
- Before a measurement run longer than a few minutes, state the expected wall
  clock and the decision the result changes. A result already on record (a
  prior DNF, a byte-equal baseline) is not re-measured. A refusal by a repo's
  standard driver is the recorded outcome: post it verbatim, never improvise
  a protocol to get a number.
- Before launching a long solver, search or hunt, list every available
  speedup (tighter model, channeling or decomposition, per-task splits,
  portfolio workers, warm starts, dropping constraints the goal does not
  need), apply the ones that pay and name the rest in the launch message.
  The fast approach should not wait for Chris to ask for it.
