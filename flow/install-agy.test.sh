#!/usr/bin/env bash
# agy's settings.json under install.sh (#2413): seeded where none exists, never
# linked and never overwritten. Its own file, since install.test.sh is over the
# file-size cap. The real backup-sync.sh runs, with its one absolute live path
# redirected; the lane build and the install check are stubbed out.
# Run: bash flow/install-agy.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Under /tmp, where herdr-toast-install refuses before it reaches the registry.
tmp=$(TMPDIR=/tmp mktemp -d); trap 'rm -rf "$tmp"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
fails=0

stub="$tmp/stub"; mkdir -p "$stub"
for x in reg.exe powershell.exe wslpath systemctl; do
  printf '#!/usr/bin/env bash\nexit 0\n' > "$stub/$x"
done
chmod +x "$stub/"*
PATH="$stub:$PATH"

repo="$tmp/repo"; mkdir -p "$repo"
cp -r "$here" "$repo/flow"
rm -rf "$repo/flow/lane/target" # a build cache, not part of the source
git -C "$repo" init -q
printf '#!/usr/bin/env bash\nexit 0\n' > "$repo/flow/lane-install.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$repo/flow/install-check.sh"
sed 's#/mnt/c/Users/\*/AppData/Roaming/Code/User/settings.json#'"$tmp"'/vscode/settings.json#' \
  "$here/backup-sync.sh" > "$repo/flow/backup-sync.sh"

live="$tmp/home/.gemini/antigravity-cli/settings.json"
out=$(HOME="$tmp/home" bash "$repo/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ -f "$live" ] && [ ! -L "$live" ] && cmp -s "$live" "$repo/flow/agy/settings.json"; then
  echo "PASS install.sh writes a missing agy settings.json as a regular file"
else
  echo "FAIL install.sh did not seed agy settings.json (rc=$rc): $(ls -la "$live" 2>&1) $out"; fails=1
fi
mkdir -p "$(dirname "$live")"
printf '{"agy":"live"}\n' > "$live"
out=$(HOME="$tmp/home" bash "$repo/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ ! -L "$live" ] && [ "$(cat "$live")" = '{"agy":"live"}' ]; then
  echo "PASS install.sh leaves a live agy settings.json as it is"
else
  echo "FAIL install.sh changed the live agy settings.json (rc=$rc): $(cat "$live" 2>&1) $out"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
