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
# The same two shapes inside the quoted script of `bash -c` / `sh -c`, which
# `block-footguns.py --c-scripts` reads out, are flagged too (#2362).
# It denies the call (#2628): the answer is a `permissionDecision: deny` whose
# reason names the shape and the form that works (the "Reading a gate exit status"
# section of flow/claude/SHELL-SAFETY.md holds it), on every call, never once per
# session (the slip recurs within a session). Allowed, and silent: a pipe in a
# call that sets `pipefail`, a call that reads `PIPESTATUS`, a trailing command
# after `set -e` or after the status is saved, and any command that is not a
# gate. Its own failures (a missing lib, an unreadable `-c` script) stay
# additionalContext: they do not block. Shared mechanics: teach-lib.sh (its
# command scan and its failure messages).

# shellcheck source=teach-lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/teach-lib.sh" 2>/dev/null || {
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Flag hook error: teach-lib.sh is missing beside flag-masked-exit.sh, so it cannot flag a masked exit status."}}'
  exit 0
}

# Words that only introduce or wrap a command, skipped to find the command.
WRAPPERS=" env time sudo nohup exec command if then else elif do while until ! bash sh python3 python uv run node npx timeout nice ionice stdbuf "
# Last pipe stages that replace the status with their own.
MASKERS=" tail head grep egrep fgrep rg sed awk cat wc tee sort uniq cut less more tr nl "

set -f   # a word like tests/*.sh must stay a word
GATE_SCRIPTS=()   # script id -> "<shell> -c", for the scripts holding a gate

# command_words <stage>: split the stage into CW and set CI to the index of its
# command word, past assignments, wrappers, their flags and numeric arguments
# (`timeout 5`, `nice -n 10`). CI == ${#CW[@]} when the stage has no command.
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

# gate_word <stage>: print the gate command word of a stage, or nothing. A
# stage running a `-c` script that holds a gate (its `__script<id>__` is in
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
    # call (#3091): its quoted id is gone from this view, and an unquoted one
    # is skipped, so `w1` is the subcommand either way.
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
    # `job-run`'s own reads print state and exit 0. `--status` prints its state
    # on line 1 (`finished <name> rc=<n> ...`, `alive <name> pid=...`) and exits
    # 0 or 10, never with the job's code (probe, 2026-12-20): a trailing command
    # or a `head`/`tail` after it hides nothing, so it is a gate only for the
    # other maskers (`grep`, `cut` can drop that line). `--wait` exits with the
    # job's code and stays a gate.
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

# first_word <stage>: the stage's command word, basename only.
first_word() {
  command_words "$1"
  [ "$CI" -lt "${#CW[@]}" ] && printf '%s' "${CW[CI]##*/}"
  return 0
}

STATUS_GATE="job-run --status"  # a gate for a `grep`, not for a trailing command, `head` or `tail`
DENY_REASON=""
FIX_FORM="Keep the output short without touching the status: redirect the gate's output to a file (\`<gate> > out.log 2>&1; rc=\$?\`), read the status, then \`tail out.log\` in a later step or before \`exit \$rc\`."
deny_add() { DENY_REASON+="${DENY_REASON:+$'\n\n'}Masked exit status (#2628, #2135): $1"; }

# C1 (#3091, #3120), on when settings.json `env` sets FLAG_MASKED_EXIT_TRUST_BASH_ENV=1:
# when the `BASH_ENV` script sets `pipefail`, the call's own pipes pass. A `-c` script is
# not relaxed (`sh` reads no BASH_ENV). The policy is in flow/claude/SHELL-SAFETY.md § Reading
# a gate exit status.
bash_env_pipefail() {
  [ "${FLAG_MASKED_EXIT_TRUST_BASH_ENV:-}" = 1 ] && [ -n "${BASH_ENV:-}" ] \
    && grep -v '^[[:space:]]*#' "$BASH_ENV" 2>/dev/null | grep -q 'set -o pipefail'
}

# analyse <command> <shell> <shell flags>: flag a masked gate in one shell text.
# <shell> is set for a `-c` script: reading `$?` into a log there saves nothing,
# only `exit` hands the status on. <shell flags> holds `p` and
# `e` when the shell running the text already has pipefail or errexit. Sets
# SAW_GATE.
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

  # What switches a flag off must be a command the call runs: EXPANDS has the
  # comments and single-quoted text dropped, so `# set -e` and 'echo $?' count
  # for nothing.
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
    # A `;` ends the chain a gate sat in: what follows it decides the call's status.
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

# Cheap word gate before the scan.
if [[ "$TEACH_COMMAND" =~ (all\.sh|run-narrowed|job-run|pr_settle|pre-report-gate|fix-check|pytest|\.test\.sh|test|check) ]] \
   && [[ "$TEACH_COMMAND" =~ (\||;|$'\n') ]]; then
  # The quoted `-c` scripts (#2362): the plain view drops them, so a reader
  # hands out each one, and the command with a placeholder where it stood.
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
  # Context the hook gathered (its own errors) rides in the reason: a deny
  # answer carries no additionalContext. The reason goes in on stdin, never as
  # an argument: a trailing command over the argument limit must still deny.
  DENY_REASON+=$'\n\n'"$FIX_FORM"${TEACH_CONTEXT:+$'\n\n'"$TEACH_CONTEXT"}
  printf '%s' "$DENY_REASON" | jq -Rs '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: .}}' && exit 0
  # jq failed: a deny that says nothing of its reason is still a deny.
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "A gate command whose exit status the call replaces (flag-masked-exit.sh; jq failed, so the detail is missing). Redirect the gate output to a file and read its status; see SHELL-SAFETY.md § Reading a gate exit status."}}'
  exit 0
fi
teach_emit
