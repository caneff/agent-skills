# shellcheck shell=bash
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; fails=1; }
want() {
  if [ "$2" = "$3" ]; then pass "$1"; else fail "$1 — want [$2], got [$3]"; fi
}

# Writes to stderr on every call, so a silence assertion has something to catch.
cat > "$tmp/powershell" <<'STUB'
#!/usr/bin/env bash
# Answers what $STUB_DIR/answers/<socket name> holds. `hang` never answers;
# `slow-term` hangs and exits 0.15 s after TERM; `stubborn` never answers and
# ignores the TERM a timeout sends; `sleep<N>` sleeps N s then exits 1.
name=$(basename "$WSL_INTEROP")
echo "$name" >> "$STUB_DIR/calls"
echo "stub stderr noise" >&2
cat >> "$STUB_DIR/stdin-eaten" 2>/dev/null
answer=$(cat "$STUB_DIR/answers/$name" 2>/dev/null) || exit 1
[ "$answer" = hang ] && exec sleep 100
if [ "$answer" = slow-term ]; then
  trap 'kill "$p" 2>/dev/null; sleep 0.15; exit 143' TERM
  sleep 100 >/dev/null 2>&1 & p=$!; wait "$p"
fi
if [ "$answer" = stubborn ]; then trap '' TERM; exec sleep 20; fi
case "$answer" in sleep*) sleep "${answer#sleep}"; exit 1 ;; esac
printf '%b' "$answer"
STUB
chmod +x "$tmp/powershell"

fixture() { # fixture <name> <socket>=<answer>... (oldest first) -> sets DIR, SOCKETS, RECORD_DIR
  DIR="$tmp/$1"; SOCKETS="$DIR/run"; RECORD_DIR="$DIR/record"; shift
  mkdir -p "$SOCKETS" "$RECORD_DIR" "$DIR/answers"
  local age=100 pair name
  for pair in "$@"; do
    name="${pair%%=*}_interop"
    python3 -c 'import socket,sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$SOCKETS/$name"
    touch -d "-$age seconds" "$SOCKETS/$name"
    age=$((age - 10))
    printf '%s' "${pair#*=}" > "$DIR/answers/$name"
  done
}
calls() { cat "$DIR/calls" 2>/dev/null | tr '\n' ' ' | sed 's/_interop//g; s/ $//'; }
