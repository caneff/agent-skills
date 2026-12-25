#!/usr/bin/env bash
# The witness check (references/witness.md): ONE mutation per call, given by flags, applied as
# one literal string replacement in its own throwaway git worktree, its covering command run
# there, and the outcome reported under its id. An unreached mutation is `unknown`, never a
# pass. This is the only way to run a mutation: no `mutate` file, no hand-made worktree, no
# hand-written ledger row.
#
#   witness-check.sh --list|--dispose <file> <flags>   (witness_list.py)
#   witness-check.sh --worktree <reviewed tree> --id <id> --test <command>
#                    (--file <path> --old <string> --new <string> | --patch <file>)
#                    (--repo <repo> --ticket <n> [--round <k>] [--ledger <path>] | --no-ledger)
#                    [--slots <k>] [--baseline-seconds <s> | --timeout <s>]
#                    [--memory <size>] [--await-memory <s>]
#                    [--with-working-tree] [--call-site | --worker [--tokens <in,out,cache_write,cache_read>]]
#
# `--old` is replaced by `--new` once, literally: bytes only, no regex, no escapes, no newline
# stripped. An `--old` that does not occur exactly once in HEAD's copy of `--file` is refused
# with exit 2 before any worktree exists and writes no ledger row. `--new ''` deletes.
# `--patch` is the same one mutation as a unified diff; one that does not apply is `unknown`.
# `--with-working-tree` builds the witness from the tree as it stands (not `.scratch/`), for a
# fan-out sub-worker, which cannot commit; `--old` is then counted in the working file,
# which need not be tracked.
# `--call-site` and `--worker` type the ledger row; not both. Each row records the mutated file
# and the sha256 of `--old` (a `--patch` has neither: its target reads unknown) and names a
# red's failing test. `--worker --tokens` records the worker's token cost; without it, unknown.
#
# The outcome is the covering command's own exit status, `pipefail` set. A reader that exits
# early (`head`, `grep -q`) can SIGPIPE the test: status 141 reads `unknown`; write the output
# to a file instead. A command that fails having printed nothing is `unknown` too: make it print.
#
# Time limit: 3x `--baseline-seconds`, 60 s at least; 240 s with neither flag; `--timeout` sets
# it outright. A mutant that hit the limit reads `red (timeout)`, its ledger row is `red` with
# `timeout: true`, and its process group is killed. Memory cap, 4G unless `--memory`:
# witness-cap.sh. Slots: witness-slots.sh. Setup: witness-setup.sh.
#
# Exit: 0 the mutation was run and reported (red, HOLLOW or unknown — read the
# output); 1 setup failed before it ran, or the mutation could not be taken back out for the
# unmutated rerun; 2 bad arguments; 3 a throwaway worktree could not be
# removed and is still registered; 4 the ledger row was refused; 5 the unmutated suite went
# over the memory cap; 130 interrupted.
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "${1-}" in --list|--dispose) exec python3 "$here/witness_list.py" "$@" ;; esac

