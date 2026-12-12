#!/usr/bin/env bash
# The job-wake mod's failure signature as real `grep -P` applies it to progress
# lines (#2373). The mod's own suite stands a JS RegExp in for grep, so this is
# the only run of the pattern through the engine the mod uses.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
src=flow/mods/job-wake/hooks/register.ts
# The single-quoted literal on the line after `const SIGNATURE =`, unescaped.
signature=$(sed -n "/^const SIGNATURE =\$/{n;s/^ *'\(.*\)'\$/\1/;s/\\\\\\\\/\\\\/g;p;}" "$src")
[ -n "$signature" ] || { echo "FAIL: no SIGNATURE read from $src"; exit 1; }
ts=2026-12-12T00:00:00Z
fail=0

check() { # <match|quiet> <text after the timestamp's one separator>
  printf '%s %s\n' "$ts" "$2" | grep -q -P -- "$signature"
  case "$1:$?" in
    match:0 | quiet:1) ;;
    *) echo "FAIL: wanted $1: [$2]"; fail=1 ;;
  esac
}

check quiet '    except Exception:  # Traceback is printed below'
check quiet '        print("Killed by signal")'
check quiet '    raise Rejected("REJECTED")'
check quiet '    # std::bad_alloc'
check quiet ' Killed'
check quiet $'\tKilled'
check quiet '>       raise ValueError("Killed")'
check quiet '> Traceback'
check match 'Traceback (most recent call last):'
check match 'Killed'
check match 'Error: x'
check match 'run 4 REJECTED'
check match 'terminate called after throwing std::bad_alloc'
check match '    not ok 3 - subtest'
check match 'not ok 3 - fails'
check match '    TypeError: x is undefined'
check quiet '✔ handles Killed child'
check quiet '    ✔ nested handles Killed child'
check quiet '  ok 3 - REJECTED promise is caught'
check quiet '✖ failing tests:'
check match '✖ rulesDialog stays open (3ms)'
[ "$fail" -eq 0 ] && echo "ok: job-wake signature"
exit "$fail"
