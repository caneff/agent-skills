# shellcheck shell=bash
# Sourced by witness-check.sh: the mapping from a covering command's run to its outcome.
#
# witness_outcome <id> <out> <reached> <status> <timed_out> <limit> <nm_missing> <cap_end> <cap>
# prints the outcome word (`red`, `red (timeout)`, `red (oom)`, `green`, `unknown` or
# `unknown (no memory)`) on stdout and its report, the lines a reviewer reads, on fd 3, which
# the caller opens. <cap_end> is how job-run's memory cap <cap> ended the run (#2904): empty when
# it did not, `oom` when the cap killed the suite, `no-memory` when the wait for memory to admit
# it ran out, `not-started` when job-run refused it for another reason (its message is in
# <out>), `unattributed` when the suite was killed and job-run could not ask whether the cap did it.
#
# A mutation's own output, head AND tail, every line tagged with the id that produced it: pytest
# puts the assertion text at the end, so the head alone cuts out exactly what you are reading for.
show() { # <id> <out>
  local id="$1" out="$2" n
  n=$(wc -l <"$out" 2>/dev/null || echo 0)
  if [ "$n" -le 50 ]; then cat "$out"
  else head -25 "$out"
       printf '... %s lines omitted from the middle ...\n' "$(( n - 50 ))"
       tail -25 "$out"
  fi 2>/dev/null | awk -v p="  $id| " '{print p $0}'
}
witness_outcome() {
  local id="$1" out="$2" reached="$3" status="$4" timed_out="$5" limit="$6" nm_missing="$7" cap_end="$8" cap="$9"
  local outcome
  {
  outcome=unknown
  if [ "$reached" -eq 0 ]; then
    printf '%s: unknown — it never reached its covering command, whatever it exited with\n' "$id"
    show "$id" "$out"   # what it said on the way: a patch that did not apply, a replacement that did not land
  elif [ "$cap_end" = no-memory ]; then
    printf '%s: unknown (no memory) — job-run waited for room for its %s cap and did not get it, so the suite never ran; run it again when the box has room\n' "$id" "$cap"
    show "$id" "$out"; outcome="unknown (no memory)"
  elif [ "$cap_end" = not-started ]; then
    printf '%s: unknown — job-run did not start the suite; its message follows\n' "$id"
    show "$id" "$out"
  elif [ "$cap_end" = unattributed ]; then
    printf '%s: unknown — the suite was killed and job-run could not ask systemd whether its %s memory cap did it, so the kill is not read as the tests noticing\n' "$id" "$cap"
    show "$id" "$out"
  elif [ "$cap_end" = oom ]; then
    printf '%s: red (oom) — killed at its %s memory cap, which the unmutated suite stays under, so the tests noticed; its output so far follows\n' "$id" "$cap"
    show "$id" "$out"; outcome="red (oom)"
  elif [ "$timed_out" -eq 1 ]; then
    printf '%s: red (timeout) — still running at the %s s limit and killed, so the tests noticed; its output so far follows\n' "$id" "$limit"
    show "$id" "$out"; outcome="red (timeout)"
  else
    # 126 and 127 are the kernel answering directly: the command was not executable, or was not
    # found, so it never started. Where a real answer exists, take it instead of inferring.
    case "$status" in
      126|127) printf '%s: unknown — its covering command never executed (not found, or not executable)\n' "$id"; show "$id" "$out" ;;
      0) printf '%s: HOLLOW — the assertion still passed with its constraint stripped\n' "$id"; outcome=green ;;
      141) printf '%s: unknown — SIGPIPE: a pipe reader closed early, so the exit status is not the test'"'"'s; write the output to a file\n' "$id"; show "$id" "$out" ;;
      [1-9]*)
        if [ "$nm_missing" -eq 1 ] && grep -Eq 'ERR_MODULE_NOT_FOUND|Cannot find (module|package)' "$out"; then
          printf '%s: unknown — the module failed to load and no node_modules exists to link; not a red\n' "$id"; show "$id" "$out"
        # A Python load failure is `unknown` too (#2325), with or without
        # `node_modules`: the run failed, a line of its output starts with
        # `ModuleNotFoundError` or `ImportError` (after pytest's `E`, if any), and no
        # line shows an assertion that fired (`FAIL:`, `AssertionError`, pytest's
        # `E assert`). With one, it stays `red`: the traceback may be a child's.
        # `ledger_fields.py`'s `_LOAD_FAILURE_RE` is wider on purpose: it only declines
        # to name a failing test, while this changes the outcome.
        elif grep -Eq '^(E +)?(ModuleNotFoundError|ImportError)(:|$)' "$out" &&
             ! grep -Eq '^FAIL:|^(E +)?AssertionError|^E +assert ' "$out"; then
          printf '%s: unknown — a Python module failed to load; not a red\n' "$id"; show "$id" "$out"
        elif [ ! -s "$out" ]; then
          # A red is read by its message (defect class 3); one that printed nothing has none to read.
          printf '%s: unknown — the covering command failed (exit %s) but printed nothing, so there is no assertion to read\n' "$id" "$status"
        else
          printf '%s: red — its own message follows; confirm it is your assertion, not a missing file or a denied path\n' "$id"
          show "$id" "$out"; outcome=red
        fi ;;
      *) printf '%s: unknown — the mutation never ran to completion; report it by name, never as a pass\n' "$id" ;;
    esac
  fi
  } >&3
  printf '%s\n' "$outcome"
}
