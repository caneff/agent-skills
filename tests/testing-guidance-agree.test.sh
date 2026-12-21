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
org=$(flat python-testing-patterns/references/test-organization.md) || exit 1
best=$(flat python-testing-patterns/references/best-practices.md) || exit 1
patch=$(flat python-testing-patterns/references/monkeypatch.md) || exit 1
mock=$(flat python-testing-patterns/references/mocking.md) || exit 1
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

has "$org" "A repo's declared layout wins over the tree and the config below" '#7 organization'
has "$best" "A repo's declared layout wins over these" '#7 best practices'

has "$patch" 'Every replaced function, class or object is a mock and comes from `mocker`' '#18 rule'
lacks "$patch" 'monkeypatch.setattr("requests.get"' '#18 requests stand-in'
lacks "$patch" 'monkeypatch.setattr("module.Database"' '#18 class stand-in'
lacks "$patch" 'monkeypatch.setattr("datetime.datetime"' '#18 datetime stand-in'
lacks "$patch" 'mock_function' '#18 function stand-in'
lacks "$patch" 'Use for simple mocking' '#18 best practice'
lacks "$patch" 'env var mocking' '#18 env var wording'
lacks "$patch" 'reusable mocking' '#18 fixture wording'
has "$mock" '### Patch the clock' '#18 time example'
# Any setattr beyond these value targets is a stand-in, however it is worded.
extra=$(grep -o 'monkeypatch\.setattr([^)]*' "$root/python-testing-patterns/references/monkeypatch.md" |
  grep -Ev 'setattr\((config, "(debug|timeout)"|module, "MAX_RETRIES")')
[ -z "$extra" ] || { echo "FAIL: #18 setattr target is not a value: $extra"; fail=1; }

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
