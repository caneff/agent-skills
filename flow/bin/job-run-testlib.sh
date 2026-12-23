# shellcheck shell=bash
# Shared setup for job-run's suites (job-run*.test.sh): a redirected HOME under
# mktemp, so no real run directory is touched, and the helpers two suites or
# more use. The suites assert only on observable artifacts — the files a run
# leaves behind, the printed status line, and the exit status — never on the
# script's internals. Sourced, never run.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
job_run="$here/job-run"
tmp=$(mktemp -d)
# A case that fails can leave its server up: every run still alive under this
# suite's HOME is ended, its descendants with it, before the HOME goes.
kill_tree() { local k; for k in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$k"; done; kill -KILL "$1" 2>/dev/null; }
cleanup() {
  local f
  for f in "$tmp"/home/.cache/agent-jobs/*/serve; do
    [ -e "$f" ] && [ ! -e "${f%serve}exit" ] && kill_tree "$(cat "${f%serve}pid")"
  done
  rm -rf "$tmp"
}
trap cleanup EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
export HOME="$tmp/home"; mkdir -p "$HOME"
# Free memory is an input too: fixed here, so no case depends on how much this
# box has free. The admission cases write their own.
unset JOB_RUN_MEMORY JOB_RUN_TIMEOUT
printf 'MemAvailable:   %s kB\n' $((64 * 1024 * 1024)) > "$tmp/meminfo-roomy"
export JOB_RUN_MEMINFO="$tmp/meminfo-roomy"
jobs_dir="$HOME/.cache/agent-jobs"
# A launch stops the empty slices of dead wrappers across this user's systemd. A
# suite's runs see only its own: those a run here recorded, and those a case
# names after the suite's pid.
mkdir -p "$tmp/bin"
cat > "$tmp/bin/systemctl" <<SHIM
#!/bin/bash
case "\$*" in
  *list-units*) $(type -P systemctl) "\$@" | while read -r u rest; do
    { [[ \$u == *_$$.slice ]] || grep -qsxF -- "\$u" "$jobs_dir"/*/slice; } && echo "\$u \$rest"
  done ;;
  *) exec $(type -P systemctl) "\$@" ;;
esac
SHIM
chmod +x "$tmp/bin/systemctl"
export PATH="$tmp/bin:$PATH"
fails=0
ok() { echo "PASS $1"; }
no() { echo "FAIL $1"; [ $# -gt 1 ] && printf '  %s\n' "$2"; fails=1; }

# The admission suites fake free memory, in MiB, through their own meminfo file.
mem() { printf 'MemAvailable:   %s kB\n' "$(($1 * 1024))" > "$tmp/meminfo"; }
# Free memory and load are faked so a busy real box never holds a test's launch.
echo "0.10 0.10 0.10 1/100 1" > "$tmp/loadavg"
export JOB_RUN_LOADAVG="$tmp/loadavg"
admit() { JOB_RUN_MEMINFO="$tmp/meminfo" "$job_run" "$@" 2>&1; }

# A suite ends in one summary and one exit. A second pair partway down ends the
# run before the cases after it (#1987), and the suite still prints ALL PASS.
[ "$(grep -c '^exit "\$fails"$' "${BASH_SOURCE[1]}")" = 1 ] \
  && ok "the suite has one exit, at its end" \
  || no "the suite has one exit, at its end" "an exit \"\$fails\" partway down skips the cases after it"

# Both drive a real background job-run and signal the wrapper itself.
# job-run creates progress before it traps signals or starts the job, so a
# signal sent on the file alone can land in the setup of a loaded box and the
# job never runs. The job's own first line is what says it is up.
await_started() { # await_started <name> — up to ~15s for the job's `started`
  local i; for i in $(seq 1 300); do grep -qs ' started$' "$jobs_dir/$1/progress" && return 0; sleep 0.05; done; return 1
}
start_bg() { # start_bg <name> ; echoes the job-run pid once its job is up
  "$job_run" --name "$1" -- sh -c 'echo started; sleep 5' >/dev/null 2>&1 &
  echo $!
  await_started "$1"
}
# Every process a suite's runs started carries the suite's HOME, so one still
# alive at the end of the suite was left behind (#2930).
no_leftovers() {
  local e p left=""
  sleep 0.5
  for e in $(grep -lzxF "HOME=$HOME" /proc/[0-9]*/environ 2>/dev/null); do
    p=${e#/proc/}; p=${p%/environ}
    kill -0 "$p" 2>/dev/null && left+="$p $(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null); "
  done
  [ -z "$left" ] && ok "the suite leaves no process running" \
    || no "the suite leaves no process running" "$left"
}
await() { # await <file> — up to ~3s for a file to appear
  local i; for i in $(seq 1 60); do [ -e "$1" ] && return 0; sleep 0.05; done; return 1
}

# SIGKILL a wrapper, then what it had started: a SIGKILLed wrapper cannot end
# its job or its watchdog, and once it is dead they are no longer found under
# its pid, so they are listed first (#2930).
kill9_run() { # kill9_run <job-run pid>
  local k kids
  kids=$(pgrep -P "$1")
  kill -9 "$1" 2>/dev/null; wait "$1" 2>/dev/null
  for k in $kids; do kill_tree "$k"; done
}
refuse() { # refuse <expected message part> <args...>
  local want="$1" out rc; shift
  out=$(timeout 5 "$job_run" "$@" 2>&1); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"$want"* ]] \
    && ok "'$*' is refused: $want" \
    || no "'$*' is refused: $want" "rc=$rc out=$out"
}
