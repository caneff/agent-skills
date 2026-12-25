#!/usr/bin/env bash
# With a value-taking flag last, `shift 2` has one argument to consume and shifts nothing,
# so an unguarded parse loop spins forever. Exit 124 is that hang.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="$here/notify-send"
fails=0

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stub="$tmp/wscript-stub.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$stub"
chmod +x "$stub"

flags=(-a --app-name -i --icon -u --urgency -t --expire-time -c --category -h --hint -A --action -r --replace-id)

case_arm=$(grep -m1 -F -- '-a|--app-name|-i|--icon' "$script")
if [ -z "$case_arm" ]; then
  echo "FAIL notify-send.test.sh could not find the value-flag case arm in $script to check the flag list against"
  fails=1
else
  from_script=$(printf '%s' "$case_arm" | sed 's/).*//' | tr '|' '\n' | sed 's/^[[:space:]]*//' | sort)
  from_test=$(printf '%s\n' "${flags[@]}" | sort)
  if [ "$from_script" = "$from_test" ]; then
    echo "PASS the test's flag list matches the parser's case arm exactly"
  else
    echo "FAIL the test's flag list has drifted from the parser's case arm:"
    diff <(printf '%s\n' "$from_script") <(printf '%s\n' "$from_test") | sed 's/^/  /'
    fails=1
  fi
fi

for flag in "${flags[@]}"; do
  out=$(NOTIFY_SEND_WSCRIPT="$stub" HERDR_TOAST_PANE=test-pane timeout 5 bash "$script" "$flag" 2>&1)
  rc=$?
  case "$rc" in
    124) echo "FAIL '$flag' as the last argument hangs (timed out): $out"; fails=1 ;;
    0)   echo "PASS '$flag' as the last argument does not hang (rc=0)" ;;
    *)   echo "FAIL '$flag' as the last argument exited $rc unexpectedly: $out"; fails=1 ;;
  esac
done

# A launcher that cannot start is not a sent toast (#3261): exit non-zero and say so.
out=$(NOTIFY_SEND_WSCRIPT="$tmp/no-such-wscript" HERDR_TOAST_PANE=test-pane timeout 5 bash "$script" hi there 2>&1)
rc=$?
if [ "$rc" -eq 1 ] && printf '%s' "$out" | grep -q "no-such-wscript"; then
  echo "PASS a missing wscript exits 1 and names it"
else
  echo "FAIL a missing wscript exited $rc: $out"; fails=1
fi

# A launcher that is executable but cannot start (bad executable format) or that
# runs and fails must not read as a sent toast (#3285): exit 1, say who and why.
bad="$tmp/bad-format-wscript"
printf '\000\001\002\003\004garbage' > "$bad"
chmod +x "$bad"
out=$(NOTIFY_SEND_WSCRIPT="$bad" HERDR_TOAST_PANE=test-pane timeout 5 bash "$script" hi there 2>&1)
rc=$?
if [ "$rc" -eq 1 ] && printf '%s' "$out" | grep -q "launcher .*bad-format-wscript exited"; then
  echo "PASS an executable launcher that cannot run exits 1 and names it"
else
  echo "FAIL an unrunnable launcher exited $rc: $out"; fails=1
fi

failing="$tmp/failing-wscript"
printf '#!/usr/bin/env bash\necho boom-from-launcher >&2\nexit 7\n' > "$failing"
chmod +x "$failing"
out=$(NOTIFY_SEND_WSCRIPT="$failing" HERDR_TOAST_PANE=test-pane timeout 5 bash "$script" hi there 2>&1)
rc=$?
if [ "$rc" -eq 1 ] && printf '%s' "$out" | grep -q "failing-wscript" && printf '%s' "$out" | grep -q "exited 7:" && printf '%s' "$out" | grep -q "boom-from-launcher"; then
  echo "PASS a launcher that exits non-zero gives exit 1 with its code and error text"
else
  echo "FAIL a failing launcher exited $rc: $out"; fails=1
fi

out=$(NOTIFY_SEND_WSCRIPT="$stub" HERDR_TOAST_PANE=test-pane timeout 5 bash "$script" hi there 2>&1)
rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  echo "PASS a launcher that exits 0 gives exit 0 and no output"
else
  echo "FAIL a good launcher exited $rc with output: $out"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
