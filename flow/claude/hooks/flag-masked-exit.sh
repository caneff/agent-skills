#!/bin/bash
# Flag hook (PreToolUse, Bash): a gate command (a seam, `job-run`,
# `pr_settle.py`, `pre-report-gate.sh`, `fix-check.sh`, a test runner) whose
# exit status the same call then replaces reads green when it was red (#2135,
# #1703). Two shapes replace it, both from the outer shell where `job-run`'s
# own `pipefail` does not reach:
#   - a pipe into tail, head, grep, tee ...: the pipe's status is the last
#     stage's;
#   - a trailing command (`; uptime`, or the next line): the call's status is
#     the last command's.
# It answers with additionalContext on every call, never once per session
# (the slip recurs within a session), and never blocks. Shared mechanics:
# teach-lib.sh (its command scan and its failure messages).

# shellcheck source=teach-lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/teach-lib.sh" 2>/dev/null || {
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Flag hook error: teach-lib.sh is missing beside flag-masked-exit.sh, so it cannot read a command."}}'
  exit 0
}

# Words that only introduce or wrap a command, skipped to find the command.
WRAPPERS=" env time sudo nohup exec command if then else elif do while until ! bash sh python3 python uv run node npx timeout nice ionice "
# Last pipe stages that replace the status with their own.
MASKERS=" tail head grep egrep fgrep rg sed awk cat wc tee sort uniq cut less more tr nl "

set -f   # a word like tests/*.sh must stay a word

# gate_word <stage>: print the gate command word of a stage, or nothing.
gate_word() {
  local -a w
  local i=0 n x
  read -r -a w <<< "$1"
  n=${#w[@]}
  while [ "$i" -lt "$n" ]; do
    x=${w[i]}
    if [[ "$x" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || [[ "$WRAPPERS" == *" $x "* ]] || [[ "$x" == -* ]]; then
      [ "$x" = timeout ] && [[ "${w[i+1]-}" =~ ^[0-9.]+[smhd]?$ ]] && i=$((i + 1))
      i=$((i + 1)); continue
    fi
    break
  done
  [ "$i" -lt "$n" ] || return 0
  x=${w[i]##*/}
  case "$x" in
    all.sh|job-run|pr_settle.py|pre-report-gate.sh|fix-check.sh|pytest|*.test.sh) printf '%s' "$x" ;;
    npm|pnpm|yarn) { [ "${w[i+1]-}" = test ] || { [ "${w[i+1]-}" = run ] && [[ "${w[i+2]-}" == test* ]]; }; } && printf '%s test' "$x" ;;
    cargo|go|pants) [ "${w[i+1]-}" = test ] && printf '%s test' "$x" ;;
    just|make) [[ "${w[i+1]-}" =~ ^(test|check|check-full)$ ]] && printf '%s %s' "$x" "${w[i+1]}" ;;
  esac
  return 0
}

# first_word <stage>: the stage's command word after the wrappers.
first_word() {
  local -a w
  local i=0 x
  read -r -a w <<< "$1"
  while [ "$i" -lt "${#w[@]}" ]; do
    x=${w[i]}
    if [[ "$x" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || [[ "$WRAPPERS" == *" $x "* ]] || [[ "$x" == -* ]]; then
      i=$((i + 1)); continue
    fi
    printf '%s' "${x##*/}"; return 0
  done
}

# Cheap word gate before the scan.
if [[ "$TEACH_COMMAND" =~ (all\.sh|job-run|pr_settle|pre-report-gate|fix-check|pytest|\.test\.sh|test|check) ]] \
   && [[ "$TEACH_COMMAND" =~ (\||;|$'\n') ]]; then
  teach_parse
  view=${BARE//$'\\\n'/ }
  view=${view//$'\n'/;}
  view=${view//[(){}\`]/ }
  view=${view//&&/$'\n'@AND$'\n'}
  view=${view//||/$'\n'@OR$'\n'}
  view=${view//;/$'\n'@SEMI$'\n'}

  stmts=() seps=()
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

  pipefail=0; errexit=0; reads_status=0
  [[ "$BARE" == *pipefail* ]] && pipefail=1
  [[ "$TEACH_COMMAND" == *PIPESTATUS* ]] && pipefail=1
  [[ "$BARE" =~ (^|[[:space:];\&])set[[:space:]]+(-[A-Za-z]*e|-o[[:space:]]+errexit) ]] && errexit=1
  [[ "$TEACH_COMMAND" == *'$?'* ]] && reads_status=1

  pipe_msg="" trail_msg=""
  for i in "${!stmts[@]}"; do
    IFS='|' read -r -a stages <<< "${stmts[i]}"
    last=$(( ${#stages[@]} - 1 ))
    gate="" gate_in_last=0
    for j in "${!stages[@]}"; do
      g=$(gate_word "${stages[j]}")
      [ -n "$g" ] || continue
      gate=$g
      if [ "$j" -lt "$last" ]; then gate_before=$g; else gate_in_last=1; fi
    done
    [ -n "$gate" ] || continue
    if [ "$last" -gt 0 ] && [ "$pipefail" = 0 ] && [ "$gate_in_last" = 0 ] \
       && [[ "$MASKERS" == *" $(first_word "${stages[last]}") "* ]]; then
      pipe_msg="\`$gate_before\` is piped into \`$(first_word "${stages[last]}")\`, which replaces the command's exit status with its own: the call reads success when the gate failed. Run it under \`set -o pipefail\`, read \`\${PIPESTATUS[0]}\`, or send the output to a file and read it and the exit status apart."
    fi
    if [ "$errexit" = 0 ] && [ "$reads_status" = 0 ] && [ "$i" -lt "${#seps[@]}" ] && [ "${seps[i]}" = @SEMI ]; then
      trail_msg="\`$gate\` is followed by a trailing command (\`${stmts[i+1]## }\`), and the call's exit status is that command's, not the gate's. Chain it with \`&&\`, or capture the gate's status (\`rc=\$?\`) first and exit with it."
    fi
  done
  [ -n "$pipe_msg" ] && teach_add "Exit-status flag (#2135): $pipe_msg"
  [ -n "$trail_msg" ] && teach_add "Exit-status flag (#2135): $trail_msg"
fi
teach_emit
