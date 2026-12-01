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
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Flag hook error: teach-lib.sh is missing beside flag-masked-exit.sh, so it cannot flag a masked exit status."}}'
  exit 0
}

# Words that only introduce or wrap a command, skipped to find the command.
WRAPPERS=" env time sudo nohup exec command if then else elif do while until ! bash sh python3 python uv run node npx timeout nice ionice "
# Last pipe stages that replace the status with their own.
MASKERS=" tail head grep egrep fgrep rg sed awk cat wc tee sort uniq cut less more tr nl "

set -f   # a word like tests/*.sh must stay a word

# command_words <stage>: split the stage into CW and set CI to the index of its
# command word, past assignments, wrappers, their flags and numeric arguments
# (`timeout 5`, `nice -n 10`). CI == ${#CW[@]} when the stage has no command.
command_words() {
  local x
  read -r -a CW <<< "$1"
  CI=0
  while [ "$CI" -lt "${#CW[@]}" ]; do
    x=${CW[CI]}
    if [[ "$x" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || [[ "$WRAPPERS" == *" $x "* ]] \
       || [[ "$x" == -* ]] || [[ "$x" =~ ^[0-9.]+[smhd]?$ ]]; then
      CI=$((CI + 1)); continue
    fi
    break
  done
}

# gate_word <stage>: print the gate command word of a stage, or nothing.
gate_word() {
  local x w1 k
  command_words "$1"
  [ "$CI" -lt "${#CW[@]}" ] || return 0
  x=${CW[CI]##*/}; w1=${CW[CI+1]-}
  case "$x" in
    all.sh|job-run|pr_settle.py|pre-report-gate.sh|fix-check.sh|pytest|vitest|jest|*.test.sh) printf '%s' "$x" ;;
    npm|pnpm|yarn) { [ "$w1" = test ] || { [ "$w1" = run ] && [[ "${CW[CI+2]-}" == test* ]]; }; } && printf '%s test' "$x" ;;
    cargo|go|pants) [ "$w1" = test ] && printf '%s test' "$x" ;;
    just|make)
      for ((k = CI + 1; k < ${#CW[@]}; k++)); do
        [[ "${CW[k]}" =~ ^(test|check|check-full)$ ]] && { printf '%s %s' "$x" "${CW[k]}"; break; }
      done ;;
  esac
  return 0
}

# first_word <stage>: the stage's command word, basename only.
first_word() {
  command_words "$1"
  [ "$CI" -lt "${#CW[@]}" ] && printf '%s' "${CW[CI]##*/}"
  return 0
}

# Cheap word gate before the scan.
if [[ "$TEACH_COMMAND" =~ (all\.sh|job-run|pr_settle|pre-report-gate|fix-check|pytest|\.test\.sh|test|check) ]] \
   && [[ "$TEACH_COMMAND" =~ (\||;|$'\n') ]]; then
  teach_parse
  view=${BARE//$'\\\n'/ }
  view=${view//$'\n'/;}
  # A group's closing `; }` ends no statement, and a line ending in `|` continues
  # the pipe on the next line.
  view=$(printf '%s' "$view" | sed -E 's/;[[:space:]]*\}/ /g; s/\|[[:space:]]*;+[[:space:]]*/| /g' | tr '(){}`' '     ')
  view=${view//|&/|}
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

  # What switches a flag off must be a command the call runs: EXPANDS has the
  # comments and single-quoted text dropped, so `# set -e` and 'echo $?' count
  # for nothing.
  pipefail=0; errexit=0; reads_status=0
  [[ "$EXPANDS" =~ (^|[[:space:];\&])set[[:space:]]+-[A-Za-z]*o[[:space:]]+pipefail ]] && pipefail=1
  [[ "$EXPANDS" == *PIPESTATUS* ]] && pipefail=1 reads_status=1
  [[ "$EXPANDS" =~ (^|[[:space:];\&])set[[:space:]]+(-[A-Za-z]*e|-o[[:space:]]+errexit) ]] && errexit=1
  [[ "$EXPANDS" == *'$?'* ]] && reads_status=1

  pipe_msg="" trail_msg="" chain_gate=""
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
    [ -n "$gate" ] && chain_gate=$gate
    if [ -n "$gate_before" ] && [ "$pipefail" = 0 ] \
       && [[ "$MASKERS" == *" $(first_word "${stages[last]}") "* ]]; then
      pipe_msg="\`$gate_before\` is piped into \`$(first_word "${stages[last]}")\`, which replaces the command's exit status with its own: the call reads success when the gate failed. Run it under \`set -o pipefail\` or read \`\${PIPESTATUS[0]}\`; the rest is in $TEACH_DOCS/SHELL-SAFETY.md § Reading a gate's exit status."
    fi
    # A `;` ends the chain a gate sat in: what follows it decides the call's status.
    if [ "$i" -lt "${#seps[@]}" ]; then
      if [ "${seps[i]}" = @SEMI ]; then
        if [ -n "$chain_gate" ] && [ "$errexit" = 0 ] && [ "$reads_status" = 0 ]; then
          trail_msg="\`$chain_gate\` is followed by a trailing command (\`${stmts[i+1]## }\`), and the call's exit status is that command's, not the gate's; see $TEACH_DOCS/SHELL-SAFETY.md § Reading a gate's exit status."
        fi
        chain_gate=""
      fi
    fi
  done
  [ -n "$pipe_msg" ] && teach_add "Exit-status flag (#2135): $pipe_msg"
  [ -n "$trail_msg" ] && teach_add "Exit-status flag (#2135): $trail_msg"
fi
teach_emit
