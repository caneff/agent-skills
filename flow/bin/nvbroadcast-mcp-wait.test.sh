#!/usr/bin/env bash
# nvbroadcast-mcp-wait against a fake Windows curl.exe and a fake MCP server
# exe (#2359). The fake curl prints what the real one prints for
# `-w '%{time_connect}'`: a positive time once the port accepts, 0.000000
# before. Run with bash from flow/bin/.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="$here/nvbroadcast-mcp-wait"
fails=0

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# up_at: the probe number from which the port accepts (0: never).
cat >"$tmp/curl" <<'EOF'
#!/usr/bin/env bash
echo probe >>"$FAKE_DIR/log"
cat >>"$FAKE_DIR/curl-stdin"
n=$(grep -c probe "$FAKE_DIR/log")
up_at=$(cat "$FAKE_DIR/up_at")
if [ "$up_at" != 0 ] && [ "$n" -ge "$up_at" ]; then
  printf '0.001024'; exit 0
fi
printf '0.000000'; exit 7
EOF
cat >"$tmp/server" <<'EOF'
#!/usr/bin/env bash
echo server >>"$FAKE_DIR/log"
cat
EOF
chmod +x "$tmp/curl" "$tmp/server"

# run <up_at> <cap seconds> [curl]: sets out, rc, log (events joined by spaces).
run() {
  rm -f "$tmp/log" "$tmp/curl-stdin"
  echo "$1" >"$tmp/up_at"
  out=$(printf 'request line\n' | FAKE_DIR="$tmp" NVB_CURL="${3:-$tmp/curl}" \
    NVB_EXE="$tmp/server" NVB_CAP_SECONDS="$2" WSL_INTEROP_SOCKET_DIR="$tmp/no-sockets" \
    timeout 20 bash "$script" 2>"$tmp/err")
  rc=$?
  log=$(tr '\n' ' ' <"$tmp/log" 2>/dev/null)
}

check() { # <name> <expected> <actual>
  if [ "$2" = "$3" ]; then
    echo "PASS $1"
  else
    echo "FAIL $1: expected '$2', got '$3'"
    fails=1
  fi
}

run 3 60
check "waits for the port, then execs" "probe probe probe server " "$log"
check "stdin reaches the server and stdout carries only the server's" "request line" "$out"
check "the probe is given no stdin" "" "$(cat "$tmp/curl-stdin" 2>/dev/null || echo "no probe ran")"
check "exit 0 after the wait" 0 "$rc"

SECONDS=0
run 1 60
check "port already up: one probe, then exec" "probe server " "$log"
[ "$SECONDS" -lt 3 ] || { echo "FAIL port already up took ${SECONDS}s"; fails=1; }

SECONDS=0
run 0 3
check "cap: execs after a port that never accepts" "server" "$(printf '%s' "$log" | awk '{print $NF}')"
if [ "$SECONDS" -ge 3 ]; then
  echo "PASS cap: not before the cap"
else
  echo "FAIL cap: execd after ${SECONDS}s, cap 3s"
  fails=1
fi

# A probe that hangs (interop stalling) does not outlast the cap.
printf '#!/usr/bin/env bash\nexec sleep 15\n' >"$tmp/hung-curl"
chmod +x "$tmp/hung-curl"
SECONDS=0
run 0 3 "$tmp/hung-curl"
check "a hung probe: the server still runs" "server " "$log"
if [ "$SECONDS" -le 6 ]; then
  echo "PASS a hung probe is cut off at the cap"
else
  echo "FAIL a hung probe held the exec for ${SECONDS}s, cap 3s"
  fails=1
fi

# The default cap leaves the server time to start inside Claude Code's limit.
# shellcheck disable=SC2016 # the pattern is literal text of the script
cap=$(sed -n 's/^cap="\${NVB_CAP_SECONDS:-\([0-9]*\)}"$/\1/p' "$script")
limit_ms=$(sed -n 's/.*"MCP_TIMEOUT": *"\([0-9]*\)".*/\1/p' "$here/../claude/settings.json")
if [ -n "$cap" ] && [ -n "$limit_ms" ] && [ "$((cap + 10))" -le "$((limit_ms / 1000))" ]; then
  echo "PASS the default cap is at least 10 s under MCP_TIMEOUT"
else
  echo "FAIL default cap '${cap}' s is not 10 s under MCP_TIMEOUT '${limit_ms}' ms"
  fails=1
fi

# A probe that cannot run at all (dead interop) is not an open port.
SECONDS=0
run 0 2 "$tmp/no-such-curl"
if [ "$SECONDS" -lt 2 ]; then
  echo "FAIL a probe that cannot run was read as up: execd after ${SECONDS}s, cap 2s"
  fails=1
fi
check "a probe that cannot run waits out the cap, then execs" "server " "$log"
check "its stdout is still the server's alone" "request line" "$out"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
