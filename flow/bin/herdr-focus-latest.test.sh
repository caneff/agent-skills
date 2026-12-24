#!/usr/bin/env bash
# Contract test for herdr-focus-latest: herdr's errors land in
# ~/.claude/herdr-focus.log, so a toast click that focuses nothing leaves a
# trace. herdr is stubbed on PATH. Run: bash flow/bin/herdr-focus-latest.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/home/.local/bin"; bin="$tmp/home/.local/bin"  # the script sets PATH from $HOME
printf '#!/usr/bin/env bash\necho "herdr boom: $*" >&2\nexit 1\n' > "$bin/herdr"
chmod +x "$bin/herdr"
for c in jq; do ln -s "$(command -v "$c")" "$bin/$c"; done
fails=0
HOME="$tmp/home" bash "$here/herdr-focus-latest" w1:p1 >/dev/null 2>&1
rc=$?
[ "$rc" = 0 ] && echo "PASS exits 0 when herdr fails" || { echo "FAIL rc=$rc"; fails=1; }
if grep -q 'herdr boom: workspace focus w1' "$tmp/home/.claude/herdr-focus.log" 2>/dev/null \
   && grep -q 'herdr boom: agent focus w1:p1' "$tmp/home/.claude/herdr-focus.log"; then
  echo "PASS both herdr errors are logged"
else
  echo "FAIL log: $(cat "$tmp/home/.claude/herdr-focus.log" 2>&1)"; fails=1
fi
exit "$fails"
