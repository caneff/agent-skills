#!/usr/bin/env bash
# Guards the witness check's cleanup: what a failed removal, an interrupted run and a
# killed earlier run leave behind (#1547).
set -euo pipefail
# shellcheck source=witness-check-testlib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/witness-check-testlib.sh"

# --- cleanup that reports rather than covers: a failed worktree removal exits non-zero ---
mkdir -p "$scratch/bin-norm"
cat >"$scratch/bin-norm/git" <<NORM
#!/usr/bin/env bash
prev=""
for a in "\$@"; do
  if [ "\$prev" = worktree ] && [ "\$a" = remove ]; then echo "fatal: shim refuses worktree remove" >&2; exit 128; fi
  prev="\$a"
done
exec "$real_git" "\$@"
NORM
chmod +x "$scratch/bin-norm/git"; cp "$scratch/bin/ps" "$scratch/bin-norm/ps"
rc=0; out="$(shim="$scratch/bin-norm" run "$repo" --id r1x "${break_m1[@]}" --test 'echo x; exit 1' --no-ledger)" || rc=$?
check "a run whose worktree removal failed still exited 0" [ "$rc" -ne 0 ]
check "a failed worktree removal was not reported" grep -q 'could not remove worktree' <<<"$out"
kept="$(printf '%s\n' "$out" | sed -n 's/.*keeping \([^ ]*\) -.*/\1/p' | head -1)"
if [ -z "$kept" ] || [ ! -d "$kept" ]; then
  echo "FAIL: the failed-removal run did not keep its root directory for a by-hand cleanup" >&2; fail=1
else
  for w in "$kept"/worktrees/*/; do if [ -d "$w" ]; then git -C "$repo" worktree remove --force "${w%/}" 2>/dev/null; fi; done
  rm -rf "$kept"
fi
check "after the by-hand cleanup worktrees are still registered" [ "$(trees)" -eq 2 ]

# The EXIT/INT/TERM trap: only an interrupted run proves it is wired, and a covering
# command still running after its worktree was force-removed holds the box.
( cd "$repo" && exec env HOME="$home" PATH="$scratch/bin:$PATH" bash "$checker" --worktree "$repo" --id kill1 "${break_m1[@]}" \
    --test "echo \$\$ >'$scratch/kill1.pid'; : >'$scratch/kill1.up'; sleep 8; : >'$scratch/kill1.late'" --no-ledger ) >/dev/null 2>&1 &
killpid=$!
for _ in $(seq 1 100); do [ -e "$scratch/kill1.up" ] && break; sleep 0.1; done
check "the interrupted run never got its covering command started" [ -e "$scratch/kill1.up" ]
kill -TERM "$killpid" 2>/dev/null || true
wait "$killpid" 2>/dev/null || true
check "an interrupted run left worktrees registered" [ "$(trees)" -eq 2 ]
child="$(cat "$scratch/kill1.pid" 2>/dev/null || true)"
if [ -n "$child" ] && kill -0 "$child" 2>/dev/null; then
  echo "FAIL: the covering command was still running after the interrupted run returned" >&2
  kill -KILL "$child" 2>/dev/null || true; fail=1
fi
check "an interrupted run's covering command ran to its end" [ ! -e "$scratch/kill1.late" ]

# --- #1547: a killed run is the case the exit sweep misses; each run prunes old witness.* dirs ---
prune_home="$cache"
mkdir -p "$prune_home/witness.OLD001/worktrees" "$prune_home/witness.MID001/worktrees" \
  "$prune_home/witness.NEW001/worktrees" "$prune_home/witness.GONE01/worktrees/orphan" "$prune_home/keep.OLD001"
git -C "$repo" worktree add --detach -q "$prune_home/witness.OLD001/worktrees/stale" HEAD
git -C "$repo" worktree add --detach -q "$prune_home/witness.MID001/worktrees/mid" HEAD
git -C "$repo" worktree add --detach -q "$prune_home/witness.NEW001/worktrees/live" HEAD
touch -d '8 days ago' "$prune_home/witness.OLD001" "$prune_home/keep.OLD001" "$prune_home/witness.GONE01"
touch -d '180 hours ago' "$prune_home/witness.MID001"
touch -d '6 days ago' "$prune_home/witness.NEW001"
out="$(run "$repo" --id pr1 "${break_m1[@]}" --test 'exit 1' "${LA[@]}")" || true
for d in OLD001 MID001 GONE01; do
  check "witness.$d (older than 7 days; GONE01 holds a directory git does not list) was not pruned" [ ! -e "$prune_home/witness.$d" ]
done
check "a pruned witness's worktree is still registered" bash -c '! git -C "$1" worktree list --porcelain | grep -q "witness\.\(OLD001\|MID001\)"' _ "$repo"
check "a witness.* directory under 7 days old was pruned" [ -d "$prune_home/witness.NEW001" ]
check "the prune removed an entry that is not a witness.* directory" [ -d "$prune_home/keep.OLD001" ]
git -C "$repo" worktree remove --force "$prune_home/witness.NEW001/worktrees/live" 2>/dev/null
rm -rf "$prune_home/witness.NEW001" "$prune_home/keep.OLD001"
# A prune that cannot remove a worktree keeps its directory, says so, and still runs the review.
mkdir -p "$prune_home/witness.STUCK1/worktrees"
git -C "$repo" worktree add --detach -q "$prune_home/witness.STUCK1/worktrees/stuck" HEAD
touch -d '8 days ago' "$prune_home/witness.STUCK1"
mkdir -p "$scratch/bin-gitfail"
cat >"$scratch/bin-gitfail/git" <<GITSHIM
#!/usr/bin/env bash
case "\$*" in *"worktree remove"*witness.STUCK1*) echo "git: refused (stub)" >&2; exit 1;; esac
exec "$real_git" "\$@"
GITSHIM
chmod +x "$scratch/bin-gitfail/git"; cp "$scratch/bin/ps" "$scratch/bin-gitfail/ps"
out="$(shim="$scratch/bin-gitfail" run "$repo" --id pr2 "${break_m1[@]}" --test 'echo x; exit 1' "${LA[@]}")" || true
check "a prune whose worktree removal failed deleted the directory anyway" [ -d "$prune_home/witness.STUCK1" ]
check "a failed prune was not reported" grep -q 'could not prune .*witness.STUCK1' <<<"$out"
check "a failed prune stopped the review" grep -q '^pr2: red' <<<"$out"
git -C "$repo" worktree remove --force "$prune_home/witness.STUCK1/worktrees/stuck" 2>/dev/null
rm -rf "$prune_home/witness.STUCK1"

finish multi-axis-code-review/witness-check-cleanup.test.sh
