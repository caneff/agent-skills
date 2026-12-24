#!/usr/bin/env bash
# Test fixture: a fake `claude`. Reads the last argv (the audit prompt).
# dead-code, domain-drift, mechanism-audit, dependencies, orphan-files,
# performance and comment-audit write a report and the manifest the prompt
# asked for ("dead-code" below means all of them); duplication, crap-audit and
# mutation-audit have their own branches. Any other audit writes nothing, so
# the driver must render a missing manifest as a named failure. Switches:
# FAKE_CLAUDE_NOOP=1: every audit writes nothing.
# FAKE_CLAUDE_MISSING_REPORT=1: dead-code's manifest names a missing report.
# FAKE_CLAUDE_INCONCLUSIVE=<why>: the mutation manifest carries `inconclusive`,
# as the real skill writes on audit.py's exit 3.
# FAKE_CLAUDE_RENDEZVOUS / FAKE_CLAUDE_NO_FINDINGS_LOG: see the mutation branch below.
# FAKE_CLAUDE_INFLIGHT=<dir>: every audit marks itself in <dir>, appends the
# number of marks it sees to <dir>/counts, holds 0.3s and unmarks: the counts
# give the most audits in flight at once.
# FAKE_CLAUDE_PREPASS="a.py\nb.py": a prompt with no manifest request (the
# mutation prepass) prints that ranking.
# FAKE_CLAUDE_STARTS / FAKE_CLAUDE_PROMPTS / FAKE_CLAUDE_FLAGS=<file>: every
# start appends its prompt's first line / whole prompt / argv before the prompt.
# FAKE_CLAUDE_FINDINGS_FILE=<file>: dead-code copies it to findings.jsonl.
# FAKE_CLAUDE_SUPPRESSED=<n>: dead-code's manifest carries "suppressed": <n>.
# FAKE_CLAUDE_KNIP_SCOPE=<dir>: dead-code runs its real JavaScript pass on <dir>.
# FAKE_OPEN_PAGELIB=<pagelib.py>: dead-code runs `pagelib.py open` on its
# report, as an audit told not to open its page might; a refusal is ignored.
# FAKE_CLAUDE_GUARD=1: every audit prints the model-invocation guard's refusal
# and exits 1.
# FAKE_CLAUDE_SNAPSHOT=<dir>: every start copies each multi-repo index under
# $XDG_DATA_HOME/all-audits/multi/ to <dir>/start-<k>.html, k counting from 1.
set -euo pipefail
prompt="${*: -1}"

[ -z "${FAKE_CLAUDE_STARTS:-}" ] || printf '%s\n' "$(printf '%s' "$prompt" | head -1)" >>"$FAKE_CLAUDE_STARTS"

[ -z "${FAKE_CLAUDE_FLAGS:-}" ] || printf '%s\n' "${*:1:$#-1}" >>"$FAKE_CLAUDE_FLAGS"

[ -z "${FAKE_CLAUDE_PROMPTS:-}" ] || printf '%s\n' "$prompt" >>"$FAKE_CLAUDE_PROMPTS"

