#!/usr/bin/env bash
# PreToolUse hook on SendMessage: refuse a worker's send to the brief's
# controller literal when `resolve-controller` names a different session
# (#2050). The literal may be a herdr agent name, which SendMessage rejects:
# the send fails, or the report is lost (implement/SKILL.md § Control).
#
# Contract: read the PreToolUse event JSON on stdin. Which sessions are
# workers, and which controller name stands, is `worker_alert_read_send`'s to
# say. Only a `to` that is that name (with or without SendMessage's ` [ref]`)
# is checked, with `resolve-controller "<name>"` run in the event's cwd.
# Exit 0 printing another name: deny, naming it. Printing the same: allow.
# The hook never rewrites `tool_input.to`. It never blocks on its own
# failure: a missing lib, an unusable cwd, a non-zero `resolve-controller` or
# an empty answer allows the send, and worker-send-alert.sh still reports a
# send that then fails. Every denial and every unchecked send is logged to
# ~/.claude/worker-send-refusals.log. Always exit 0.

set -u

hook_dir="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
log="$HOME/.claude/worker-send-refusals.log"
note() { mkdir -p "$(dirname "$log")"; printf '%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$1" "$2" >> "$log"; }
lib_missing() { note "lib-missing" "$1; the send passes unchecked"; exit 0; }
# shellcheck source=worker-alert-lib.sh
source "$hook_dir/worker-alert-lib.sh" 2>/dev/null || lib_missing "missing $hook_dir/worker-alert-lib.sh"
for fn in worker_alert_read_brief worker_alert_current_controller worker_alert_read_send \
          worker_alert_is_controller_target; do
  declare -F "$fn" >/dev/null || lib_missing "$hook_dir/worker-alert-lib.sh does not define $fn"
done

event="$(cat)"

IFS=$'\t' read -r _ controller to < <(worker_alert_read_send "$event")
[ -n "${to:-}" ] || exit 0
# `names` and `sockets` are unset here, so only the literal matches.
worker_alert_is_controller_target "$to" "$controller" || exit 0

# In the worker's workspace, where resolve-controller answers first with the
# controller dispatch recorded for it (#1980).
cwd="$(jq -r '.cwd // ""' <<<"$event" 2>/dev/null)"
if [ -z "$cwd" ] || ! cd "$cwd" 2>/dev/null; then
  note "not-checked" "cannot enter the event cwd '$cwd'; the send to $to passes unchecked"
  exit 0
fi
# Longer than resolve-controller's own bounds (a 10 s herdr query, then a 3 s
# socket connect); the registered hook timeout also covers the transcript read.
resolved="$(timeout 15 resolve-controller "$controller" 2>/dev/null)"
rc=$?
if [ "$rc" != 0 ] || [ -z "$resolved" ]; then
  note "not-checked" "resolve-controller \"$controller\": exit $rc, answer '$resolved'; the send to $to passes unchecked"
  exit 0
fi
[ "$resolved" != "$controller" ] || exit 0

note "refused" "send to $to refused; resolve-controller \"$controller\" printed $resolved"
jq -nc --arg r "send to \"$resolved\" instead; resolve-controller \"$controller\" printed it. \"$controller\" is the brief's controller name, which SendMessage may not reach (implement/SKILL.md § Control)." \
  '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
exit 0
