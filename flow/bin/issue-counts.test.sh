#!/usr/bin/env bash
# Test for issue-counts. Stubs `gh` with fixtures so the label tally and the
# Ready count (implement-spec/frontier.py, run for real) are checked offline.
# The REST fixtures carry gh's real shape: `issue_dependencies_summary`.
# Run: bash flow/bin/issue-counts.test.sh
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export FRONTIER_SETTLE_SECONDS=0
[ -f "$here/../../implement-spec/frontier.py" ] || { echo "FAIL: no frontier.py"; exit 1; }

stub=$(mktemp -d)
trap 'rm -rf "$stub"' EXIT
cat > "$stub/gh" <<'STUB'
#!/usr/bin/env bash
# Open issues behind `issue list` (labels only):
#  - 5 x ready-for-agent             -> Ready now counts 2 of them (see below)
#  - wayfinder:map                   -> Maps
#  - in-review                       -> In flight
#  - spec + bug                      -> Specs (a frontier label wins; NOT Other)
#  - needs-triage, wayfinder:prototype, bug, [] (unlabeled) -> 🔖 Other (4 issues)
# The REST queue for ready-for-agent:
#  - #1 no dependencies              -> ready
#  - #2 one OPEN native blocker      -> not ready
#  - #3 one CLOSED native blocker    -> ready
#  - #4 body `## Blocked by` #9 open -> not ready
#  - #5 assigned (claimed)           -> not ready
issue() { # <number> <open blockers> <total blockers> <assignees> <body>
  printf '{"number":%s,"title":"t%s","state":"open","body":"%s","labels":[{"name":"ready-for-agent"}],"assignees":%s,"issue_dependencies_summary":{"blocked_by":%s,"blocking":0,"total_blocked_by":%s,"total_blocking":0}}' \
    "$1" "$1" "$5" "$4" "$2" "$3"
}
case "$*" in
  "issue list "*)
    [ "${FAIL:-}" = list-silent ] && exit 0
    [ "${FAIL:-}" = list-garbled ] && { echo '{'; exit 0; }
    r='{"labels":[{"name":"ready-for-agent"}]}'
    echo "[$r,$r,$r,$r,$r,"'{"labels":[{"name":"needs-triage"}]},{"labels":[{"name":"wayfinder:map"}]},{"labels":[{"name":"wayfinder:prototype"}]},{"labels":[{"name":"in-review"}]},{"labels":[{"name":"spec"},{"name":"bug"}]},{"labels":[{"name":"bug"}]},{"labels":[]}]'
    # a failing gh that still printed a whole answer
    [ "${FAIL:-}" != list-exit ] ;;
  "repo view "*) echo "o/r"; [ "${FAIL:-}" != repo ] ;;
  *"labels=ready-for-agent"*)
    [ "${FAIL:-}" = queue ] && { echo "gh: boom (HTTP 500)" >&2; exit 1; }
    echo "[[$(issue 1 0 0 '[]' ''),$(issue 2 1 1 '[]' ''),$(issue 3 0 1 '[]' ''),$(issue 4 0 0 '[]' '## Blocked by\n\n- #9'),$(issue 5 0 0 '[{"login":"x"}]' '')]]" ;;
  *"/parent") echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
  *"issues/2/dependencies/blocked_by"*) echo '[[{"number":9,"state":"open","repository_url":"https://api.github.com/repos/o/r"}]]' ;;
  *"repos/o/r/issues/9") echo '{"number":9,"state":"open"}' ;;
  *) echo "stub gh: unexpected: $*" >&2; exit 1 ;;
esac
STUB
chmod +x "$stub/gh"
# Run through a symlink, as the installed ~/.local/bin command does.
ln -s "$here/issue-counts" "$stub/issue-counts"

got=$(PATH="$stub:$PATH" bash "$stub/issue-counts" --status)
want="✅2 🔥0 🗺️1 🚧1 📋1 💤0 🔖4"

if [ "$got" != "$want" ]; then
  echo "FAIL"; echo "  want: $want"; echo "  got:  $got"; exit 1
fi

# A read that fails is an error with no counts, never "0 ready".
for broken in list-exit list-silent list-garbled repo queue; do
  if out=$(FAIL=$broken PATH="$stub:$PATH" bash "$stub/issue-counts" --status 2>/dev/null) || [ -n "$out" ]; then
    echo "FAIL: $broken read failed but issue-counts answered: $out"; exit 1
  fi
done
echo "PASS: $got"