usage() { sed -n '/^#   witness-check.sh/,/^#$/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# //' >&2; exit 2; }
die() { echo "witness check: $*" >&2; exit 2; }
kind=witness-mutation
worktree="" id="" file="" old="" new="" patch="" test_cmd="" have_old=0 have_new=0 with_wt=0 worker=0 call_site=0
no_ledger=0 repo_name="" max_slots="" limit="" baseline="" tokens="" memory=4G await=120
ledger_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --worktree) worktree="${2-}"; shift 2 || usage ;;
    --id) id="${2-}"; shift 2 || usage ;;
    --file) file="${2-}"; shift 2 || usage ;;
    --old) [ $# -ge 2 ] || usage; old="$2"; have_old=1; shift 2 ;;
    --new) [ $# -ge 2 ] || usage; new="$2"; have_new=1; shift 2 ;;
    --patch) patch="${2-}"; shift 2 || usage ;;
    --test) [ $# -ge 2 ] || usage; test_cmd="$2"; shift 2 ;;
    --repo|--ticket|--round|--ledger) [ $# -ge 2 ] || usage; ledger_args+=( "$1" "$2" )
      [ "$1" = --repo ] && repo_name="$2"; shift 2 ;;
    --slots)
      case "${2-}" in ''|*[!0-9]*|0) die "--slots needs a positive integer, got '${2-}'" ;; esac
      max_slots="$2"; shift 2 ;;
    --timeout|--baseline-seconds)
      case "${2-}" in ''|*[!0-9]*|0) die "$1 needs a positive integer, got '${2-}'" ;; esac
      if [ "$1" = --timeout ]; then limit="$2"; else baseline="$2"; fi; shift 2 ;;
    --memory)
      # job-run's own spelling, and never 0: an uncapped mutant is what took WSL down.
      [[ "${2-}" =~ ^[1-9][0-9]{0,6}[MG]$ ]] || die "--memory needs a cap like 512M or 4G (up to 7 digits), got '${2-}'"
      memory="$2"; shift 2 ;;
    --await-memory)
      # job-run's bounds: 1 to 7200 seconds.
      [[ "${2-}" =~ ^[1-9][0-9]{0,3}$ ]] && [ "$2" -le 7200 ] || die "--await-memory needs 1 to 7200 seconds, got '${2-}'"
      await="$2"; shift 2 ;;
    --no-ledger) no_ledger=1; shift ;;
    --worker) worker=1; shift ;;
    --tokens) [ $# -ge 2 ] || usage; tokens="$2"; shift 2 ;;
    --call-site) call_site=1; shift ;;
    --with-working-tree) with_wt=1; shift ;;
    *) echo "witness check: unknown argument '$1'" >&2; usage ;;
  esac
done
[ -n "$worktree" ] || die "--worktree is required"
[ "$worker" -eq 0 ] || [ "$call_site" -eq 0 ] || die "--worker and --call-site: not both, a row has one type"
[ -z "$tokens" ] || [ "$worker" -eq 1 ] || die "--tokens is for --worker rows only: the other mutations' tokens stay with the reviewer"
[ "$worker" -eq 0 ] || kind=worker-mutation
[ "$call_site" -eq 0 ] || kind=call-site-mutation
[ -n "$id" ] || die "--id is required"
# An id names a directory and an output file: a pytest nodeid (`tests/a.py::t1[x]`) would put
# the output file inside its own worktree. Refused by name, never mangled; so is an unexpanded `*`.
case "$id" in .|..) die "'$id' is not usable as a mutation id (it names the directory itself)" ;; esac
case "$id" in *[!A-Za-z0-9._-]*) die "'$id' is not usable as a mutation id (letters, digits, . - _)" ;; esac
[ -n "$test_cmd" ] || die "--test is required: the command that runs only the covering suite"
if [ -n "$patch" ]; then
  [ -z "$file" ] && [ "$have_old" -eq 0 ] && [ "$have_new" -eq 0 ] || die "--patch and --file/--old/--new: not both, a call is one mutation"
  [ -f "$patch" ] && [ -r "$patch" ] || die "cannot read patch '$patch'"
  patch=$(realpath "$patch")
