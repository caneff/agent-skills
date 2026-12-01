#!/usr/bin/env bash
# Contract test (#2154): quill.md's "do the step yourself" line must carry
# Chris's 2026-11-29 ruling: a live "do it" authorises any step no hard rule
# blocks; a blocked step names the rule once, hands the exact `! ` command and
# is never re-asked. The line once said only "do the step yourself when your
# hands can do it", which read as conflicting with the hard rules and changed
# nothing.
# Run: bash flow/quill-do-it.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
file="$here/claude/output-styles/quill.md"
# Join the file's lines so a phrase wrapped across lines still matches.
text="$(tr '\n' ' ' <"$file" | tr -s ' ')"
fail=0
need() {
  case "$text" in
    *"$1"*) ;;
    *) printf 'FAIL: quill.md lacks: %s\n' "$1"; fail=1 ;;
  esac
}
need 'live "do it" from me authorises any step no hard rule blocks'
need 'names that rule once'
need 'hands the exact `! ` command'
need 'never re-asks'
[ "$fail" -eq 0 ] && echo "PASS quill-do-it"
exit "$fail"
