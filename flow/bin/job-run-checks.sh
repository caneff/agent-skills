# shellcheck shell=bash
# job-run's reading of the command: what it refuses, and how it hardens
# `bash -c`. Sourced by job-run, never run.

cmd_index() { # cmd_index <command> [args...] ; sets CMD_I, the index of the command proper
  local a=("$@") i=0 n=$#
  while [ "$i" -lt "$n" ]; do
    case "${a[i]##*/}" in
      env)
        i=$((i + 1))
        while [ "$i" -lt "$n" ]; do
          case "${a[i]}" in
            -u|-C|-S|--unset|--chdir) i=$((i + 2)) ;;
            -*|[A-Za-z_]*=*) i=$((i + 1)) ;;
            *) break ;;
          esac
        done ;;
      nohup|time|command|exec) i=$((i + 1)) ;;
      nice)
        i=$((i + 1))
        while [[ ${a[i]-} == -* ]]; do
          if [ "${a[i]}" = -n ]; then i=$((i + 2)); else i=$((i + 1)); fi
        done ;;
      timeout)
        i=$((i + 1))
        while [[ ${a[i]-} == -* ]]; do
          case "${a[i]}" in -k|-s|--kill-after|--signal) i=$((i + 2)) ;; *) i=$((i + 1)) ;; esac
        done
        i=$((i + 1)) ;;
      *) break ;;
    esac
  done
  CMD_I=$i
}

# The one reader of `<shell> [flags] -c [options] <script>`, behind the prefixes
# cmd_index skips: refuse_script judges the script it finds and harden rewrites
# it, so the two cannot disagree on what a command is (#1703). Sets SHELL_I and
# SCRIPT_I; SCRIPT_I is -1 for any other shape (a script file, a non-shell
# program). `-o <option>` before -c and options after -c (`-c -- 'x'`) are read.
locate_script() { # locate_script <command> [args...]
  local a=("$@") n=$# j
  SHELL_I=-1 SCRIPT_I=-1
  cmd_index "$@"
  [ "$CMD_I" -lt "$n" ] || return 0
  case "${a[CMD_I]##*/}" in sh|bash|dash|zsh|ksh) ;; *) return 0 ;; esac
  SHELL_I=$CMD_I
  j=$((CMD_I + 1))
  while [ "$j" -lt "$n" ]; do
    case "${a[j]}" in
      -o|+o|-O|+O) j=$((j + 2)) ;;
      -c|-[a-zA-Z]*c) break ;;
      -*) j=$((j + 1)) ;;
      *) return 0 ;;
    esac
  done
  [ "$j" -lt "$n" ] || return 0
  j=$((j + 1))
  while [ "$j" -lt "$n" ] && [[ ${a[j]} == -* ]]; do j=$((j + 1)); done
  [ "$j" -lt "$n" ] && SCRIPT_I=$j
  return 0
}

# The one place a shell script is judged (#1901, #1705). Two refusals: a poll
# loop (exit 2, so the wrap hook can tell a denial from a pass-through) and a
# trailing & (exit 1). The poll loop is judged first, so a loop ending in & is
# denied and never passed through to run unwrapped.
refuse_script() { # refuse_script <command> [args...]
  locate_script "$@"
  [ "$SCRIPT_I" -ge 0 ] || return 0
  local a=("$@") script
  script="${a[SCRIPT_I]}"
  script="${script%"${script##*[![:space:]]}"}"
  [ -n "$script" ] || return 0
  refuse_poll_loop "$script"
  case "$script" in
    *'&&') ;;
    *'&') die "the script ends in a trailing &: job-run waits on its direct child, which returns at once, so the wake fires before the work ends. Drop the & (running job-run itself in the background is what backgrounds it)" ;;
  esac
}

# A poll loop in a job is the spin the no-poll rule bans, with the wrapper
# hiding it from the session (#1705). Read: an `until`/`while` loop that sleeps
# in its condition or its body, a `for` loop that both sleeps and `break`s (a
# poll that gives up after N tries; a `for` that only paces itself is not one),
# or a `sleep` chained straight into `gh run watch`. A `while read` loop pacing
# itself is not a condition poll. The text after the script's last `done` is
# outside every loop. It is a text match, so a quoted mention of the same shape
# is refused too; the cure is the same (use the tool, or reword).
refuse_poll_loop() { # refuse_poll_loop <script>
  local s="$1" msg nl=$'\n' lead='(^|[^[:alnum:]_.-])'
  local loop="$lead(until|while)[[:space:]]+(![[:space:]]*)?sleep[[:space:]]|$lead(until|while)[[:space:]].*[;$nl][[:space:]]*do[[:space:]].*sleep[[:space:]]"
  local forloop="${lead}for[[:space:]].*[;$nl][[:space:]]*do[[:space:]].*(sleep[[:space:]].*break|break.*sleep[[:space:]])"
  local watch='(^|[;&|({[:space:]])sleep[[:space:]]+[^[:space:];&|]+[[:space:]]*(&&|;)[[:space:]]*gh[[:space:]]+run[[:space:]]+watch'
  s=$(printf '%s' "$s" | sed -E 's/(^|[^[:alnum:]_.-])while[[:space:]]+(IFS=[^[:space:]]*[[:space:]]+)?read[[:space:]]/\1for /g')
  local body=${s%done*}
  if [[ $body =~ $loop || $body =~ $forloop || $s =~ $watch ]]; then
    msg="this script polls (a loop that sleeps, or a sleep before a watch): wrapping it in a job hides the spin, it does not remove it. Wait on the thing itself: python3 ~/.agents/skills/implement/pr_settle.py <pr> --repo <owner/name> for a PR's checks, gh run watch <run-id> for a run, job-run --wait <name> for another job, job-run --name wait-<agent> -- python3 ~/.agents/skills/implement/agy_wait.py <agent> --worktree <path> for an agy pane"
    [ "$check_only" = 1 ] && { echo "job-run: $msg" >&2; exit 2; }
    die "$msg"
  fi
}

# `bash -c <script>` gets pipefail and an ERR trap that saves the failing
# pipeline's PIPESTATUS (#1703). The command is read by locate_script, the same
# reader refuse_script uses. Any other shape (sh, a script file) runs as given.
harden() { # harden <command> [args...] ; sets HARD
  locate_script "$@"
  local a=("$@")
  [ "$SCRIPT_I" -ge 0 ] && [ "${a[SHELL_I]##*/}" = bash ] || return 0
  # The path is written into the trap, not read from the environment, so a job
  # run under `env -i` still reports. The name is checked, HOME is the user's.
  local trap_line
  trap_line="trap 'printf \"%s\" \"\${PIPESTATUS[*]}\" > $(printf '%q' "$dir/pipestatus")' ERR; "
  a[SCRIPT_I]="$trap_line${a[SCRIPT_I]}"
  HARD=("${a[@]:0:SHELL_I+1}" -o pipefail "${a[@]:SHELL_I+1}")
}
