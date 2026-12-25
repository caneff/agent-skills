#!/bin/bash
# Background job recorder (PreToolUse, Bash): rewrites a `run_in_background`
# Bash call to run under `job-run`, so a job that is SIGKILLed still leaves a
# directory holding what it printed and how it ended (`job-run --status
# <name>`). The name goes in permissionDecisionReason, not systemMessage: a
# warning banner on every background job would be noise.
#
# It degrades and does not block, with three denials: every background call of
# a review axis (`agent_type` diff-reviewer), a background `witness-check.sh`,
# and a poll loop. job-run owns the poll test, so a bare
# `job-run -- bash -c '<loop>'` is refused there too, and without job-run on
# PATH the loop passes through, said so. A call it cannot wrap passes through
# and says so: the one failure worse than no record is an agent believing in
# a record that was never written. An already-wrapped command passes through
# silently. Every path exits 0: a bookkeeping hook's own failure is never the
# tool call's.
#
# The job body runs under `bash -o pipefail` (job-run adds it), so a failed
# pipe stage fails the job. Limits, by design: the body runs in a fresh
# `bash -c`, so the session's functions and aliases are out of scope, and
# job-run's tee is line-oriented, so binary stdout is not preserved. A job
# that needs either writes its own file and is run unwrapped.
#
# Ordering: hooks on one matcher each see the original input, their rewrites do
# not chain, and exactly one `updatedInput` survives at random
# (docs/research/run-in-background-reaches-pretooluse.md). Registration must
# leave exactly one producer of `updatedInput` on the Bash matcher.
set -u

INPUT=$(cat 2>/dev/null) || exit 0
command -v jq >/dev/null 2>&1 || exit 0

field() { printf '%s' "$INPUT" | jq -r "$1" 2>/dev/null || true; }

IFS=$'\t' read -r tool background id <<<"$(field '
  [ .tool_name // "", (.tool_input.run_in_background // false | tostring),
    .tool_use_id // "" ] | @tsv')"
[ "$tool" = Bash ] || exit 0
[ "$background" = true ] || exit 0

# The probe: docs/research/2026-12-16-nested-agent-report-routing.md.
if [ "$(field '.agent_type // ""')" = diff-reviewer ]; then
  jq -nc '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",
    permissionDecisionReason:"A review axis runs every command in the foreground, never with run_in_background (#3001): stopping with a background shell live sends your report to the top session, not to the worker waiting for it. Re-issue the call without run_in_background, with a timeout up to 600000 ms, split so it fits: a call that outlives its timeout is moved to the background too."}}'
  exit 0
fi

cmd=$(field '.tool_input.command // ""')

# Checked before the already-wrapped pass-through, since a job-run wrapper does
# not cure it. Only a run is denied: the script at the head of a command, after
# a separator, or handed to bash/sh. A mention (`rg -n witness-check.sh docs`)
# is an ordinary job.
wc_head='(^|[;&|(])[[:space:]]*[^[:space:]]*witness-check\.sh([[:space:]]|$)'
wc_shell='(^|[[:space:];&|(])(bash|sh)([[:space:]]+-[[:alnum:]-]+)*[[:space:]]+[^[:space:]]*witness-check\.sh([[:space:]]|$)'
case "$cmd" in
  *witness-check.sh*)
    if [[ $cmd =~ $wc_head || $cmd =~ $wc_shell ]]; then
    jq -nc '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",
      permissionDecisionReason:"witness-check.sh must run in the foreground, never with run_in_background (#1921): a backgrounded run whose completion notice never arrives leaves the review waiting on nothing. Re-issue the call without run_in_background; the Bash tool timeout is the ceiling."}}'
    exit 0
    fi ;;
esac

# Already under job-run: a record exists. Matched only where a command can
# start (the head of the line, or after a separator), so a job that merely
# mentions the phrase (`grep -r 'job-run --name ' .`) is an ordinary job and
# gets its record.
wrapped=0
case "$cmd" in
  "job-run "*|*[\;\&\|]" job-run "*|*[\;\&\|]"job-run "*|*"
job-run "*) wrapped=1 ;;
esac
# So is one whose first real command is job-run, past assignments, `cd`,
# `command -v` checks and `bash -c`, or a later `VAR=x job-run`.
# block-footguns.py reads it with its tokenizer, answering 0 or 3; when it
# cannot run, the call is wrapped, which costs a second record and never loses
# one, and says so.
unread=""
case "$cmd" in
  *job-run*)
    if [ "$wrapped" = 0 ]; then
      printf '%s' "$cmd" \
        | python3 "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/block-footguns.py" --starts-job-run 2>/dev/null
      case $? in
        0) wrapped=1 ;;
        3) ;;
        *) unread="job-run: could not tell whether this call already runs job-run (block-footguns.py --starts-job-run failed), so it is wrapped and may record twice." ;;
      esac
    fi ;;
