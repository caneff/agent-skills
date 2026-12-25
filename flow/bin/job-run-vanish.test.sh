#!/usr/bin/env bash
# multi-axis-code-review/witness-cap.sh deletes its run's directory the moment the run ends,
# so admission can read a sibling that vanishes. The `cat` shim removes the sibling's
# directory the first time the named file is read, which is that race; the launch beside
# it must still go through.
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

real_cat=$(type -P cat)
mkdir -p "$tmp/vanish-bin"
cat > "$tmp/vanish-bin/cat" <<SHIM
#!/bin/bash
for a in "\$@"; do
  case "\$a" in
    */sib/\${VANISH:-none})
      if [ ! -e "$tmp/vanished" ]; then : > "$tmp/vanished"; rm -rf "\${a%/*}"; fi ;;
  esac
done
exec $real_cat "\$@"
SHIM
chmod +x "$tmp/vanish-bin/cat"

for lost in parent memory unit; do
  rm -rf "$jobs_dir"; rm -f "$tmp/vanished"
  "$job_run" --name sib --await-memory 30 -- sh -c 'echo started; sleep 20' >/dev/null 2>&1 &
  pid=$!
  await_started sib
  [ "$lost" = parent ] && echo other.scope > "$jobs_dir/sib/parent"
  out=$(VANISH=$lost PATH="$tmp/vanish-bin:$PATH" "$job_run" --name beside -- echo ran 2>&1); rc=$?
  [ -e "$tmp/vanished" ] || no "the shim removed the sibling's $lost" "the sibling's $lost was never read"
  [ "$rc" = 0 ] && [ "$out" = ran ] \
    && ok "a launch beside a run that loses its $lost file mid-admission goes through" \
    || no "a launch beside a run that loses its $lost file mid-admission goes through" "rc=$rc out=$out"
  pkill -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
done

rm -rf "$jobs_dir"
"$job_run" --name sib --await-memory 30 -- sh -c 'echo started; sleep 20' >/dev/null 2>&1 &
pid=$!
await_started sib
chmod 000 "$jobs_dir/sib/memory"
out=$("$job_run" --name beside -- echo ran 2>&1); rc=$?
chmod 600 "$jobs_dir/sib/memory"
[ "$rc" = 1 ] && [[ "$out" == *sib/memory* ]] \
  && ok "an unreadable memory file refuses the launch" || no "an unreadable memory file refuses the launch" "rc=$rc out=$out"
pkill -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
