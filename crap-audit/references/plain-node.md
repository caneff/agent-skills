# Plain Node path (`node --test`, no vitest/jest)

A JavaScript repo whose tests run on `node --test` (no vitest, no jest) has no
`crap-typescript` runner. Never write your own coverage hook; use the shipped,
tested one. It needs Node 22.15+ (`module.registerHooks`) and fails with a
message saying so on an older Node.

- `node-coverage-hook.cjs` instruments the listed source files through
  `istanbul-lib-instrument` as Node loads them and dumps Istanbul counters per
  process. It takes `esModules` from the format Node resolved
  (`result.format === 'module'`), never the extension: an ES module saved as
  `.js` is a module. It fails the import loudly, naming the file, on an
  instrument error, a missing variable or a listed file that does not exist.
- `capped-run.sh <cap> -- <cmd>` runs the suite in a memory-capped systemd
  unit with no swap, so a runaway suite is an OOM kill of its own unit, not a
  dead VM. It passes `PATH`, `HOME`, `NODE_OPTIONS` and `CRAP_*` through to the
  unit and refuses to run uncapped when `systemd-run` is absent: do not fall
  back to an uncapped run.
- `merge-hits.cjs <hits-dir>` sums the per-process dumps into one
  `coverage-final.json` on stdout, and exits non-zero when there are none.

1. `istanbul-lib-instrument` is pinned in the skills repo's `package.json`; use `~/.agents/skills` as the tools dir (never install into the audited repo).
   Write the in-scope source files, repo-root-relative, one per line, to a
   list file.
2. Export `CRAP_TOOLS` (`~/.agents/skills`), `CRAP_ROOT` (repo root), `CRAP_FILES` (the
   list), `CRAP_HITS` (an empty scratch dir) and
   `NODE_OPTIONS="--require $HOME/.agents/skills/crap-audit/node-coverage-hook.cjs"`.
3. Run the suite capped, with a low `--test-concurrency` (the cap is per unit,
   so concurrent files share it):
   `bash ~/.agents/skills/crap-audit/capped-run.sh 6G -- node --test <files>`.
   **This run is instrumented, so its durations are not timings.** Inside a
   sweep, wrap it in `python3 ~/.agents/skills/performance/audit.py --record
   .scratch/crap-audit --sweep <manifest path> -- <that command>`: the stamp
   records `instrumented` (the hook is in `NODE_OPTIONS`), and `performance`
   reports its test-cost lens not run for it, so a slow
   `sudokupad-sync.user.js` under the hook is never ranked as a slow test. A
   timing of such a repo comes from `performance` outside a sweep
   (`performance/SKILL.md`); crap-audit keeps instrumenting every listed file.
4. `node ~/.agents/skills/crap-audit/merge-hits.cjs "$CRAP_HITS" >
   <report-dir>/coverage-final.json`, then feed that to the Istanbul fallback
   join in [`typescript.md`](typescript.md).