esac

skip() {
  jq -nc --arg m "job-run: $1, so this background job runs unwrapped and will leave no record. \`job-run --status\` will not find it." \
    '{systemMessage:$m}'
  exit 0
}

if [ "$wrapped" = 0 ]; then
  [ -n "$cmd" ] || skip "this call carries no command to wrap"
  command -v job-run >/dev/null 2>&1 || skip "job-run is not on PATH (run flow/install.sh)"
fi
command -v job-run >/dev/null 2>&1 || exit 0
# job-run refuses a script ending in a top-level `&` and one that polls;
# wrapping either would fail the call, so the hook asks job-run (--check).
# Asked for an already-wrapped command too: no job-run judges what follows the
# one it names.
refusal=$(job-run --check -- bash -c "$cmd" 2>&1); check_rc=$?
# Exit 2 is the one refusal that denies: a poll loop, which passing through
# would run. Any other non-zero is a call job-run cannot take, which passes
# through and says so.
if [ "$check_rc" = 2 ]; then
  jq -nc --arg r "${refusal#job-run: }" \
    '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
  exit 0
fi
if [ "$wrapped" = 1 ]; then
  [ "$check_rc" = 0 ] \
    || jq -nc --arg m "job-run: this call already runs job-run, but ${refusal#job-run: }" '{systemMessage:$m}'
  exit 0
fi
[ "$check_rc" = 0 ] || skip "${refusal#job-run: }"

# The slug is the description, else the command's first word, unless that is a
# shell builtin or file verb, which names the setup around the job, not the
# job: then `job`. The id keeps concurrent runs of one command apart, so
# job-run's name-collision refusal can never fail the tool call.
slugify() {
  tr -c 'A-Za-z0-9' '-' | tr -s '-' | sed 's/^-//' | cut -c1-"$1" | sed 's/-*$//'
}
desc=$(field '.tool_input.description // "" | if type == "string" then . else "" end')
slug=$(printf '%s' "$desc" | slugify 40)
if [ -z "$slug" ]; then
  first=$(printf '%s\n' "$cmd" | sed -E -n '1{s/^[[:space:]({]+//;s/[[:space:];|&)].*//;p}')
  case "${first##*/}" in
    rm|cd|mkdir|rmdir|mv|cp|ln|touch|chmod|chown|pushd|popd|export|set|unset|source|.|true|:|echo|\
    for|while|until|if|case|select|time|exec|test|\[|\[\[) ;;
    *) slug=$(printf '%s' "$first" | slugify 24) ;;
  esac
fi
slug=${slug:-job}
# No tool_use_id, no stable key, so uniqueness wins: two concurrent jobs
# sharing a name would hit job-run's live-name refusal and fail the tool call.
[ -n "$id" ] || id="$$$RANDOM"
[ ${#id} -gt 8 ] && id=${id: -8}
name="$slug-$(printf '%s' "$id" | tr -c 'A-Za-z0-9' '-')"

# A subagent's call names it to job-run (`--agent`), so the job-wake mod wakes
# that agent, not the lead. The mod names an explicit job-run call itself, but
# this rewrite runs beneath the mod. Only a plain id goes on the command line;
# any other leaves the wake the lead's. The mod's PLAIN_ID
# (flow/mods/job-wake/hooks/launcher.ts) is the same rule.
agent=$(field '.agent_id // "" | if type == "string" then . else "" end')
[[ "$agent" =~ ^[A-Za-z0-9@._-]+$ ]] || agent=""

out=$(printf '%s' "$INPUT" | jq -c --arg n "$name" --arg c "$cmd" --arg u "$unread" --arg a "$agent" '
  { hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecisionReason: "job-run: recording as \($n); read it with `job-run --status \($n)`",
      updatedInput: (.tool_input + {
        command: ("job-run " + (if $a == "" then "" else "--agent \($a | @sh) " end) + "--name \($n) -- bash -c " + ($c | @sh)),
        run_in_background: true
      }) } }
  + (if $u == "" then {} else {systemMessage: $u} end)' 2>/dev/null)
[ -n "$out" ] || skip "the rewrite could not be built for this call"
printf '%s\n' "$out"
exit 0