else
  [ -n "$file" ] || die "no mutation: give --file <path> --old <string> --new <string> (--new '' deletes), or --patch <file>; --file is missing"
  [ "$have_old" -eq 1 ] || die "--old is missing: give the text to replace"
  [ "$have_new" -eq 1 ] || die "--new is missing: give the replacement (--new '' deletes)"
  [ -n "$old" ] || die "--old is empty: it would occur everywhere, give the text to replace"
  [ "$old" != "$new" ] || die "--old and --new are identical: that mutation changes nothing"
  case "$file" in /*|..|../*|*/..|*/../*) die "--file '$file' is outside the reviewed tree: give a relative path without .." ;; esac
fi
# 240 s with nothing to scale from, so one hung mutant ends well inside the 600 s a
# foreground Bash call allows.
[ -z "$limit" ] || [ -z "$baseline" ] || die "--timeout and --baseline-seconds: not both, --timeout would silently win"
if [ -n "$limit" ]; then limit_basis="--timeout"
elif [ -n "$baseline" ]; then
  limit=$(( baseline * 3 )); [ "$limit" -ge 60 ] || limit=60; limit_basis="3x baseline $baseline s, 60 s floor"
else limit=240; limit_basis="no --baseline-seconds given; pass the unmutated run's time to scale it"; fi
# Ledger rows are the review's cost record: a run that forgot its --repo/--ticket
# would otherwise drop them silently, so skipping them is said.
if [ "$no_ledger" -eq 1 ]; then
  [ "${#ledger_args[@]}" -eq 0 ] || die "--no-ledger with ledger arguments"
else
  case " ${ledger_args[*]-} " in *" --repo "*" --ticket "*|*" --ticket "*" --repo "*) ;;
    *) die "ledger rows need --repo and --ticket (or --no-ledger)" ;;
  esac
fi
top=$(git -C "$worktree" rev-parse --show-toplevel) || exit 1
# Counted before anything is created: a mutation that cannot land is refused, never run
# and read as a pass.
if [ -z "$patch" ]; then
  if [ "$with_wt" -eq 1 ]; then
    [ -f "$top/$file" ] || die "--file '$file' does not exist in $top"
    occurs=$(python3 "$here/witness_replace.py" count "$old" <"$top/$file"); where="the working tree"
  else
    git -C "$top" cat-file -e "HEAD:$file" 2>/dev/null || die "--file '$file' is not tracked at HEAD in $top"
    occurs=$(git -C "$top" cat-file blob "HEAD:$file" | python3 "$here/witness_replace.py" count "$old"); where=HEAD
  fi
  case "$occurs" in ''|*[!0-9]*) die "could not count --old in '$file'" ;; esac
  [ "$occurs" -eq 1 ] || die "--old occurs $occurs times in '$file' at $where, not once: give enough surrounding text to match exactly one place (nothing was run, no ledger row written)"
fi

# Job control, so the background mutation is its own process group and an interrupt can reach
# the covering suite's whole process tree rather than only the wrapper shell around it.
set -m
# One home: the review cache's `<repo>` directory, not a /tmp directory nothing names. The
# 14-day sweep removes files only; a root kept after exit 3 is pruned by a later run once it
# is 7 days old. `--no-ledger` runs have no repo and keep `mktemp -d`.
if [ -n "$repo_name" ]; then
  # The ledger's own fold of the name, so `--repo agent-skills` lands in `skills/`.
  home_dir=$(python3 "$here/review_ledger.py" cache-dir --repo "$repo_name") || exit 1
  mkdir -p "$home_dir" || exit 1
  # Prune first: a killed run is the case the exit sweep misses. A worktree git still lists goes
  # through `git worktree remove`; one it does not list has no registration, so `rm` is safe. A
  # failure keeps the directory, says so, and never stops the review. `-mmin +10080` is exactly
  # 7 days; `-mtime +7` would be 8.
  if stale_list=$(find "$home_dir" -mindepth 1 -maxdepth 1 -type d -name 'witness.*' -mmin +10080 2>&1); then
    while IFS= read -r stale; do
      [ -n "$stale" ] || continue
      stale_ok=1
      for w in "$stale"/worktrees/*/; do
        [ -d "$w" ] || continue
        if git -C "$worktree" worktree list --porcelain | grep -qxF "worktree ${w%/}"; then
          git -C "$worktree" worktree remove --force "${w%/}" || stale_ok=0
        else
          rm -rf "$w" || stale_ok=0
        fi
      done
      if [ "$stale_ok" -eq 1 ] && rm -rf "$stale"; then :
      elif [ -d "$stale" ]; then
        echo "witness check: could not prune $stale - kept, remove its worktrees by hand" >&2
      fi
    done <<<"$stale_list"
  else
    echo "witness check: could not list $home_dir for stale witness directories: $stale_list" >&2
  fi
  root=$(mktemp -d "$home_dir/witness.XXXXXX") || exit 1
else
  root=$(mktemp -d) || exit 1