if [ -n "${FAKE_CLAUDE_SNAPSHOT:-}" ]; then
  mkdir -p "$FAKE_CLAUDE_SNAPSHOT"
  k=$(( $(ls "$FAKE_CLAUDE_SNAPSHOT" | wc -l) + 1 ))
  for page in "$XDG_DATA_HOME"/all-audits/multi/*/index.html; do
    [ ! -f "$page" ] || cp "$page" "$FAKE_CLAUDE_SNAPSHOT/start-$k.html"
  done
fi

echo "ceiling=${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-unset}"

if [ -n "${FAKE_CLAUDE_INFLIGHT:-}" ]; then
  : >"$FAKE_CLAUDE_INFLIGHT/inflight.$$"
  ls "$FAKE_CLAUDE_INFLIGHT" | grep -c '^inflight\.' >>"$FAKE_CLAUDE_INFLIGHT/counts"
  sleep 0.3
  rm -f "$FAKE_CLAUDE_INFLIGHT/inflight.$$"
fi

[ -z "${FAKE_CLAUDE_GUARD:-}" ] || { echo "Skill cannot be used with Skill tool: disable-model-invocation"; exit 1; }

[ -z "${FAKE_CLAUDE_NOOP:-}" ] || exit 0

if [ -n "${FAKE_CLAUDE_PREPASS:-}" ] && ! printf '%s' "$prompt" | grep -q 'write a manifest to'; then
  printf '%s\n' "$FAKE_CLAUDE_PREPASS"
  exit "${FAKE_CLAUDE_PREPASS_EXIT:-0}"
fi

manifest="$(printf '%s' "$prompt" | grep -oP 'write a manifest to \K\S+' || true)"
[ -n "$manifest" ] || exit 0
# After the prepass branch: the prompt's candidate lines would read as a ranking.
echo "prompt=$prompt"

case "$prompt" in
  /dead-code\ *|/domain-drift\ *|/mechanism-audit\ *|/dependencies\ *|/orphan-files\ *|/performance\ *|/comment-audit\ *)
    dir="$(dirname "$manifest")/report"
    mkdir -p "$dir"
    [ -n "${FAKE_CLAUDE_MISSING_REPORT:-}" ] || echo '<html><body>dead-code report</body></html>' >"$dir/report.html"
    mkdir -p "$(dirname "$manifest")"
    [ -z "${FAKE_CLAUDE_FINDINGS_FILE:-}" ] || cp "$FAKE_CLAUDE_FINDINGS_FILE" "$dir/findings.jsonl"
    [ -z "${FAKE_CLAUDE_KNIP_SCOPE:-}" ] || python3 "$(dirname "$(readlink -f "$0")")/../dead-code/audit.py" --knip "$FAKE_CLAUDE_KNIP_SCOPE" --report-dir "$dir" || echo "knip pass exit $?"
    sup=""; [ -z "${FAKE_CLAUDE_SUPPRESSED:-}" ] || sup=", \"suppressed\": $FAKE_CLAUDE_SUPPRESSED"
    printf '{"report_path": "%s/report.html", "count": 1, "headline": "one finding"%s}\n' "$dir" "$sup" >"$manifest"
    [ -z "${FAKE_OPEN_PAGELIB:-}" ] || python3 "$FAKE_OPEN_PAGELIB" open "$dir/report.html" || true
    exit "${FAKE_CLAUDE_EXIT_DEAD_CODE:-0}"
    ;;
  /duplication\ *)
    # FAKE_CLAUDE_CLONE_PERCENT=<n>: a duplication report whose manifest carries
    # numbers.clone_percent. Without it, the silent-process case below.
    [ -n "${FAKE_CLAUDE_CLONE_PERCENT:-}" ] || { echo "see /tmp/unrelated-1234/other.html for context"; exit 0; }
    dir="$(dirname "$manifest")/report"
    mkdir -p "$dir"
    echo '<html><body>duplication report</body></html>' >"$dir/report.html"
    : >"$dir/findings.jsonl"
    printf '{"report_path": "%s/report.html", "count": 0, "headline": "none", "numbers": {"clone_percent": %s}}\n' "$dir" "$FAKE_CLAUDE_CLONE_PERCENT" >"$manifest"
    ;;
  /crap-audit\ *)
    [ -n "${FAKE_CLAUDE_FINDINGS_FILE:-}" ] || { echo "see /tmp/unrelated-1234/other.html for context"; exit 0; }
    dir="$(dirname "$manifest")/report"
    mkdir -p "$dir"
    echo '<html><body>crap report</body></html>' >"$dir/report.html"
    cp "$FAKE_CLAUDE_FINDINGS_FILE" "$dir/findings.jsonl"
    printf '{"report_path": "%s/report.html", "count": 1, "headline": "crap"}\n' "$dir" >"$manifest"
    ;;
  /mutation-audit\ *)
    dir="$(dirname "$manifest")/report"
    mkdir -p "$dir"
    echo '<html><body>mutation report</body></html>' >"$dir/report.html"
    # FAKE_CLAUDE_RENDEZVOUS=<dir>: mark this module started, wait up to 2s
    # for another module's mark, and write <dir>/overlap if one shows up: two
    # modules were in flight at once.
    if [ -n "${FAKE_CLAUDE_RENDEZVOUS:-}" ]; then
      mark="$FAKE_CLAUDE_RENDEZVOUS/started.$$"
      : >"$mark"
      for _ in $(seq 20); do
        [ "$(ls "$FAKE_CLAUDE_RENDEZVOUS" | grep -c '^started\.')" -lt 2 ] || { : >"$FAKE_CLAUDE_RENDEZVOUS/overlap"; break; }
        sleep 0.1
      done
      rm -f "$mark"
    fi
    [ -n "${FAKE_CLAUDE_NO_FINDINGS_LOG:-}" ] || : >"$dir/findings.jsonl"
    if [ -n "${FAKE_CLAUDE_INCONCLUSIVE:-}" ]; then
      printf '{"report_path": "%s/report.html", "count": 0, "headline": "inconclusive", "inconclusive": "%s"}\n' "$dir" "$FAKE_CLAUDE_INCONCLUSIVE" >"$manifest"
    else
      printf '{"report_path": "%s/report.html", "count": 0, "headline": "no survivors"}\n' "$dir" >"$manifest"
    fi
    exit "${FAKE_CLAUDE_EXIT_MUTATION:-0}"
    ;;
  *)
    # Every other audit: no manifest, the crashed/silent-process case. The
    # stray .html path lands in its log, where a log-grepping collector would
    # wrongly pick it up.
    echo "see /tmp/unrelated-1234/other.html for context"
    ;;
esac
