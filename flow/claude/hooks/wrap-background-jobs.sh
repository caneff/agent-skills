#!/bin/bash
# Background job recorder (PreToolUse, Bash).
#
# A plain `run_in_background` Bash job that is SIGKILLed says nothing on the way
# down, and the only account of it was the process's own stdout, which died with
# it. This hook rewrites such a call to run under `job-run`, so the job leaves a
# directory on disk holding what it printed and how it ended, whether or not it
# survives. Read it back with `job-run --status <name>`.
#
# The name is derived from the call — the Bash description (else the first word
# of the command, unless that is a shell builtin or file verb) plus a slice of the tool_use_id — so it is stable for that
# call and unique across calls. The caller learns it from the rewritten command,
# which the background task's own completion notice echoes back verbatim; it is
# repeated in permissionDecisionReason rather than in systemMessage, because a
# warning banner on every background job would be noise, and nothing here is a
# warning.
#
# It degrades and does not block, with three exceptions: every background call of
# a review axis (`agent_type` diff-reviewer) is denied (#3001), a background
# `witness-check.sh` call is denied (#1929), and a poll loop is denied,
# naming pr_settle.py and `gh run watch` (#1705). job-run owns that test, so a
# bare `job-run -- bash -c '<loop>'` is refused there too. A call it cannot
# wrap — no command, or `job-run` not on PATH — passes through unchanged *and*
# says so, because the one failure worse than no record is an agent believing in
# a record that was never written. A poll loop is denied only when job-run is
# there to judge it: without job-run the call passes through, said so.
# An already-wrapped command passes through silently: that record exists.
#
# Every path exits 0. A bookkeeping hook must never be the reason a real command
# does not run, so its own failure is never the tool call's.
#
# The job body runs under `bash -o pipefail` (job-run adds it, #1703), so a
# failed pipe stage fails the job and `job-run --status` names the stage.
#
# Two limits of the wrapping, by design: the job body runs in a fresh `bash -c`,
# so shell functions and aliases the session had defined are not in scope, and
# job-run's tee is line-oriented, so binary output on stdout is not preserved.
# Neither is what a background job wants; a job that needs either should write
# its own file and be run unwrapped.
#
# Ordering: hooks on one matcher each see the original input, their rewrites do
# not chain, and exactly one `updatedInput` survives at random — measured in
# docs/research/run-in-background-reaches-pretooluse.md. Registration must
# therefore leave exactly one producer of `updatedInput` on the Bash matcher.
set -u

INPUT=$(cat 2>/dev/null) || exit 0
command -v jq >/dev/null 2>&1 || exit 0

field() { printf '%s' "$INPUT" | jq -r "$1" 2>/dev/null || true; }

IFS=$'\t' read -r tool background id <<<"$(field '
  [ .tool_name // "", (.tool_input.run_in_background // false | tostring),
    .tool_use_id // "" ] | @tsv')"
[ "$tool" = Bash ] || exit 0
[ "$background" = true ] || exit 0

# A review axis's background call is denied (#3001): a nested agent that stops
# with a background shell of its own live reports to the top session, not to the
# agent that started it (docs/research/2026-12-16-nested-agent-report-routing.md).
if [ "$(field '.agent_type // ""')" = diff-reviewer ]; then
  jq -nc '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",
    permissionDecisionReason:"A review axis runs every command in the foreground, never with run_in_background (#3001): stopping with a background shell live sends your report to the top session, not to the worker waiting for it. Re-issue the call without run_in_background, with a timeout up to 600000 ms, split so it fits: a call that outlives its timeout is moved to the background too."}}'
  exit 0
fi

cmd=$(field '.tool_input.command // ""')

# A background witness-check.sh is denied (#1929): a run whose completion notice
# never arrives leaves the reviewer waiting on nothing. Checked before the
# already-wrapped pass-through, since a job-run wrapper does not cure it. A deny
# carries no `updatedInput`, so the one-producer rule above is untouched.
# Only a run is denied: the script at the head of a command, after a separator,
# or handed to bash/sh. A mention (`rg -n witness-check.sh docs`) is an ordinary job.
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

# Already under job-run: a record exists, so wrapping again would only risk
# nesting, and warning about a missing record would be a lie. Matched only where
# a command can start — the head of the line, or after a separator — so a job
# that merely mentions or quotes the phrase (`grep -r 'job-run --name ' .`) is an
# ordinary job and deserves its record.
wrapped=0
case "$cmd" in
  "job-run "*|*[\;\&\|]" job-run "*|*[\;\&\|]"job-run "*|*"
