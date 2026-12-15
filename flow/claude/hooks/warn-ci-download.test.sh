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
printf -- '- x\n' > "$tmp/repo/.github/actions/a/data.yml"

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
workflow "$tmp/repo/.github/workflows/quoted.yml" "echo 'pip install ruff'"
check "a quoted command is said apart from a finding" \
  "$(answer Edit "$tmp/repo/.github/workflows/quoted.yml")" "quoted string below begins with a download command"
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

# A copy of the hook beside a stub checker, for what a real one cannot be made
# to do on demand.
stub() { # <name> <python body> -> the copied hook's path
  mkdir -p "$tmp/$1/flow/claude/hooks" "$tmp/$1/ci-downloads"
  cp "$hook" "$tmp/$1/flow/claude/hooks/"
  printf '%s\n' "$2" > "$tmp/$1/ci-downloads/audit.py"
  printf '%s' "$tmp/$1/flow/claude/hooks/warn-ci-download.sh"
}
crashed=$(answer Edit "$tmp/repo/.github/workflows/good.yml" "$(stub crash 'raise RuntimeError("boom")')")
check "a checker that crashes is said as unchecked" "$crashed" "not checked"
if [[ "$crashed" == *"downloads a tool"* ]]; then echo "FAIL: a crash is reported as a download"; fails=1
else echo "PASS: a crash is not reported as a download"; fi
slow=$(CI_DOWNLOAD_TIMEOUT=1 answer Edit "$tmp/repo/.github/workflows/good.yml" "$(stub slow 'import time; time.sleep(30)')")
check "a timed-out checker says it timed out" "$slow" "timed out after 1 s"
silent "a data file under actions says nothing" "$(answer Write "$tmp/repo/.github/actions/a/data.yml")"

# Local gates (#2584): ruff is a locked dev dependency of this repo.
mkdir -p "$tmp/local/.git" "$tmp/local/tests" "$tmp/local/.claude/hooks" "$tmp/local/.githooks" "$tmp/local/src"
printf '[dependency-groups]\ndev = ["ruff==0.6.9"]\n' > "$tmp/local/pyproject.toml"
printf '[[package]]\nname = "ruff"\nversion = "0.6.9"\n' > "$tmp/local/uv.lock"
printf 'fmt:\n    uvx ruff format .\n' > "$tmp/local/justfile"
check "a justfile uvx warns with the line" "$(answer Edit "$tmp/local/justfile")" "justfile:2: \`uvx ruff\`"
printf 'fmt:\n    uv run ruff format .\n' > "$tmp/local/justfile"
silent "a justfile uv run of a locked dev dependency says nothing" "$(answer Edit "$tmp/local/justfile")"
for gate in tests/all.sh .claude/hooks/h.sh .githooks/pre-commit x.just src/build.sh; do
  printf 'uvx ruff\n' > "$tmp/local/$gate"
done
printf 'a:\n    uvx ruff\n' > "$tmp/local/x.just"
for gate in tests/all.sh .claude/hooks/h.sh .githooks/pre-commit x.just; do
  check "$gate warns" "$(answer Write "$tmp/local/$gate")" "\`uvx ruff\`"
done
# The hook's filter and gatefiles.is_gate name the same files.
for gate in JUSTFILE .Justfile x.just .JUSTFILE X.JUST tests/a.sh tests/a.py hooks/a.sh .githooks/pre-push \
  .githooks/README .githooks/.gitkeep .husky/commit-msg .husky/a.sh .githooks/a.md src/a.sh; do
  mkdir -p "$tmp/parity/$(dirname "$gate")"
  printf 'uvx ruff\n' > "$tmp/parity/$gate"
  [[ "${gate,,}" == *just* ]] && printf 'a:\n    uvx ruff\n' > "$tmp/parity/$gate"
  hooked=no read_by=no
  [ -n "$(answer Edit "$tmp/parity/$gate")" ] && hooked=yes
  python3 "$here/../../../ci-downloads/audit.py" "$tmp/parity/$gate" >/dev/null 2>&1; [ $? = 1 ] && read_by=yes
  if [ "$hooked" = "$read_by" ]; then echo "PASS: hook and checker agree on $gate ($hooked)"
  else echo "FAIL: $gate — hook warns: $hooked, checker reads it: $read_by"; fails=1; fi
done
silent "a script outside tests and hooks says nothing" "$(answer Write "$tmp/local/src/build.sh")"

registered=$(jq -r '.hooks.PostToolUse[] | select(.matcher == "Edit|Write|MultiEdit") | .hooks[].command' "$here/../settings.json")
if [[ "$registered" == *"/flow/claude/hooks/warn-ci-download.sh"* ]]; then echo "PASS: settings.json registers it on Edit, Write and MultiEdit"
else echo "FAIL: settings.json has no PostToolUse Edit|Write|MultiEdit entry for warn-ci-download.sh"; fails=1; fi

[ -e "$tmp/failed" ] && fails=1
exit $fails
