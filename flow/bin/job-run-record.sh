# shellcheck shell=bash
# job-run's record of a run: the progress copy and the exit file. Sourced by job-run, never run.

# Tee, not capture: every line goes on to the caller unchanged — a wrapped job
# has to look exactly like the unwrapped one to whatever reads its output — and a
# timestamped copy goes to progress. Past the cap the copy stops and the
# pass-through does not; a `head -c` here would SIGPIPE the job it is supposed to
# be recording, so the cap is counted rather than enforced by a closed pipe.
tee_through() {
  # bash's own printf for the timestamp, not a `date` fork per line: forking
  # capped the tee at roughly a thousand lines a second, slow enough that a
  # chatty job outran the drain below and silently lost its tail.
  export TZ=UTC
  local written=0 capped=0 line
  while IFS= read -r line || [ -n "$line" ]; do
    printf '%s\n' "$line"
    [ "$capped" = 1 ] && continue
    written=$((written + ${#line} + 21))
    if [ "$written" -gt "$PROGRESS_CAP" ]; then
      printf '%(%Y-%m-%dT%H:%M:%SZ)T [job-run] progress capped at %s bytes; further output dropped\n' \
        -1 "$PROGRESS_CAP" >> "$JOB_PROGRESS"
      capped=1
      continue
    fi
    printf '%(%Y-%m-%dT%H:%M:%SZ)T %s\n' -1 "$line" >> "$JOB_PROGRESS"
  done
}

record() {
  [ "$recorded" = 1 ] && return
  recorded=1
  # The cause comes from what the job returned, never from what the wrapper was
  # asked to do: a job that ran to completion while a TERM was on its way is a
  # job that exited. rc above 128 is a death by signal, named rather than left
  # as arithmetic for the reader.
  local cause=exit signame
  if [ -e "$dir/stop" ]; then
    cause=stopped
  elif [ "$timed_out" = 1 ]; then
    cause=timeout
  elif [ "$over_memory" = 1 ] && [ "$rc" != 0 ]; then
    cause=memory
  elif [ "$rc" -gt 128 ] 2>/dev/null; then
    signame=$(kill -l $((rc - 128)) 2>/dev/null) && [ -n "$signame" ] && cause="$signame"
  fi
  # A pipeline named only when its saved PIPESTATUS explains this rc: more than
  # one stage, the rightmost failing stage is not the last, and its code is rc.
  # An rc of 141 is a SIGPIPE stop, not a failure: a reader closed its pipe early
  # (`yes | head -1`), though `exit 141` or `kill -PIPE` reads the same.
  local codes=() k note=""
  [ -r "$JOB_PIPESTATUS" ] && read -r -a codes < "$JOB_PIPESTATUS"
  if [ "${#codes[@]}" -gt 1 ] && [ "$rc" != 0 ]; then
    for ((k = ${#codes[@]} - 1; k >= 0; k--)); do
      [ "${codes[k]}" != 0 ] || continue
      if [ "${codes[k]}" = "$rc" ] && [ "$k" -lt $((${#codes[@]} - 1)) ]; then
        if [ "$rc" = 141 ]; then
          note="pipeline stage $((k + 1)) of ${#codes[@]} stopped by SIGPIPE (PIPESTATUS=${codes[*]})"
        else
          note="pipeline stage $((k + 1)) of ${#codes[@]} failed (PIPESTATUS=${codes[*]})"
        fi
      fi
      break
    done
  fi
  [ -z "$note" ] && [ "$rc" = 141 ] && note="stopped by SIGPIPE (rc 141)"
  if [ "$over_memory" = 1 ]; then
    if [ "$rc" = 0 ]; then
      note="a process in it went over the $memory memory cap and was killed; the job still exited 0"
    else
      note="went over its $memory memory cap and was killed; raise it with --memory"
    fi
  elif [ "$unasked" = 1 ] && [ "$rc" != 0 ]; then
    note="${note:+$note; }could not ask systemd whether the memory cap killed it"
  fi
  [ -n "$note" ] && printf '%s [job-run] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$note" >> "$JOB_PROGRESS"
  printf 'rc=%s\ncause=%s\nended=%s\n' "$rc" "$cause" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$dir/exit"
  [ -n "$note" ] && printf 'note=%s\n' "$note" >> "$dir/exit"
}
