#!/bin/sh
# guard.sh <seconds> <command...>: run one `agy` PreToolUse guard and make sure
# it answers. `agy` runs the tool call after any hook failure (a non-zero exit,
# bad or missing JSON, its own `timeout`), and only exit 0 with a `deny` blocks
# it (docs/research/agy-headless-cli-reference.md, section 9). So every failure
# of the guard comes out here as that deny. <seconds> is the guard's own limit,
# below the `timeout` hooks.json gives `agy`.
limit=$1
shift

deny() {
  printf '{"decision": "deny", "reason": "agy guard failed closed: %s"}\n' "$1"
  exit 0
}

out=$(timeout -k 1 "$limit" "$@")
rc=$?
[ "$rc" = 0 ] || deny "the hook exited $rc (124 is its time limit)."
printf '%s' "$out" | jq -es 'length == 1 and (.[0] | type == "object"
  and (.decision | IN("allow", "deny", "ask", "force_ask")))' >/dev/null 2>&1 \
  || deny "the hook printed no single valid decision, or jq is missing."
printf '%s\n' "$out"
