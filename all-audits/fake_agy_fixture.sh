#!/usr/bin/env bash
# Test fixture: a fake `agy` binary for the second-opinion tests (#2479). The
# prompt is the argument after `-p`; every audit it names writes a report and
# the manifest the prompt asked for, so one run covers any --only list.
# FAKE_AGY_NOOP=1: write nothing (no manifest).
# FAKE_AGY_MISSING_REPORT=1: write a manifest whose report_path names no file.
# FAKE_AGY_FINDINGS_FILE=<file>: copy it to findings.jsonl beside the report.
# FAKE_AGY_EXIT=<n>: exit n after writing.
# FAKE_AGY_SLEEP=<s>: sleep s seconds first, then exit 0 (past a short
# --print-timeout, as agy does when it cancels a turn).
# FAKE_AGY_QUOTA=1: print a quota refusal and exit 1, writing nothing.
# FAKE_AGY_QUOTA_FIRST=<n> with FAKE_AGY_COUNTER=<file>: only the first n
# starts (counted in the file) are refused for quota, the rest run (#3199).
# FAKE_AGY_QUOTA_MATCH=<text>: only starts whose prompt holds <text> count.
# FAKE_AGY_SAYS=<text>: print it (the JSON answer) after a line of noise, as a
# real log mixes stderr with the answer; then carry on.
# FAKE_AGY_STARTS=<file>: every start appends its prompt's first line.
# FAKE_AGY_RESPONSE=<text>: the JSON answer of a prompt asking for no manifest
# carries it as "response", as a synthesis or prepass answer does.
# FAKE_AGY_FLAGS=<file>: every start appends its argv less the prompt.
# FAKE_AGY_PROMPTS=<file>: every start appends its whole prompt.
# FAKE_AGY_CONVERSATIONS=<file>: every start appends the conversation it ran in.
# FAKE_AGY_NO_ID=1: the JSON answer names no conversation.
# FAKE_AGY_INFLIGHT=<dir>: every start appends to <dir>/counts how many starts
# are running (itself included) and stays running for half a second.
# `--conversation <id>` continues that conversation, as agy does.
# Every start prints a JSON answer naming a conversation and writes that
# conversation's transcript under HOME, as agy does.
# FAKE_AGY_BYPASS=1: the transcript holds a run_command with BypassSandbox true.
# FAKE_AGY_NO_TRANSCRIPT=1: write no transcript.
# FAKE_OPEN_PAGELIB=<pagelib.py>: after writing the report, run
# `pagelib.py open` on it, as an audit told not to open its page might
# (#3196); a refusal is ignored.
set -euo pipefail
prompt="" flags=()
while [ $# -gt 0 ]; do
  if [ "$1" = "-p" ]; then prompt="$2"; shift 2; else flags+=("$1"); shift; fi
done

# The usage read (`agy -p /usage`, #3199) is no audit start: it answers the
# file named by FAKE_AGY_USAGE, or a reply with no buckets (a failed read).
if [ "$prompt" = "/usage" ]; then
  if [ -n "${FAKE_AGY_USAGE:-}" ]; then cat "$FAKE_AGY_USAGE"; else echo '{"status": "SUCCESS"}'; fi
  exit 0
fi

[ -z "${FAKE_AGY_STARTS:-}" ] || printf '%s\n' "$(printf '%s' "$prompt" | head -1)" >>"$FAKE_AGY_STARTS"
[ -z "${FAKE_AGY_FLAGS:-}" ] || printf '%s\n' "${flags[*]}" >>"$FAKE_AGY_FLAGS"
[ -z "${FAKE_AGY_PROMPTS:-}" ] || printf '%s\n' "$prompt" >>"$FAKE_AGY_PROMPTS"

conversation="fake-$$"
for i in "${!flags[@]}"; do
  [ "${flags[$i]}" != "--conversation" ] || conversation="${flags[$((i + 1))]}"
done
[ -z "${FAKE_AGY_CONVERSATIONS:-}" ] || printf '%s\n' "$conversation" >>"$FAKE_AGY_CONVERSATIONS"
if [ -n "${FAKE_AGY_INFLIGHT:-}" ]; then
  mkdir -p "$FAKE_AGY_INFLIGHT/live"
  touch "$FAKE_AGY_INFLIGHT/live/$$"
  trap 'rm -f "$FAKE_AGY_INFLIGHT/live/$$"' EXIT
  ls "$FAKE_AGY_INFLIGHT/live" | wc -l >>"$FAKE_AGY_INFLIGHT/counts"
  sleep 0.5
fi
response=""
if [ -n "${FAKE_AGY_RESPONSE:-}" ] && ! printf '%s' "$prompt" | grep -q 'write a manifest to'; then
  response=", \"response\": \"$FAKE_AGY_RESPONSE\""
fi
id="\"conversation_id\": \"$conversation\", "
[ -z "${FAKE_AGY_NO_ID:-}" ] || id=""
printf '{%s"status": "SUCCESS"%s}\n' "$id" "$response"
if [ -z "${FAKE_AGY_NO_TRANSCRIPT:-}" ]; then
  logs="$HOME/.gemini/antigravity-cli/brain/$conversation/.system_generated/logs"
  mkdir -p "$logs"
  bypass=false
  [ -z "${FAKE_AGY_BYPASS:-}" ] || bypass=true
  printf '{"tool_calls": [{"name": "run_command", "args": {"CommandLine": "ls", "BypassSandbox": %s}}]}\n' \
    "$bypass" >"$logs/transcript_full.jsonl"
fi

[ -z "${FAKE_AGY_SAYS:-}" ] || { echo "a stderr line"; printf '%s\n' "$FAKE_AGY_SAYS"; }
[ -z "${FAKE_AGY_SLEEP:-}" ] || { sleep "$FAKE_AGY_SLEEP"; exit 0; }
if [ -n "${FAKE_AGY_QUOTA_FIRST:-}" ] && printf '%s' "$prompt" | grep -qF -- "${FAKE_AGY_QUOTA_MATCH:-}"; then
  printf 'x' >>"$FAKE_AGY_COUNTER"
  if [ "$(wc -c <"$FAKE_AGY_COUNTER")" -le "$FAKE_AGY_QUOTA_FIRST" ]; then
    echo "RESOURCE_EXHAUSTED: quota reached"; exit 1
  fi
fi
[ -z "${FAKE_AGY_QUOTA:-}" ] || { echo "RESOURCE_EXHAUSTED: quota reached"; exit 1; }
[ -z "${FAKE_AGY_NOOP:-}" ] || exit 0

manifest="$(printf '%s' "$prompt" | grep -oP 'write a manifest to \K\S+' || true)"
[ -n "$manifest" ] || exit 0
dir="$(dirname "$manifest")/report"
mkdir -p "$dir"
[ -n "${FAKE_AGY_MISSING_REPORT:-}" ] || echo '<html><body>agy report</body></html>' >"$dir/report.html"
[ -z "${FAKE_AGY_FINDINGS_FILE:-}" ] || cp "$FAKE_AGY_FINDINGS_FILE" "$dir/findings.jsonl"
printf '{"report_path": "%s/report.html", "count": 1, "headline": "agy found one"}\n' "$dir" >"$manifest"
[ -z "${FAKE_OPEN_PAGELIB:-}" ] || python3 "$FAKE_OPEN_PAGELIB" open "$dir/report.html" || true
exit "${FAKE_AGY_EXIT:-0}"
