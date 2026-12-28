#!/usr/bin/env bash
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="$here/foreground-title.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; fails=1; }
want() {
  if [ "$2" = "$3" ]; then pass "$1"; else fail "$1 — want [$2], got [$3]"; fi
}
has() {
  case "$3" in *"$2"*) pass "$1" ;; *) fail "$1 — [$2] not in [$3]" ;; esac
}

cat > "$tmp/powershell" <<'STUB'
#!/usr/bin/env bash
if [[ " $* " == *" -List "* ]]; then
  [ -e "$STUB_DIR/chrome-args" ] && echo late > "$STUB_DIR/list-late"
  printf '%b' "${PS_LIST-}"
  exit "${PS_LIST_EXIT:-0}"
fi
printf '%s\n' "$@" > "$STUB_DIR/ps-args"
printf '%b' "${PS_ANSWER-}"
exit "${PS_EXIT:-0}"
STUB
cat > "$tmp/chrome" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$STUB_DIR/chrome-args.part"
mv "$STUB_DIR/chrome-args.part" "$STUB_DIR/chrome-args"
exit 21
STUB
mkdir "$tmp/bin"
cat > "$tmp/bin/wslpath" <<'STUB'
#!/usr/bin/env bash
printf 'WIN:%s\n' "$2"
STUB
chmod +x "$tmp/powershell" "$tmp/chrome" "$tmp/bin/wslpath"
export STUB_DIR="$tmp" FOREGROUND_POWERSHELL="$tmp/powershell" FOREGROUND_CHROME="$tmp/chrome"
export PATH="$tmp/bin:$PATH"
unset PS_ANSWER PS_EXIT PS_LIST PS_LIST_EXIT

run() {
  rm -f "$tmp/ps-args" "$tmp/chrome-args"
  out=$(bash "$script" "$@" 2>&1)
  rc=$?
}
chrome_args() {
  local i
  for i in $(seq 50); do [ -f "$tmp/chrome-args" ] && break; sleep 0.1; done
  [ -f "$tmp/chrome-args" ] || { echo "FAIL: the chrome stub wrote no args in 5 s" >&2; return 1; }
  cat "$tmp/chrome-args" 2>/dev/null
}

export PS_ANSWER='WindowsTerminal\tMy Notes - Editor\r\n'
run "my notes"
want "a title holding the expected part, any case, passes" 0 "$rc"
run "SudokuPad"
want "another window in front is a mismatch" 1 "$rc"
has "a mismatch names the window that is in front" "My Notes - Editor" "$out"
run 'My*Editor'
want "the expected part is literal, not a pattern" 1 "$rc"

PS_ANSWER='\t\r\n' run "notes"
want "an empty title is unreadable, not a match" 2 "$rc"
PS_ANSWER='' run "notes"
want "no answer is unreadable, not a match" 2 "$rc"
PS_ANSWER='some notes warning\r\n' run "notes"
want "a line with no tab is unreadable, not a match" 2 "$rc"
PS_EXIT=1 run "notes"
want "a failed powershell is unreadable, whatever it printed" 2 "$rc"
run ""
want "an empty expected part is refused" 2 "$rc"
[ -e "$tmp/ps-args" ] && fail "a refused call still ran powershell" || pass "a refused call runs no powershell"
run
want "no argument is refused" 2 "$rc"
run one two
want "two expected parts are refused" 2 "$rc"

export PS_ANSWER='chrome\treport - Google Chrome\r\n'
run --show "https://example.com/a?b=1&c=2" "report"
want "--show confirms the Chrome window in front" 0 "$rc"
want "--show opens the url in the personal profile" \
  "$(printf -- '--profile-directory=Default\nhttps://example.com/a?b=1&c=2')" "$(chrome_args)"
has "--show asks for that window to be raised" "$(printf -- '-Raise\nreport')" "$(cat "$tmp/ps-args")"
: > "$tmp/page.html"
PS_LIST='111,222\r\n' run --show "$tmp/page.html" "report"
has "--show hands -Raise the windows that held the title before the launch" \
  "$(printf -- '-Old\n111,222')" "$(cat "$tmp/ps-args")"
[ -e "$tmp/list-late" ] && fail "the snapshot ran after the launch" || pass "the snapshot runs before the launch"
PS_LIST_EXIT=1 run --show "$tmp/page.html" "report"
want "--show without a snapshot is unreadable" 2 "$rc"
PS_EXIT=3 run --show "$tmp/page.html" "report"
want "--show fails when no one window could be raised, whatever title is in front" 1 "$rc"
run --show "$tmp/page.html" "report"
want "--show hands Chrome a file as its Windows path" \
  "$(printf -- '--profile-directory=Default\nWIN:%s' "$tmp/page.html")" "$(chrome_args)"
run --show "$tmp/missing.html" "report"
want "--show refuses a file that is not there" 2 "$rc"
[ -e "$tmp/ps-args" ] && fail "a missing file still reached Windows" || pass "a missing file reaches nothing"
run --show "$tmp/page.html" "other"
want "--show fails when another page is in front" 1 "$rc"
PS_ANSWER='Discord\treport - Discord\r\n' run --show "$tmp/page.html" "report"
want "--show fails when a non-Chrome window with that title is in front" 1 "$rc"
has "that mismatch says the window is not Chrome" "not a Chrome window" "$out"
run --show "$tmp/page.html"
want "--show without a title part is refused" 2 "$rc"

# --window: the verdict is the handle's, never the title's.
export PS_ANSWER='notepad\tScratch - Notepad\r\n'
run --window 4242
want "--window passes when that handle is in front" 0 "$rc"
has "--window prints the usual in-front line" "in front: Scratch - Notepad (notepad)" "$out"
has "--window hands powershell the handle" "$(printf -- '-Window\n4242')" "$(cat "$tmp/ps-args")"
PS_EXIT=1 run --window 4242
want "--window fails when another window is in front, even with the same title" 1 "$rc"
has "--window names the window in front instead" "Scratch - Notepad" "$out"
PS_EXIT=4 run --window 4242
want "--window on a handle that is not an open window is refused" 2 "$rc"
has "--window names the handle that is not a window" "4242 is not an open window" "$out"
PS_EXIT=7 run --window 4242
want "--window with a failed powershell is unreadable" 2 "$rc"
for bad in abc 12x -5 ""; do
  run --window "$bad"
  want "--window '$bad' is refused" 2 "$rc"
  has "--window '$bad' is refused as a handle" "usage: --window" "$out"
  [ -e "$tmp/ps-args" ] && fail "a bad handle reached powershell" || pass "a bad handle reaches nothing"
done
run --window
want "--window with no handle is refused" 2 "$rc"
run --window 1 2
want "--window with two handles is refused" 2 "$rc"
PS_ANSWER='notepad\t\r\n' run --window 4242
want "--window passes on the handle alone, even when the title is empty" 0 "$rc"
export PS_ANSWER='notepad\tScratch - Notepad\r\n'
run "4242"
want "a title-part that looks like a number still works as a title" 1 "$rc"

# The rule's only entry points are prose.
has "SKILL.md's pre-input section runs this script" "computer-use/foreground-title.sh" \
  "$(sed -n '/^## Before each input$/,/^## What/p' "$here/SKILL.md")"

exit "$fails"
