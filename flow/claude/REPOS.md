# Repos

Active repos (a commit since 2026-10-01). Each is `caneff/<name>` on GitHub
unless noted; clone it to the path shown if missing. Read the repo's own
`AGENTS.md` before changing it. Refresh this list when a repo starts or goes
quiet (`docs/research/2026-11-16-home-repo-pattern.md`).

- agent-skills: `~/.agents/skills`. Skills, flow tooling, hooks, and the global `CLAUDE.md` and `settings.json` (symlinked into `~/.claude`).
- second-brain-v2: `~/src/second-brain-v2`. The vault: `Memory/`, Discord capture.
- sudokupad-scripts: `~/src/sudokupad-scripts`, GitHub `chinstrap45/sudokupad-scripts`. Tampermonkey userscripts for SudokuPad.
- penpa-edit: `~/src/penpa-edit`, GitHub `chinstrap45/penpa-edit`. Fork of `swaroopg92/penpa-edit` (puzzle editor), standalone: never PR upstream.
- twitch-rules-scroller: `~/src/twitch-rules-scroller`. Stream rig: rules scroller, OBS glue, `stream-rig.exe`.
- sudokupad-art: `~/src/sudokupad-art`. Puzzle builds, one directory per puzzle with frozen versions.
- sudokupad-render: `~/src/sudokupad-render`. SudokuPad's offline renderer as a library: draws a puzzle from the HAR-replayed app; the SCL codec lives here.
- sudoku-kit: `~/src/sudoku-kit`. Shared CP-SAT helpers, SudokuMaker link codec, uniqueness check.
- sudokumaker-custom-constraints: `~/src/sudokumaker-custom-constraints`. SudokuMaker custom constraints in JS, tested in Node.
- grid-hunts: `~/src/grid-hunts`. One-off CP-SAT grid finders for puzzle rules.
- lmd-archive: `~/src/lmd-archive`. Backup of ChinStrap's Logic Masters puzzles: holds the LMD archive code and its output.
- visual-teach: `~/src/visual-teach`. Interactive teaching lessons from a block format.
- drills: `~/src/drills`. Interview practice drills (SQL, analytics engineering, recruiter screens).

## Not active

- career-ops: `~/src/career-ops`. Job-search tooling. Not one of the active
  repos, whatever its commit dates say (Chris, 2026-12-23). Leave it out of
  every drain, audit, sweep and cross-repo plan; touch it only when Chris
  names it for that task.
- mediawiki-analytics: `~/src/mediawiki-analytics`. dbt + duckdb analytics for
  MediaWiki data. Quiet since October 2026 (Chris, 2026-12-23).

## Archived repos

Read-only on GitHub, and still on disk. Before you plan new code for a puzzle
rule, a SudokuMaker decoder or a verdict check, look here first: a session
once planned new per-rule CP-SAT code with this repo's layers already written.

- gridfind: `~/src/gridfind`, archived 2026-10-12. Found / broke / unknown
  verdicts for grid puzzles on CP-SAT (OR-Tools). Still provides:
  - rule layers in `src/gridfind/layers/` (arrow, cage, clone, line,
    quadruple and the rest), CP-SAT encodings for about 30 rules; one module
    can hold several rules, so look a rule up in `LAYER_REGISTRY` in
    `layers/door.py`, not by file name;
  - a SudokuMaker link decoder in `src/gridfind/sudokumaker/`;
  - the verdict and witness code (`verdict.py`, `witness.py`);
  - a link corpus in `src/gridfind/links/`, found and broke cases per rule.

  Archived because the layer model cannot hold custom hunter rules
  (`caneff/gridfind#796`, `#798`). Mine it for the rule encodings; do not
  revive it. The link codec now lives in sudoku-kit and the one-off finders
  in grid-hunts.

- brain: `~/src/brain`, archived 2026-12-21. First vault (June 2026), replaced
  by second-brain-v2. Still holds six research reports in `inbox/` and three
  tool specs in `tools/`, which research-queue links to.
- research-queue: `~/src/research-queue`, archived 2026-12-23. Research briefs
  and the weekly cloud drainer for leftover quota, retired with it. Its closed
  issues hold the rulings that `Ref: caneff/research-queue#<n>` lines cite.
- second-brain: GitHub only, no checkout, archived 2026-12-21. The vault before
  second-brain-v2 (July to August 2026): its memory pipeline, daily notes and
  memory-framework research in `docs/research/`.