fi
# Checked, not assumed: a TMPDIR (or HOME) under the reviewed tree would put the
# throwaway worktree inside the checkout, and that untracked directory then
# blocks `git worktree remove` and `ship` long after the review reported green.
case "$root" in "$top"/*)
  rmdir "$root"
  echo "witness check: the worktree root is inside the checkout ($root)" >&2; exit 1;;
esac
mkdir -p "$root/worktrees" || exit 1
witness="$root/worktrees/$id"
out="$root/output"
echo "witness check: per-mutant limit $limit s ($limit_basis), memory cap $memory"
# Cleanup that reports rather than covers: an `rm -rf` over a worktree git failed to deregister
# (a full disk, say) leaves the stale entry witness.md says never to create, with exit 0.
# A failed removal keeps its directory, keeps the root, and says so.
cleanup() {
  cleanup_failed=0
  for w in "$root"/worktrees/*/; do
    [ -d "$w" ] || continue
    git -C "$worktree" worktree remove --force "${w%/}" && continue
    cleanup_failed=$(( cleanup_failed + 1 ))
    echo "witness check: could not remove worktree ${w%/} - it is still registered" >&2
  done
  if [ "$cleanup_failed" -gt 0 ]; then
    echo "witness check: $cleanup_failed worktree(s) left registered; keeping $root - list them with git worktree list and remove them by hand" >&2
    return 1
  fi
  rm -rf "$root" 2>/dev/null
}
# Armed before the first `worktree add`: a check that WORKS makes the covering suite fail, and
# a reviewer's ctrl-C is an ordinary end to a minutes-long run; either would leave a registered
# worktree to stall the next `worktree remove` and `merge-cleanup`. Signalling this shell does
# not reach its background child, which would keep running after its worktree is force-removed:
# stop it, reap it, and only then clean up.
stop_children() {
  pids=$(jobs -pr)
  [ -n "$pids" ] || return 0
  for pid in $pids; do kill -TERM "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null; done
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    [ -n "$(jobs -pr)" ] || break
    sleep 0.5
  done
  for pid in $(jobs -pr); do kill -KILL "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; done
  wait 2>/dev/null
}
trap cleanup EXIT
close_out() {
  cleanup || exit 3
  trap - EXIT INT TERM
  [ -z "${1-}" ] || exit "$1"
}
trap 'stop_children; cleanup; exit 130' INT TERM
. "$here/witness-slots.sh" || exit 1
take_slot "$here" "$root" "$max_slots"
. "$here/witness-setup.sh" || exit 1

# `reached` is set on the line before the covering command starts: a witness that never got
# that far is `unknown`, whatever the exit status of what did run.
reached=0 status="" timed_out=0 cap_end=""
. "$here/witness-cap.sh" || exit 1
started=$(date +%s)
if git -C "$worktree" worktree add --detach -q "$witness" HEAD && prepare "$witness"; then
  applied=0
  if [ "$with_wt" -eq 1 ] && ! carry_working_tree; then
    echo "witness check: could not carry the reviewed tree's uncommitted state into the witness" >"$out"
  elif [ -n "$patch" ]; then
    if git -C "$witness" apply "$patch" >"$out" 2>&1; then applied=1
    else echo "witness check: the patch does not apply at HEAD" >>"$out"; fi
  else
    # The unmutated file is kept for the rerun a cap kill needs.
    cp "$witness/$file" "$root/unmutated" &&
      python3 "$here/witness_replace.py" apply "$witness/$file" "$old" "$new" >"$out" 2>&1 && applied=1
  fi
  if [ "$applied" -eq 1 ]; then
    reached=1
    : >"$out"
    run_mutant
  fi
fi
seconds=$(( $(date +%s) - started ))

. "$here/witness-report.sh" || exit 1
{ outcome=$(witness_outcome "$id" "$out" "$reached" "$status" "$timed_out" "$limit" "$(nm_missing_for "$out" "$test_cmd")" "$cap_end" "$memory" 3>&4); } 4>&1 || exit 1
# Before cleanup, which removes the files the row reads.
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
close_out
[ "$append_ok" -eq 1 ] || { echo "witness check: the mutation row was not appended - put the refusal above on the first line of your summary" >&2; exit 4; }
exit 0
