# shellcheck shell=bash
# Sourced by witness-check.sh after the covering command: reports the outcome under its id and
# writes the ledger row. Reads `id`, `out`, `root`, `here`, `reached`, `status`, `timed_out`,
# `limit`, `seconds`, `nm_missing`, `no_ledger`, `ledger_args`, `kind`, `patch`, `file`, `old`
# and `tokens`. Sets `append_ok`.
#
# A mutation's own output, head AND tail, every line tagged with the id that produced it: pytest
# puts the assertion text at the end, so the head alone cuts out exactly what you are reading for.
show() {
  n=$(wc -l <"$out" 2>/dev/null || echo 0)
  if [ "$n" -le 50 ]; then cat "$out"
  else head -25 "$out"
       printf '... %s lines omitted from the middle ...\n' "$(( n - 50 ))"
       tail -25 "$out"
  fi 2>/dev/null | awk -v p="  $id| " '{print p $0}'
}
outcome=unknown
if [ "$reached" -eq 0 ]; then
  printf '%s: unknown — it never reached its covering command, whatever it exited with\n' "$id"
  show   # what it said on the way: a patch that did not apply, a replacement that did not land
elif [ "$timed_out" -eq 1 ]; then
  printf '%s: red (timeout) — still running at the %s s limit and killed, so the tests noticed; its output so far follows\n' "$id" "$limit"
  show; outcome="red (timeout)"
else
  # 126 and 127 are the kernel answering directly: the command was not executable, or was not
  # found, so it never started. Where a real answer exists, take it instead of inferring.
  case "$status" in
    126|127) printf '%s: unknown — its covering command never executed (not found, or not executable)\n' "$id"; show ;;
    0) printf '%s: HOLLOW — the assertion still passed with its constraint stripped\n' "$id"; outcome=green ;;
    141) printf '%s: unknown — SIGPIPE: a pipe reader closed early, so the exit status is not the test'"'"'s; write the output to a file\n' "$id"; show ;;
    [1-9]*)
      if [ "$nm_missing" -eq 1 ] && grep -Eq 'ERR_MODULE_NOT_FOUND|Cannot find (module|package)' "$out"; then
        printf '%s: unknown — the module failed to load and no node_modules exists to link; not a red\n' "$id"; show
      elif grep -Eq '^(E +)?(ModuleNotFoundError|ImportError)(:|$)' "$out" &&
           ! grep -Eq '^FAIL:|^(E +)?AssertionError|^E +assert ' "$out"; then
        printf '%s: unknown — a Python module failed to load; not a red\n' "$id"; show
      elif [ ! -s "$out" ]; then
        # A red is read by its message (defect class 3); one that printed nothing has none to read.
        printf '%s: unknown — the covering command failed (exit %s) but printed nothing, so there is no assertion to read\n' "$id" "$status"
      else
        printf '%s: red — its own message follows; confirm it is your assertion, not a missing file or a denied path\n' "$id"
        show; outcome=red
      fi ;;
    *) printf '%s: unknown — the mutation never ran to completion; report it by name, never as a pass\n' "$id" ;;
  esac
fi
# One ledger row (#1270), written here because cleanup removes the files. The outcome is the word
# the report above wrote, so the mapping from exit status to outcome has this one home; a missing
# outcome file or wall clock is refused by `append`, never written as a stand-in.
append_ok=1
if [ "$no_ledger" -eq 0 ]; then
  printf '%s\n' "$outcome" >"$root/outcome"
  target_args=()
  if [ -z "$patch" ]; then
    target_args=( --mutated-file "$file" --old-sha256 "$(printf '%s' "$old" | sha256sum | cut -d' ' -f1)" )
  fi
  [ -z "$tokens" ] || target_args+=( --tokens "$tokens" )
  [ ! -f "$out" ] || target_args+=( --output-file "$out" )
  python3 "$here/review_ledger.py" append "${ledger_args[@]}" --type "$kind" \
    --mutation-id "$id" --status-file "$root/outcome" --seconds "$seconds" \
    "${target_args[@]}" || append_ok=0
fi
