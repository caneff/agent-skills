#!/usr/bin/env bash
# Contract test for windows-session-exec: the WSL_INTEROP the launched program
# gets, and its stdio left alone, on interop-test-fixture.sh's sockets and stub.
# Run: bash flow/bin/windows-session-exec.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
launcher="$here/windows-session-exec"
# shellcheck source=interop-test-fixture.sh
. "$here/interop-test-fixture.sh"
# The launched program: not bash, which would read BASH_ENV and repoint itself.
cat > "$tmp/program" <<'PROG'
#!/usr/bin/env python3
import os, sys
data = sys.stdin.read()
print(os.environ.get("WSL_INTEROP", "<unset>") + "|" + " ".join(sys.argv[1:]) + "|" + data, end="")
sys.exit(int(os.environ.get("PROGRAM_EXIT", "0")))
PROG
chmod +x "$tmp/program"

run() { # run <WSL_INTEROP, empty for unset> [args...]: the launcher on the program, stdin "in"
  local interop=$1 set_interop=(-u WSL_INTEROP); shift
  [ -z "$interop" ] || set_interop=(WSL_INTEROP="$interop")
  printf 'in' | env -u BASH_ENV "${set_interop[@]}" STUB_DIR="$DIR" \
    WSL_INTEROP_POWERSHELL="$tmp/powershell" WSL_INTEROP_SOCKET_DIR="$SOCKETS" \
    WSL_INTEROP_RECORD_DIR="$RECORD_DIR" "$launcher" "$tmp/program" "$@"
}

# The boot-time /init socket (/run/WSL/2_interop) is live and reaches session 0;
# the shell rule keeps a live socket, so a server inheriting it would land there.
fixture live-zero 10='1\r\n' 20='0\r\n'
want "a live socket reaching session 0 is passed over for a session 1 one" \
  "$SOCKETS/10_interop|serve x|in" "$(run "$SOCKETS/20_interop" serve x)"

fixture dead 10='1\r\n'
want "a dead socket is repointed" "$SOCKETS/10_interop||in" "$(run "$DIR/gone")"

fixture recorded 10='1\r\n'
run "$DIR/gone" >/dev/null
want "a later launch reads the record and runs no Windows process" \
  "$SOCKETS/10_interop||in|10" "$(run "$SOCKETS/10_interop")|$(calls)"

fixture none 10='0\r\n'
want "with no session 1 socket the inherited one is kept" \
  "$SOCKETS/10_interop||in" "$(run "$SOCKETS/10_interop")"
fixture no-sockets
want "with no socket at all an unset variable stays unset" \
  "<unset>||in" "$(run "")"
want "with no socket at all nothing probes" "" "$(calls)"

fixture status 10='1\r\n'
PROGRAM_EXIT=5 run "$DIR/gone" >/dev/null 2>&1
want "the program's exit status comes through" "5" "$?"

fixture quiet 10='1\r\n'
out=$(run "$DIR/gone" 2>"$DIR/err")
want "the launcher adds nothing to the program's stdout" "$SOCKETS/10_interop||in" "$out"
want "the launcher adds nothing to stderr" "" "$(cat "$DIR/err")"

fixture usage
env -u BASH_ENV "$launcher" >/dev/null 2>"$DIR/err"
want "no program is a usage error" "2" "$?"

exit "$fails"
