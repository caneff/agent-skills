#!/usr/bin/env bash
# Guards the witness check's concurrency across calls: --slots and the box bound
# (#957, #1325, #2233).
set -euo pipefail
# shellcheck source=witness-check-testlib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/witness-check-testlib.sh"

herdr_listing 30 >"$scratch/herdr.busy"

# Two calls started together. A two-phase barrier, not a timing window: only a sibling that
# reaches the barrier too is a sibling still running, and neither passes unless both ran at once.
pair() { # <name> <slots args...>: two concurrent calls, each noting whether it saw the other running
  local name="$1"; shift
  local id other ticks="${pair_ticks:-40}" calls=()
  rm -f "$scratch/$name".*
  for id in a b; do
    other=b; [ "$id" = b ] && other=a
    run "$repo" --id "$name$id" "${break_m1[@]}" --no-ledger "$@" --test "
      : >'$scratch/$name.$id.up'
      for _ in \$(seq 1 $ticks); do [ -e '$scratch/$name.$other.up' ] && break; sleep 0.1; done
      if [ -e '$scratch/$name.$other.up' ]; then : >'$scratch/$name.$id.barrier'
        for _ in \$(seq 1 40); do [ -e '$scratch/$name.$other.barrier' ] && break; sleep 0.1; done
        [ -e '$scratch/$name.$other.barrier' ] && : >'$scratch/$name.$id.overlap'
      fi
      echo \"MUTANT-$name$id\"; exit 1" >"$scratch/$name.$id.out" 2>&1 &
    calls+=( $! )
  done
  wait "${calls[@]}" || true   # never a bare wait: the stub box's sleeps are jobs too
}
pair idle
check "two calls on a box of mostly idle sessions did not run at the same time" \
  bash -c '[ -e "$1/idle.a.overlap" ] && [ -e "$1/idle.b.overlap" ]' _ "$scratch"
pair one --slots 1
check "--slots 1 let two calls overlap" bash -c '[ ! -e "$1/one.a.overlap" ] && [ ! -e "$1/one.b.overlap" ]' _ "$scratch"
check "--slots 1 lost a call instead of running it second" \
  bash -c 'grep -q "MUTANT-onea" "$1/one.a.out" && grep -q "MUTANT-oneb" "$1/one.b.out"' _ "$scratch"
mkdir -p "$scratch/bin-nops"; printf '#!/usr/bin/env bash\nexit 1\n' >"$scratch/bin-nops/ps"; chmod +x "$scratch/bin-nops/ps"
shim="$scratch/bin-nops" pair nops
check "an unreadable process table was read as an idle box: two calls overlapped" \
  bash -c '[ ! -e "$1/nops.a.overlap" ] && [ ! -e "$1/nops.b.overlap" ]' _ "$scratch"
mkdir -p "$scratch/bin-noherdr"; printf '#!/usr/bin/env bash\nexit 1\n' >"$scratch/bin-noherdr/herdr"; chmod +x "$scratch/bin-noherdr/herdr"
shim="$scratch/bin-noherdr" pair noherdr
check "a failed herdr listing was read as an idle box: two calls overlapped" \
  bash -c '[ ! -e "$1/noherdr.a.overlap" ] && [ ! -e "$1/noherdr.b.overlap" ]' _ "$scratch"
check "a failed herdr listing was not said" grep -q "cannot count the working agents" "$scratch/noherdr.a.out"
# An exit-0 answer that is not a number is no count either: bash arithmetic would read the word
# as 0 and size the bound from it.
mkdir -p "$scratch/bin-word"
printf '#!/usr/bin/env bash\ncase "${1-}" in */witness_busy.py) echo lots; exit 0 ;; esac\nexec %q "$@"\n' \
  "$(command -v python3)" >"$scratch/bin-word/python3"
chmod +x "$scratch/bin-word/python3"
shim="$scratch/bin-word" pair word
check "a count that is not a number was read as a count: two calls overlapped" \
  bash -c '[ ! -e "$1/word.a.overlap" ] && [ ! -e "$1/word.b.overlap" ]' _ "$scratch"
check "a count that is not a number was not named" grep -q "cannot count the working agents.*lots" "$scratch/word.a.out"
mkdir -p "$scratch/bin-busy"; printf '#!/usr/bin/env bash\ncat %q\n' "$scratch/herdr.busy" >"$scratch/bin-busy/herdr"; chmod +x "$scratch/bin-busy/herdr"
shim="$scratch/bin-busy" pair busy
check "a full box refused or overlapped instead of running the calls one after another" \
  bash -c '[ ! -e "$1/busy.a.overlap" ] && grep -q MUTANT-busya "$1/busy.a.out" && grep -q MUTANT-busyb "$1/busy.b.out"' _ "$scratch"

# A queue formed on a busy box speeds up when the box frees (#2233). The box frees only after
# both calls have read it busy and one is running, so only a recount can start the second.
mkdir -p "$scratch/bin-frees"
cat >"$scratch/bin-frees/herdr" <<STUB
#!/usr/bin/env bash
if [ -e '$scratch/freed' ]; then cat '$scratch/herdr.idle'; else cat '$scratch/herdr.busy'; echo >>'$scratch/busy.reads'; fi
STUB
chmod +x "$scratch/bin-frees/herdr"
: >"$scratch/busy.reads"
# Freed only on that condition, never on a timeout: a box freed early would let the second call
# start on its first count, with no recount.
( for _ in $(seq 1 600); do
    if [ "$(wc -l <"$scratch/busy.reads")" -ge 2 ] && compgen -G "$scratch/frees.?.up" >/dev/null; then
      : >"$scratch/freed"; break
    fi
    sleep 0.1
  done
  [ -e "$scratch/freed" ] || exit 1 ) &
freer=$!
pair_ticks=200 shim="$scratch/bin-frees" pair frees
check "the box was never freed: two busy reads and a running call did not happen in 60 s" wait "$freer"
check "a call queued on a busy box did not start when the box freed" \
  bash -c '[ -e "$1/frees.a.overlap" ] && [ -e "$1/frees.b.overlap" ]' _ "$scratch"

# --- C1: a flock that fails for a reason other than contention must not wait forever ---
mkdir -p "$scratch/bin-noflock"; cp "$scratch/bin/ps" "$scratch/bin-noflock/ps"
printf '#!/usr/bin/env bash\nexit 127\n' >"$scratch/bin-noflock/flock"; chmod +x "$scratch/bin-noflock/flock"
rc=0; out="$(shim="$scratch/bin-noflock" timeout 20 bash -c "$(declare -f run); checker='$checker' home='$home' repo='$repo' shim='$scratch/bin-noflock' scratch='$scratch'; run \"\$repo\" --id fl1 --file m1.py --old 'assert 1 == 1' --new 'assert 1 == 2' --test 'exit 1' --no-ledger")" || rc=$?
{ [ "$rc" -eq 1 ] && grep -q 'flock failed' <<<"$out"; } || { echo "FAIL: a failing flock did not exit 1 naming it (exit $rc): $out" >&2; fail=1; }

finish multi-axis-code-review/witness-check-concurrency.test.sh
