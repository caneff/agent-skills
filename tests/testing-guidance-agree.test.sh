#!/usr/bin/env bash
# #2275: the testing and research guidance stops contradicting itself (audit
# #7, #18, #19, #20, #21). #7: a repo's declared test layout wins over the
# generic `tests/` tree. #18: every replaced callable comes from `mocker`;
# `monkeypatch` is for values and process state. #19: concurrent witness runs
# stay inside one foreground call. #20: a subagent running `research` does the
# job itself. #21: a wayfinder research note is the named exception to
# auto-shipping.
#
# Blind to: whether a model follows the prose; the same contradiction restated
# in words these patterns do not match.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
fail=0
flat() { # <file>: its text on one line, so a re-wrap does not fail a check
  [ -s "$root/$1" ] || { echo "FAIL: $1 missing or empty" >&2; return 1; }
  tr -s '[:space:]' ' ' <"$root/$1"
}
skill=$(flat python-testing-patterns/SKILL.md) || exit 1
review=$(flat multi-axis-code-review/references/witness.md) || exit 1
research=$(flat research/SKILL.md) || exit 1
notes=$(flat flow/claude/rules/research-notes.md) || exit 1
way=$(flat wayfinder/SKILL.md) || exit 1
has() { # <text> <fixed string> <label>
  case $1 in *"$2"*) ;; *) echo "FAIL: $3: missing '$2'"; fail=1 ;; esac
}
lacks() { # <text> <fixed string> <label>
  case $1 in *"$2"*) echo "FAIL: $3: still says '$2'"; fail=1 ;; esac
}

has "$skill" "A repo's declared test layout wins over the generic" '#7 layout'
has "$skill" 'Every replaced function, class or object is a mock and comes from `mocker`' '#18 rule'
has "$skill" '`monkeypatch` sets values and process state only' '#18 monkeypatch scope'

for f in SKILL.md references/{capture,sidecar,witness,standards-baseline,usage-limit}.md; do
  text=$(flat "multi-axis-code-review/$f") || exit 1
  lacks "$text" 'backgrounded in its own shell' "#19 $f"
done
has "$review" 'with `&` and `wait` inside one foreground Bash call, never `run_in_background`' '#19'

has "$research" 'If you are already a subagent or teammate, you are that background agent' '#20'

has "$notes" 'The one exception is a `/wayfinder` research ticket' '#21 rule'
has "$way" 'never the default branch' '#21 wayfinder'

[ "$fail" = 0 ] || exit 1
echo "ok: the testing and research guidance agrees (audit #7, #18, #19, #20, #21)"
