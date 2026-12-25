#!/usr/bin/env bash
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

mkdir -p "$tmp/installed"; ln -s "$job_run" "$tmp/installed/job-run"
out=$(cd "$tmp" && "$tmp/installed/job-run" --name linked -- echo ran 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] && grep -q '^rc=0$' "$jobs_dir/linked/exit" \
  && ok "job-run run through a link finds its parts" \
  || no "job-run run through a link finds its parts" "rc=$rc out=$out"
out=$("$tmp/installed/job-run" --help 2>&1); rc=$?
[ "$rc" = 0 ] && [[ "$out" == "job-run — run a job"*"job-run --wait <name>"*"keep-alive." ]] \
  && ok "--help through a link prints the usage and the contract" \
  || no "--help through a link prints the usage and the contract" "rc=$rc out=${out:0:200}"

mapfile -t parts < <(sed -n "s|^load \([a-z]*\) .*|$here/job-run-\1.sh|p" "$job_run")
[ "${#parts[@]}" -ge 4 ] && ok "job-run's parts are read from its load lines" \
  || no "job-run's parts are read from its load lines" "found: ${parts[*]}"
for part in "${parts[@]}"; do
  p=$(basename "$part")
  for how in absent empty; do
    d="$tmp/$how-$p"; mkdir -p "$d"
    cp "$job_run" "${parts[@]}" "$d/" 2>/dev/null
    if [ "$how" = absent ]; then rm -f "$d/$p"; else : > "$d/$p"; fi
    out=$("$d/job-run" --name "$how-part" -- touch "$tmp/ran-anyway" 2>&1); rc=$?
    [ "$rc" = 1 ] && [[ "$out" == *"$p"* ]] && [ ! -e "$tmp/ran-anyway" ] && [ ! -d "$jobs_dir/$how-part" ] \
      && ok "a job-run whose $p is $how refuses, naming it" \
      || no "a job-run whose $p is $how refuses, naming it" "rc=$rc out=$out"
    rm -f "$tmp/ran-anyway"
  done
done

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
