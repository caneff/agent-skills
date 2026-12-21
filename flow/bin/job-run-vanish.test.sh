#!/usr/bin/env bash
# Contract test for job-run's admission against a sibling run whose directory is removed while
# admission reads it (#3098): multi-axis-code-review/witness-cap.sh deletes its run's directory
# the moment the run ends. A `cat` shim removes the sibling's directory the first time the named
# file is read, which is exactly that race; the launch beside it must still go through.
# Run: bash flow/bin/job-run-vanish.test.sh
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

# case <file the sibling loses> <what the file holds, if the run needs it written first>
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

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
