#!/bin/bash
# Flag hook (PreToolUse, Bash): denies a call that replaces a gate command's exit
# status, so red reads green: a pipe into tail/head/grep/tee, or a trailing
# command. Both are judged in the outer shell, where `job-run`'s own `pipefail`
# does not reach, and inside `bash -c` / `sh -c` scripts. The reason names the
# form that works (flow/claude/SHELL-SAFETY.md § Reading a gate exit status).
# It denies on every call, never once per session: the slip recurs within a
# session. Allowed, and silent: a pipe in a call that sets `pipefail`, a call
# that reads `PIPESTATUS`, a trailing command after `set -e` or after the
# status is saved, and any command that is not a gate. Its own failures (a
# missing lib, an unreadable `-c` script) are additionalContext and do not
# block.

# shellcheck source=teach-lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/teach-lib.sh" 2>/dev/null || {
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Flag hook error: teach-lib.sh is missing beside flag-masked-exit.sh, so it cannot flag a masked exit status."}}'
  exit 0
}

WRAPPERS=" env time sudo nohup exec command if then else elif do while until ! bash sh python3 python uv run node npx timeout nice ionice stdbuf "
MASKERS=" tail head grep egrep fgrep rg sed awk cat wc tee sort uniq cut less more tr nl "

set -f   # a word like tests/*.sh must stay a word
GATE_SCRIPTS=()

