#!/usr/bin/env bash
# winapp-ui.sh <verb> [args...] — `winapp ui <verb> [args...]` on the Windows
# desktop, telemetry off, the exe's exit status passed through. Arguments reach
# Windows as given: a path among them is a Windows path (`wslpath -w`).
# Exit 127: no winapp.exe where winget puts it. The exe gets no stdin, so a
# caller's `while read` loop keeps its input. Verbs: SKILL.md § Backends.
# WINAPP_USERS_DIR replaces /mnt/c/Users (the test).
here="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
users="${WINAPP_USERS_DIR:-/mnt/c/Users}"
# The winget package is an MSIX, whose alias lands in the user's WindowsApps.
for exe in "$users"/*/AppData/Local/Microsoft/WindowsApps/winapp.exe; do
  [ -x "$exe" ] && break
done
if [ ! -x "$exe" ]; then
  echo "winapp-ui: no executable at $users/*/AppData/Local/Microsoft/WindowsApps/winapp.exe; install it with: winget.exe install --id Microsoft.WinAppCli" >&2
  exit 127
fi
export WINAPP_CLI_TELEMETRY_OPTOUT=1
export WSLENV="${WSLENV:+$WSLENV:}WINAPP_CLI_TELEMETRY_OPTOUT"
exec "$here/../flow/bin/windows-session-exec" "$exe" ui "$@" </dev/null
