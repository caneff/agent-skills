#!/usr/bin/env bash
# Guards witness-report.sh's seam (#2788): `witness_outcome` takes what it reads as arguments,
# prints the outcome word on stdout and its report on fd 3. Called here with none of
# witness-check.sh's variables set, under `set -u`, so a read of a sourcer's global fails.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
scratch="$(mktemp -d)" || { echo "FAIL: mktemp -d" >&2; exit 1; }
trap 'rm -rf "$scratch"' EXIT
fail=0

printf 'AssertionError: boom\n' >"$scratch/said"
: >"$scratch/silent"
printf 'Error: Cannot find module "x"\n' >"$scratch/nomod"

# <want word> <report line's start> <the function's 9 arguments>
case_() {
  want="$1" line="$2"; shift 2
  word="$(env -i PATH="$PATH" bash -uc '. "$0"; witness_outcome "$@"' "$here/witness-report.sh" "$@" 3>"$scratch/report" 2>"$scratch/err")" || word="exit $?"
  [ "$word" = "$want" ] && grep -q "^$line" "$scratch/report" && return 0
  echo "FAIL: witness_outcome $*: want '$want' and a '$line' line, got '$word'" >&2
  cat "$scratch/report" "$scratch/err" >&2 2>/dev/null; fail=1
}
#     want            report line            id out               reached status timed_out limit nm_missing cap_end cap
case_ unknown         'a: unknown — it never' a  "$scratch/said"   0 ""  0 60 0 "" 4G
case_ "red (timeout)" 'b: red (timeout)'      b  "$scratch/said"   1 124 1 60 0 "" 4G
case_ green           'c: HOLLOW'             c  "$scratch/silent" 1 0   0 60 0 "" 4G
case_ red             'd: red —'              d  "$scratch/said"   1 1   0 60 0 "" 4G
case_ unknown         'e: unknown — the module' e "$scratch/nomod" 1 1   0 60 1 "" 4G
case_ red             'f: red —'              f  "$scratch/nomod"  1 1   0 60 0 "" 4G
case_ "red (oom)"     'g: red (oom)'          g  "$scratch/said"   1 137 0 60 0 oom 64M
case_ "unknown (no memory)" 'h: unknown (no memory)' h "$scratch/said" 1 1 0 60 0 no-memory 64M
case_ unknown         'i: unknown — job-run did not' i "$scratch/said" 1 1 0 60 0 not-started 64M
case_ unknown         'k: unknown — the suite was killed' k "$scratch/said" 1 137 0 60 0 unattributed 64M
case_ unknown         'j: unknown — it never' j  "$scratch/said"   0 ""  0 60 0 oom 64M

[ "$fail" -eq 0 ] || exit 1
echo "PASS multi-axis-code-review/witness-report.test.sh"