# Sets CW (the stage's words) and CI (index of its command word; ${#CW[@]} when there is none).
command_words() {
  local x
  read -r -a CW <<< "$1"
  CI=0
  while [ "$CI" -lt "${#CW[@]}" ]; do
    x=${CW[CI]}
    # `env -u NAME` takes the next word as its argument; `bash -u` and
    # `python3 -u` take none, so only an `env` stage skips it.
    if [[ "$x" == -u ]] && [ "$CI" -gt 0 ] && [[ "${CW[CI-1]}" == env ]]; then
      CI=$((CI + 2)); continue
    fi
    if [[ "$x" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || [[ "$WRAPPERS" == *" $x "* ]] \
       || [[ "$x" == -* ]] || [[ "$x" =~ ^[0-9.]+[smhd]?$ ]]; then
      CI=$((CI + 1)); continue
    fi
    break
  done
}

# A stage running a `-c` script that holds a gate (its `__script<id>__` is in
# GATE_SCRIPTS) is a gate itself.
gate_word() {
  local found
  found=$(named_gate "$1")
  if [ -z "$found" ] && [[ "$1" =~ __script([0-9]+)__ ]]; then
    found=${GATE_SCRIPTS[${BASH_REMATCH[1]}]-}
  fi
  printf '%s' "$found"
}

named_gate() {
  local x w1 k
  command_words "$1"
  [ "$CI" -lt "${#CW[@]}" ] || return 0
  x=${CW[CI]##*/}; w1=${CW[CI+1]-}
  if [ "$x" = job-run ]; then
    # The job-wake mod inserts `--agent '<id>'` after `job-run` in a subagent's
    # call: its quoted id is gone from this view, and an unquoted one is skipped,
    # so `w1` is the subcommand either way.
    k=$((CI + 1))
    while :; do
      case "${CW[k]-}" in
        --agent=*) k=$((k + 1)) ;;
        --agent) k=$((k + 1)); [[ "${CW[k]-}" == -* ]] || k=$((k + 1)) ;;
        *) break ;;
      esac
    done
    w1=${CW[k]-}
  fi
  case "$x" in
    # `--status` prints its state on line 1 and exits 0 or 10, never with the job's
    # code (probe, 2026-12-20): a trailing command, `head` or `tail` hides nothing,
    # but `grep` or `cut` can drop that line. `--wait` exits with the job's code and
    # stays a gate.
    job-run)
      if [ "$w1" = --status ]; then printf '%s' "$STATUS_GATE"
      elif ! [[ "$w1" =~ ^(--help|-h|--can-cap|--memory-status|--stop|--list)$ ]]; then printf '%s' "$x"; fi ;;
    all.sh|run-narrowed.mjs|pr_settle.py|pre-report-gate.sh|fix-check.sh|pytest|vitest|jest|*.test.sh) printf '%s' "$x" ;;
    npm|pnpm|yarn) { [ "$w1" = test ] || { [ "$w1" = run ] && [[ "${CW[CI+2]-}" == test* ]]; }; } && printf '%s test' "$x" ;;
    cargo|go|pants) [ "$w1" = test ] && printf '%s test' "$x" ;;
    just|make)
      for ((k = CI + 1; k < ${#CW[@]}; k++)); do
        [[ "${CW[k]}" =~ ^(test|check|check-full)$ ]] && { printf '%s %s' "$x" "${CW[k]}"; break; }
      done ;;
  esac
  return 0
}

first_word() {
  command_words "$1"
  [ "$CI" -lt "${#CW[@]}" ] && printf '%s' "${CW[CI]##*/}"
  return 0
}

STATUS_GATE="job-run --status"
DENY_REASON=""
FIX_FORM="Keep the output short without touching the status: redirect the gate's output to a file (\`<gate> > out.log 2>&1; rc=\$?\`), read the status, then \`tail out.log\` in a later step or before \`exit \$rc\`."
deny_add() { DENY_REASON+="${DENY_REASON:+$'\n\n'}Masked exit status (#2628, #2135): $1"; }

# With FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 and a `BASH_ENV` script that sets `pipefail`, the call's
# own pipes pass. A `-c` script is not relaxed: `sh` reads no BASH_ENV.
bash_env_pipefail() {
  [ "${FLAG_MASKED_EXIT_TRUST_BASH_ENV:-}" = 1 ] && [ -n "${BASH_ENV:-}" ] \
    && grep -v '^[[:space:]]*#' "$BASH_ENV" 2>/dev/null | grep -q 'set -o pipefail'
}

# <shell> is set for a `-c` script: reading `$?` into a log there saves nothing,
# only `exit` hands the status on. <shell flags> holds `p` and `e` when the
# shell already has pipefail or errexit. Sets SAW_GATE.
analyse() {
  local text=$1 shell=$2 final_arg BARE EXPANDS
  local view line pending pipefail=0 errexit=0 reads_status=0 stmts=() seps=()
  local i j last stages gate gate_before g pipe_msg="" trail_msg="" chain_gate="" in_c=""
  SAW_GATE=0
  [[ "$3" == *p* ]] && pipefail=1
  [ -n "$shell" ] || ! bash_env_pipefail || pipefail=1
  [[ "$3" == *e* ]] && errexit=1
  quote_views "$(printf '%s\n' "$text" | strip_heredocs)"
  view=${BARE//$'\\\n'/ }
  view=${view//$'\n'/;}
  # A group's closing `; }` ends no statement, and a line ending in `|` continues
  # the pipe on the next line.
  view=$(printf '%s' "$view" | sed -E 's/;[[:space:]]*\}/ /g; s/\|[[:space:]]*;+[[:space:]]*/| /g' | tr '(){}`' '     ')
  view=${view//|&/|}
  view=${view//&&/$'\n'@AND$'\n'}
  view=${view//||/$'\n'@OR$'\n'}
  view=${view//;/$'\n'@SEMI$'\n'}

  pending=""
  while IFS= read -r line; do
    case "$line" in
      @AND|@OR) pending=$line ;;
      @SEMI) [ -n "$pending" ] || pending=@SEMI ;;
      *)
        [[ "$line" =~ [^[:space:]] ]] || continue
        [ "${#stmts[@]}" -gt 0 ] && seps+=("${pending:-@SEMI}")
        stmts+=("$line"); pending=""
        ;;
    esac
  done <<< "$view"
  [ "${#stmts[@]}" -gt 0 ] || return 0

  # EXPANDS has comments and single-quoted text dropped, so `# set -e` and
  # 'echo $?' switch nothing off.
  [[ "$EXPANDS" =~ (^|[[:space:];\&])set[[:space:]]+-[A-Za-z]*o[[:space:]]+pipefail ]] && pipefail=1
  [[ "$EXPANDS" == *PIPESTATUS* ]] && pipefail=1 reads_status=1
  [[ "$EXPANDS" =~ (^|[[:space:];\&])set[[:space:]]+(-[A-Za-z]*e|-o[[:space:]]+errexit) ]] && errexit=1
  [[ "$EXPANDS" == *'$?'* ]] && reads_status=1
  if [ -n "$shell" ]; then
    # A script hands a status on only through its closing `exit`: of a saved
    # variable, or of `$?` (bare `exit` too) straight after the gate.
    reads_status=0
    if [[ "$EXPANDS" =~ (^|[\;\&$'\n'])[[:space:]]*exit([[:space:]]+[^\;\&\|$'\n']*)?[[:space:]\;]*$ ]]; then
      final_arg=${BASH_REMATCH[2]//[[:space:]\"]/}
      if [[ "$final_arg" =~ ^\$\{?[A-Za-z_] ]]; then
        reads_status=1
      elif [[ -z "$final_arg" || "$final_arg" == '$?' ]] && [ "${#stmts[@]}" -ge 2 ] \
           && [ -n "$(gate_word "${stmts[${#stmts[@]}-2]##*|}")" ]; then
        reads_status=1
      fi
    fi
    in_c=" inside the \`$shell -c\` script"
  fi

  for i in "${!stmts[@]}"; do
    IFS='|' read -r -a stages <<< "${stmts[i]}"
    last=$(( ${#stages[@]} - 1 ))
    gate="" gate_before=""
    for j in "${!stages[@]}"; do
      g=$(gate_word "${stages[j]}")
      [ -n "$g" ] || continue
      gate=$g
      [ "$j" -lt "$last" ] && gate_before=$g
    done
    [ -n "$gate" ] && SAW_GATE=1
    [ -z "$gate" ] || [ "$gate" = "$STATUS_GATE" ] || chain_gate=$gate
    if [ -n "$gate_before" ] && [ "$pipefail" = 0 ] \
       && [[ "$MASKERS" == *" $(first_word "${stages[last]}") "* ]] \
       && ! { [ "$gate_before" = "$STATUS_GATE" ] && [[ " head tail " == *" $(first_word "${stages[last]}") "* ]]; }; then
      pipe_msg="\`$gate_before\` is piped into \`$(first_word "${stages[last]}")\`$in_c, which replaces the command's exit status with its own: the call reads success when the gate failed. Run it under \`set -o pipefail\` or read \`\${PIPESTATUS[0]}\`; the rest is in $TEACH_DOCS/SHELL-SAFETY.md § Reading a gate exit status."
    fi
    if [ "$i" -lt "${#seps[@]}" ]; then
      if [ "${seps[i]}" = @SEMI ]; then
        if [ -n "$chain_gate" ] && [ "$errexit" = 0 ] && [ "$reads_status" = 0 ]; then
          trail_msg="\`$chain_gate\` is followed by a trailing command (\`${stmts[i+1]## }\`)$in_c, and the call's exit status is that command's, not the gate's; see $TEACH_DOCS/SHELL-SAFETY.md § Reading a gate exit status."
        fi
        chain_gate=""
      fi
    fi
  done
  [ -n "$pipe_msg" ] && deny_add "$pipe_msg"
  [ -n "$trail_msg" ] && deny_add "$trail_msg"
  return 0
}

if [[ "$TEACH_COMMAND" =~ (all\.sh|run-narrowed|job-run|pr_settle|pre-report-gate|fix-check|pytest|\.test\.sh|test|check) ]] \
   && [[ "$TEACH_COMMAND" =~ (\||;|$'\n') ]]; then
  # The plain view drops quoted `-c` scripts, so a reader hands out each one, and
  # the command with a placeholder where it stood.
  records=()
  if [[ "$TEACH_COMMAND" =~ sh[[:space:]].*-[A-Za-z]*c[[:space:]] ]]; then
    mapfile -d '' -t records < <(printf '%s' "$TEACH_COMMAND" \
      | python3 "$teach_dir/block-footguns.py" --c-scripts 2>/dev/null || printf 'error\0')
    if [ "${#records[@]}" -eq 0 ] || [ "${records[${#records[@]}-1]}" = error ]; then
      teach_add "Flag hook error: could not read the \`bash -c\` script (block-footguns.py --c-scripts failed), so a masked exit status inside it is not flagged."
      records=()
    fi
  fi
  [ "${#records[@]}" -gt 0 ] || records=(- "" "" "$TEACH_COMMAND")
  # Records come inner script first, the command itself (id `-`) last.
  for ((n = 0; n + 3 < ${#records[@]}; n += 4)); do
    analyse "${records[n+3]}" "${records[n+2]}" "${records[n+1]}"
    [ "$SAW_GATE" = 1 ] && [[ "${records[n]}" =~ ^[0-9]+$ ]] \
      && GATE_SCRIPTS[records[n]]="${records[n+2]} -c"
  done
fi
if [ -n "$DENY_REASON" ]; then
  # A deny answer carries no additionalContext, so the hook's own errors ride in
  # the reason. It goes in on stdin, never as an argument: a trailing command
  # over the argument limit must still deny.
  DENY_REASON+=$'\n\n'"$FIX_FORM"${TEACH_CONTEXT:+$'\n\n'"$TEACH_CONTEXT"}
  printf '%s' "$DENY_REASON" | jq -Rs '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: .}}' && exit 0
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "A gate command whose exit status the call replaces (flag-masked-exit.sh; jq failed, so the detail is missing). Redirect the gate output to a file and read its status; see SHELL-SAFETY.md § Reading a gate exit status."}}'
  exit 0
fi
teach_emit
