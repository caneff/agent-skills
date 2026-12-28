#!/usr/bin/env bash
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="$here/winapp-ui.sh"
# shellcheck source=../flow/bin/interop-test-fixture.sh
. "$here/../flow/bin/interop-test-fixture.sh"
# The fake reads stdin, so no call may inherit one that never ends.
exec </dev/null

# The fake winapp.exe: not bash, which would read BASH_ENV and repoint itself.
users="$tmp/Users"
exe="$users/me/AppData/Local/Microsoft/WindowsApps/winapp.exe"
mkdir -p "$(dirname "$exe")"
cat > "$exe" <<'PROG'
#!/usr/bin/env python3
import json, os, sys
print(json.dumps(sys.argv[1:]))
for name in ("WINAPP_CLI_TELEMETRY_OPTOUT", "WSLENV", "WSL_INTEROP"):
    print(name + "=" + os.environ.get(name, "<unset>"))
print("STDIN=" + sys.stdin.read().strip())
sys.exit(int(os.environ.get("PROGRAM_EXIT", "0")))
PROG
chmod +x "$exe"

run() { # run <args>...: out, err and rc from a shell holding a session-0 socket
  out=$(env -u BASH_ENV -u WINAPP_CLI_TELEMETRY_OPTOUT WSLENV="${IN_WSLENV-}" \
    STUB_DIR="$DIR" WSL_INTEROP="$SOCKETS/20_interop" \
    WSL_INTEROP_POWERSHELL="$tmp/powershell" WSL_INTEROP_SOCKET_DIR="$SOCKETS" \
    WSL_INTEROP_RECORD_DIR="$RECORD_DIR" WINAPP_USERS_DIR="${IN_USERS-$users}" \
    bash "$script" "$@" 2>"$DIR/err")
  rc=$?
  err=$(cat "$DIR/err")
}
line() { printf '%s\n' "$out" | sed -n "s/^$1=//p"; }

fixture pass 10='1\r\n' 20='0\r\n'
run click --at 1,2 -w 42 "two words" '*'
want "the verb and its arguments follow 'ui', unchanged" \
  '["ui", "click", "--at", "1,2", "-w", "42", "two words", "*"]' "$(printf '%s\n' "$out" | head -n 1)"
want "a zero exit comes through" 0 "$rc"
want "telemetry is off" 1 "$(line WINAPP_CLI_TELEMETRY_OPTOUT)"
want "the opt-out is forwarded to Windows" WINAPP_CLI_TELEMETRY_OPTOUT "$(line WSLENV)"
want "it runs through windows-session-exec, onto the user session" \
  "$SOCKETS/10_interop" "$(line WSL_INTEROP)"
IN_WSLENV="PATH/p:FOO" run list-windows
want "a caller's WSLENV is kept" "PATH/p:FOO:WINAPP_CLI_TELEMETRY_OPTOUT" "$(line WSLENV)"
PROGRAM_EXIT=7 run invoke x -w 1
want "the exe's exit status comes through" 7 "$rc"
run list-windows <<<"next row"
want "the exe leaves the caller's stdin alone" "" "$(line STDIN)"

fixture missing 10='1\r\n'
IN_USERS="$DIR/nobody" run list-windows
want "a missing exe is a non-zero exit" 127 "$rc"
case "$err" in
  *"winget.exe install --id Microsoft.WinAppCli"*) pass "it names the winget line" ;;
  *) fail "it names the winget line — got [$err]" ;;
esac
case "$err" in
  *"$DIR/nobody/*/AppData/Local/Microsoft/WindowsApps/winapp.exe"*) pass "it says where it looked" ;;
  *) fail "it says where it looked — got [$err]" ;;
esac
want "it prints nothing to stdout" "" "$out"

exit "$fails"
