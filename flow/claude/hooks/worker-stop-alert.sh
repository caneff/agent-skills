#!/usr/bin/env bash
# Stop hook: tell the controller when a worker stops without reporting.
#
# Contract: read the Stop event JSON on stdin. The session is a worker when its
# transcript opens with an `/implement` or `/implement-spec` brief carrying
# `--controller "<name>"`. A turn starts at a human prompt or a peer message
# from the controller (a message from any other session, such as a worker this
# worker dispatched, starts none). The worker has reported when, after that
# turn start, a SendMessage to the controller came back with `success: true`.
# A stop while something launched this turn — or an earlier turn, with
# liveness evidence since this turn's start, or a background shell launched
# since the previous turn began that a process is still writing the output of
# (#2226) — is still out is a wait, not a finish. A subagent is "handed back" in one of three shapes: an
# `.origin.senderTaskId` peer message (an anonymous `Agent` call's
# hand-back), a `<task-id>...</task-id>` tag (a task-notification), or a
# named teammate's plain-text `<teammate-message teammate_id="...">` reply
# — that last shape carries no `origin` at all, and its launch id is
# qualified (`name@session-...`) where the reply's `teammate_id` is bare, so
# matching strips the `@session-...` suffix before comparing. A background
# shell and a Monitor task are out on the same footing, and end only at a
# status-bearing task-notification, a `TaskStop`, or a Monitor timeout
# notification (`<event>[Monitor timed out — re-arm if needed.]</event>`,
# statusless but a finish, not a touch). Also not a silent stop: a worker
# that reported and has done nothing since — an inbound controller message
# starts a turn, so a controller closing its own loop (`merged, sha X`)
# otherwise manufactures an alert on that worker's next stop. Two more waits
# (#1960): a subagent's interim notice (`completed`, summary "is waiting on
# its own background work") is not its hand-back, and a worker whose last
# delivered send is an open request ("ready for seam", a question) that the
# controller has only held ("wait: ... you're next") is waiting for its "go".
# Two more (#2226): a controller that promised to write again and said to stay
# idle is waited on, and one that said the PR is merged and told the worker to
# stop is owed no further report.
# Three more rules (#1945). A worker whose own dispatched workers are alive is
# waiting, not stopped: each `agent:` line of an `implement-dispatch` report
# in the transcript names one, and a name still in `herdr agent list` is live
# (an unreadable list names nobody, so the stop is judged silent). At most one
# alert is sent per turn, whatever the stops in it. And controller `drain` is
# no session (drain watches the pane itself): the hook logs one line per
# session saying so and attempts no delivery. What it does instead, for a
# heavy `/implement` worker only, is hold a silent stop once per session: no
# `job-run` job alive in its workspace, no open PR on its branch and a ticket of
# its brief open means it stopped on something nobody reads, so it is pointed at
# the rule for a `drain` worker (`hold_without_pr`, #2220;
# docs/research/2026-12-02-why-workers-stop-before-the-pr.md). A worker someone
# has typed to since its brief is read, and never held. A `gh`, git or job
# lookup that fails holds nobody: it is logged, and drain's idle grace is the
# backstop.
# Otherwise send one line to the controller's inbox socket as a peer message
# (#1946; `worker_alert_send_peer` holds the protocol), never typed into its
# pane, where it landed inside Chris's draft. The hook writes the frame
# itself, so the auto-mode classifier never sees it. One alert per stop: every
# attempt is logged to ~/.claude/worker-stop-alerts.log keyed by session
# and the transcript's last entry (plus the turn's id), and a logged stop
# never alerts again.
# Sourced parts: worker-stop-transcript-lib.sh (brief, turn start, reported),
# worker-stop-outstanding-lib.sh (what makes a stop a wait) and
# worker-stop-drain-lib.sh (`hold_without_pr`). This file reads the event,
# guards, and sends.
# Always exit 0 — a hook failure must never block the worker's own stop. Only
# `hold_without_pr`'s decision on stdout holds one.

set -u

# Through the symlink: settings.json calls this hook by its repo path, and a
# link to it (older installs made one) must still find the lib beside the
# target, or every stop logs lib-missing.
hook_dir="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
log="$HOME/.claude/worker-stop-alerts.log"
lib_missing() { # <what's wrong> -> logs and exits 0, no lib functions required
  mkdir -p "$(dirname "$log")"
  printf '%s\t%s\tnot-sent\t%s\n' "$(date -u +%FT%TZ)" "lib-missing" "$1" >> "$log"
  exit 0
}
# A missing lib (an installed hook whose sibling was never deployed) must not
# join the "not a worker transcript" exit 0 below via a bare command-not-found
# on stderr — that is exactly the silent-exit-0 hazard the shared lib
# exists to fix, one layer up. Logged so a run of missing alerts has a
# trace to find.
source "$hook_dir/worker-alert-lib.sh" 2>/dev/null || \
  lib_missing "missing $hook_dir/worker-alert-lib.sh — hook cannot resolve a controller"
# A lib that parses but is missing a symbol this hook calls (truncated, or
# mid-edit skew between the symlinked hook and its sibling) passes the
# `source` above; every worker_alert_* call after it is then
# command-not-found under `set -u` alone (no `-e`), silently reaching the
# same "not a worker transcript" exit 0 — including the log line itself,
# since worker_alert_logline can be exactly the missing symbol. Checked here
# with `lib_missing`, which needs none of them.
for fn in worker_alert_read_brief worker_alert_resolve_session worker_alert_logline \
          worker_alert_worker_agent_name \
          worker_alert_resolve_controller worker_alert_send_peer \
          worker_alert_current_controller worker_alert_deliver; do
  declare -F "$fn" >/dev/null || lib_missing "$hook_dir/worker-alert-lib.sh loaded but does not define $fn"