job-run "*) wrapped=1 ;;
esac
# So is one whose first real command is job-run, past assignments, `cd`,
# `command -v` checks and `bash -c`, or a later `VAR=x job-run` (#2372).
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

skip() { # skip <why> — pass the call through, and say a record will not exist
  jq -nc --arg m "job-run: $1, so this background job runs unwrapped and will leave no record. \`job-run --status\` will not find it." \
    '{systemMessage:$m}'
  exit 0
}

if [ "$wrapped" = 0 ]; then
  [ -n "$cmd" ] || skip "this call carries no command to wrap"
  command -v job-run >/dev/null 2>&1 || skip "job-run is not on PATH (run flow/install.sh)"
fi
command -v job-run >/dev/null 2>&1 || exit 0
# job-run refuses a script ending in a top-level `&` (#1901) and one that polls
# (#1705); wrapping either would fail the call, so the hook asks job-run
# (--check). A trailing & passes the call through with the reason; a poll loop
# denies it (below), in an already-wrapped command too, since no job-run judges
# what follows the one it names.
refusal=$(job-run --check -- bash -c "$cmd" 2>&1); check_rc=$?
# Exit 2 is the one refusal that denies (#1705): a poll loop in a job is the spin
# the no-poll rule bans, and passing it through would run it. Any other non-zero
# is a call job-run cannot take, which passes through and says so.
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

# <slug> - <tail of the tool_use_id>. The slug is the Bash call's description
# (what the job is, which the job-wake prompt then shows), else the first word
# of the command — unless that word is a shell builtin or file verb (`rm`, `cd`,
# `mkdir`, `for`, ...) that names the setup around the job, not the job (#1711):
# then `job`. The id makes concurrent runs of the same command distinct, so the
# wrapper's name-collision refusal can never turn into a failed tool call.
slugify() { # slugify <max-length> ; stdin -> legal name fragment, may be empty
  tr -c 'A-Za-z0-9' '-' | tr -s '-' | sed 's/^-//' | cut -c1-"$1" | sed 's/-*$//'
}
desc=$(field '.tool_input.description // "" | if type == "string" then . else "" end')
slug=$(printf '%s' "$desc" | slugify 40)
if [ -z "$slug" ]; then
  # first word of the first line, past any leading ( or {
  first=$(printf '%s\n' "$cmd" | sed -E -n '1{s/^[[:space:]({]+//;s/[[:space:];|&)].*//;p}')
  case "${first##*/}" in
    rm|cd|mkdir|rmdir|mv|cp|ln|touch|chmod|chown|pushd|popd|export|set|unset|source|.|true|:|echo|\
    for|while|until|if|case|select|time|exec|test|\[|\[\[) ;;
    *) slug=$(printf '%s' "$first" | slugify 24) ;;
  esac
fi
slug=${slug:-job}
# With no tool_use_id there is no stable key, and uniqueness has to win: two
# concurrent jobs sharing a name would hit job-run's live-name refusal and fail
# the very tool call this hook promises never to fail.
[ -n "$id" ] || id="$$$RANDOM"
[ ${#id} -gt 8 ] && id=${id: -8}
name="$slug-$(printf '%s' "$id" | tr -c 'A-Za-z0-9' '-')"

# A subagent's call names it to job-run (`--agent`), so the job-wake mod wakes
# that agent rather than the lead (#1902). The mod names an explicit job-run
# call itself, but this rewrite runs beneath the mod, so it never sees this one.
# Only a plain id goes on the command line, quoted besides; any other leaves the
# wake the lead's. The mod's PLAIN_ID (flow/mods/job-wake/hooks/launcher.ts) is
# the same rule for the calls it names.
agent=$(field '.agent_id // "" | if type == "string" then . else "" end')
[[ "$agent" =~ ^[A-Za-z0-9@._-]+$ ]] || agent=""

# The rewrite edits the original tool_input rather than replacing it, so a
# description or a timeout the caller set survives the wrapping.
out=$(printf '%s' "$INPUT" | jq -c --arg n "$name" --arg c "$cmd" --arg u "$unread" --arg a "$agent" '
  { hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecisionReason: "job-run: recording as \($n); read it with `job-run --status \($n)`",
      updatedInput: (.tool_input + {
        command: ("job-run " + (if $a == "" then "" else "--agent \($a | @sh) " end) + "--name \($n) -- bash -c " + ($c | @sh)),
        run_in_background: true
      }) } }
  + (if $u == "" then {} else {systemMessage: $u} end)' 2>/dev/null)
# A rewrite that could not be built is a pass-through that says so, never a
# silent one — silence is the hole this hook exists to close.
[ -n "$out" ] || skip "the rewrite could not be built for this call"
printf '%s\n' "$out"
exit 0
