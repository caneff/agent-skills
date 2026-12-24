# One compiled policy engine in place of settings rules and hooks

Claude Code's permission rules (`flow/claude/settings.json`) and the Bash hooks
under `flow/claude/hooks/` stay as they are, separate pieces. They are not
replaced by one Rust binary that parses each command once (`flow-guard`).

## Why this is out of scope

The case for it, from a Gemini fresh-eyes review on 2026-12-15, rested on
cost and fragility. Neither was measured. Measured on 2026-12-15:

- **Rules.** There are 64 `ask` rules, all `Bash(...)`, plus 59 `allow` and
  12 `deny`. The review's figure was about 150.
- **Hook time.** Nine PreToolUse hooks and three PostToolUse hooks fire on a
  Bash call. Timed on `ls -la`, median of 3 runs, they take 177 ms in
  total run one after another. The slowest, `block-dangerous-git.sh`, takes
  38 ms. That is small next to one model turn.
- **Fragility.** It is real, and narrow. Session transcripts, not the
  friction log, record the blocks. Since 2026-12-01, `block-dangerous-git.sh`
  refused 438 pushes with "cannot tell where to (a cd …)", because it reads
  the word `cd` inside a quoted argument as a command. #2847 now fixes that
  one reader with the quote-aware tokenizer `block-footguns.py` already uses
  (`footgun_tokenize.py`), and #2639 fixes the same thing in
  `fast-forward-primary.sh`.

A rewrite into one engine would touch every guard and its tests. The measured
misfires come from one quote-blind splitter, which a shared tokenizer fixes.

Revisit if misfires still appear after the hooks share the tokenizer, or when
hook time shows up in a measured session.

**One exception (Chris, 2026-12-24).** Misfires did continue, all in the git
guard, so that guard alone becomes one Python program (#3276). The other hooks
and the settings rules stay separate pieces.

## Prior requests

- #2847 — "Evaluate unifying hooks and settings.json globs into one Rust AST policy engine (flow-guard)" (2026-12-15, Chris: engine rejected; reopened, narrowed to the git guard's quote-blind `cd` check)