done

# The hook's own parts, sourced and checked the same way as the shared lib.
for part in transcript outstanding drain; do
  source "$hook_dir/worker-stop-$part-lib.sh" 2>/dev/null || \
    lib_missing "$hook_dir/worker-stop-$part-lib.sh is missing or failed to load — hook cannot judge a stop"
done
for need in transcript:worker_stop_entries outstanding:worker_stop_writers \
            outstanding:worker_stop_live_workers drain:hold_without_pr; do
  declare -F "${need#*:}" >/dev/null \
    || lib_missing "$hook_dir/worker-stop-${need%:*}-lib.sh loaded but does not define ${need#*:}"
done
for need in transcript:worker_stop_jq_turn outstanding:worker_stop_jq_outstanding; do
  var=${need#*:}
  [ -n "${!var:-}" ] \
    || lib_missing "$hook_dir/worker-stop-${need%:*}-lib.sh loaded but does not set $var"
done

event="$(cat)"

jq -e '.stop_hook_active != true' >/dev/null 2>&1 <<<"$event" || exit 0
transcript="$(jq -r '.transcript_path // ""' <<<"$event" 2>/dev/null)"
session="$(jq -r '.session_id // ""' <<<"$event" 2>/dev/null)"
[ -r "$transcript" ] || exit 0

# The brief: ticket number and controller name, or nothing for a non-worker.
IFS=$'\t' read -r n controller tickets tier < <(worker_alert_read_brief "$transcript")
[ -n "${controller:-}" ] || exit 0

# The brief carries the controller's herdr agent name; a compliant worker
# resolves that to a session name or socket before sending, so matching
# on the brief's literal alone can miss a delivered report. Resolve the
# same two hops `resolve-controller` does, but keep matching the brief's
# own literal too: nothing here requires a worker to route through
# `resolve-controller` first. (`worker_alert_resolve_controller`'s comment
# holds the hops and why a nameless record counts.)
controller="$(worker_alert_current_controller "$transcript" "$controller")"

# `drain` is no session: drain's briefs name it on purpose and drain watches
# the pane itself (its idle grace and wall clock, `drain`), so there
# is nobody to alert and no socket to look up (#1945). Logged once per session,
# so the log says why and does not fill with a `not-sent` per stop. A heavy
# ticket worker is judged on, for `hold_without_pr`; a light one lands with no
# PR, and a spec run's blockers are other tickets and Chris's merges, which
# being asked again does not move.
if [ "$controller" = drain ]; then
  dkey="$session"$'\t'"drain"
  grep -qF -- "$dkey"$'\t' "$log" 2>/dev/null \
    || worker_alert_logline "$log" "$dkey" skipped "controller drain: drain watches the pane, so no alert is sent"
  [ "$tier" = heavy ] || exit 0
  names=() sockets=()
else
  worker_alert_resolve_controller "$controller"
fi

writers="$(worker_stop_writers)"

# The verdict for this stop: `reported`, `waiting` on a subagent, or `silent`,
# plus the transcript's last entry as the stop's key. `$c` is the brief's
# literal controller value (a herdr agent name or an already-live session
# name), `$names` every resolved session name and `$socks` every resolved
# `uds:` address — a report is counted against any of them, since nothing
# here requires a worker to have resolved before sending.
IFS=$'\t' read -r verdict stop turn < <(worker_stop_entries | jq -r --arg c "$controller" \
  --argjson names "$(jq -nc '$ARGS.positional' --args -- ${names[@]+"${names[@]}"})" \
  --argjson socks "$(jq -nc '$ARGS.positional' --args -- ${sockets[@]+"${sockets[@]}"})" \
  --arg writers "$writers" "$worker_stop_jq_turn$worker_stop_jq_outstanding"'
  | (if ($delivered | length) > 0 then "reported"
     elif $reported_at != null and ($since_report | length) == 0 then "reported"
     elif (($unresolved | length) + ($unfinished | length)) > 0 then "waiting"
     elif $holding or $promised then "waiting"
     elif $released then "reported"
     elif $attended then "attended"
     else "silent" end) as $verdict
  | "\($verdict)\t\(last.uuid // "line \(length)")\t\($all[$start].value.uuid // "line \($start)")"')
[ "${verdict:-}" = "silent" ] || exit 0

if [ "$controller" = drain ]; then
  hold_without_pr
  exit 0
fi

# One alert per stop: a stop already in the log never alerts again.
key="$session"$'\t'"$stop"
grep -qF -- "$key"$'\t' "$log" 2>/dev/null && exit 0

# And one per turn (#1945): a turn that already sent its alert stays quiet for
# its later stops, a backstop against any misread that leaves several stops
# in one turn. Only a `sent` line counts, so a delivery that failed is tried
# again at the next stop. The turn is the id of the entry that started it,
# the fourth field of the log line (date, session, stop, turn, status, text).
awk -F'\t' -v s="$session" -v t="turn=$turn" '$2 == s && $4 == t && $5 == "sent" { f = 1 } END { exit !f }' \
  "$log" 2>/dev/null && exit 0

worker_stop_live_workers && exit 0

# The delivery below ends by a 9 s deadline, measured from here. The
# controller resolution above already spent up to its own 2 s budget, the /proc
# listing up to 1 s and the dispatched-worker check up to another 2 s, on the
# same 15 s hook timeout; this deadline has to leave room for all three whether
# or not the stop turned out silent.
deadline=$((SECONDS + 9))

worker_agent="$(worker_alert_worker_agent_name)"
alert="[worker-stop-alert] worker #$n stopped without reporting to $controller (herdr agent $worker_agent)"

worker_alert_deliver "$log" "$key"$'\t'"turn=$turn" "$controller" "$alert" "$deadline"
exit 0
