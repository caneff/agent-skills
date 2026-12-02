#!/usr/bin/env bash
# Contract test for warn-ci-download.sh: a synthetic PostToolUse event for a
# file edit on stdin -> the warning printed as additionalContext, or nothing.
# The hook never denies: every case must exit 0 with no permission decision.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
hook="$here/warn-ci-download.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0

mkdir -p "$tmp/repo/.github/workflows" "$tmp/repo/.github/actions/a" "$tmp/repo/docs"
workflow() { # <path> <command>
  printf 'on: push\njobs:\n  t:\n    runs-on: u\n    steps:\n      - run: %s\n' "$2" > "$1"
}
workflow "$tmp/repo/.github/workflows/bad.yml" "pip install ruff"
workflow "$tmp/repo/.github/workflows/good.yml" "npm ci"
workflow "$tmp/repo/docs/example.yml" "pip install ruff"
printf 'jobs: [unclosed\n' > "$tmp/repo/.github/workflows/broken.yml"
printf 'runs:\n  using: composite\n  steps:\n    - run: wget https://x.test\n      shell: bash\n' \
  > "$tmp/repo/.github/actions/a/action.yml"
printf '#!/bin/sh\nwget https://x.test\n' > "$tmp/repo/.github/actions/a/a.sh"

# answer <tool> <file path> [hook] -> the hook's stdout; a non-zero exit fails.
answer() {
  local out rc
  jq -n --arg t "$1" --arg p "$2" '{hook_event_name:"PostToolUse",tool_name:$t,tool_input:{file_path:$p}}' > "$tmp/in.json"
  out=$(bash "${3:-$hook}" < "$tmp/in.json" 2>"$tmp/err"); rc=$?
  [ "$rc" = 0 ] || { echo "FAIL: hook exited $rc: $(cat "$tmp/err")" >&2; : > "$tmp/failed"; }
  printf '%s' "$out"
}
context() { printf '%s' "$1" | jq -r 'select(.hookSpecificOutput.hookEventName == "PostToolUse") | .hookSpecificOutput.additionalContext'; }
check() { # <name> <answer> <substring>
  local got
  got=$(context "$2")
  if [[ "$got" != *"$3"* ]]; then echo "FAIL: $1 — want '$3', got: ${2:0:400}"; fails=1
  elif printf '%s' "$2" | jq -e 'has("decision") or (.hookSpecificOutput | has("permissionDecision"))' >/dev/null; then
    echo "FAIL: $1 — the hook ruled on the call: $2"; fails=1
  else echo "PASS: $1"; fi
}
silent() { if [ -n "$2" ]; then echo "FAIL: $1 — want nothing, got: ${2:0:400}"; fails=1; else echo "PASS: $1"; fi; }

for tool in Edit Write MultiEdit; do
  check "$tool of an unguarded workflow warns with the line" \
    "$(answer $tool "$tmp/repo/.github/workflows/bad.yml")" "bad.yml:6: \`pip install\`"
done
check "a composite action warns" "$(answer Edit "$tmp/repo/.github/actions/a/action.yml")" "action.yml:4: \`wget\`"
silent "a clean workflow says nothing" "$(answer Edit "$tmp/repo/.github/workflows/good.yml")"
silent "a path outside .github says nothing" "$(answer Edit "$tmp/repo/docs/example.yml")"
silent "a non-YAML file under actions says nothing" "$(answer Write "$tmp/repo/.github/actions/a/a.sh")"
silent "an event with no file path says nothing" "$(answer Edit "")"
check "a workflow the checker cannot read is said, not passed" \
  "$(answer Write "$tmp/repo/.github/workflows/broken.yml")" "not checked"
# A copy of the hook with no checker beside its repo path.
mkdir -p "$tmp/tree/flow/claude/hooks"
cp "$hook" "$tmp/tree/flow/claude/hooks/"
check "a missing checker is said, not passed" \
  "$(answer Edit "$tmp/repo/.github/workflows/good.yml" "$tmp/tree/flow/claude/hooks/warn-ci-download.sh")" "not checked"

registered=$(jq -r '.hooks.PostToolUse[] | select(.matcher == "Edit|Write|MultiEdit") | .hooks[].command' "$here/../settings.json")
if [[ "$registered" == *"/flow/claude/hooks/warn-ci-download.sh"* ]]; then echo "PASS: settings.json registers it on Edit, Write and MultiEdit"
else echo "FAIL: settings.json has no PostToolUse Edit|Write|MultiEdit entry for warn-ci-download.sh"; fails=1; fi

[ -e "$tmp/failed" ] && fails=1
exit $fails
