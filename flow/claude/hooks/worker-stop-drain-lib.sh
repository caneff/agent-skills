# shellcheck shell=bash
# Sourced by worker-stop-alert.sh: the `drain` hold. `hold_without_pr`
# reads the hook's $session, $log, $event, $n, $tickets and $hook_dir.

# Holds a silent stop of a drain worker whose PR is not up, once per session
# (#2220). It reads what drain's `wait_for_worker` reads to call an idle
# worker stalled: the open PR, every ticket of the bundle, and drain's own
# `live_job`, since a `job-run` job outlives the background shell that launched
# it and the transcript alone reads its worker as silent. The mark goes in the
# log before the decision goes out, so a log that cannot be written holds nobody
# rather than looping. The message points at the rule:
# implement/references/controller-variants.md is its home.
hold_without_pr() {
  local key="$session"$'\t'"no-pr" cwd ws branch job prs state open t
  grep -qF -- "$key"$'\t'"held" "$log" 2>/dev/null && return 0
  not_checked() { worker_alert_logline "$log" "$key" not-checked "#$n: $1"; }
  cwd="$(jq -r '.cwd // ""' <<<"$event" 2>/dev/null)"
  ws="$([ -d "$cwd" ] && git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)"
  branch="$([ -n "$ws" ] && git -C "$ws" branch --show-current 2>/dev/null)"
  [[ "$branch" == implement-* ]] || { not_checked "cwd '$cwd' is on branch '$branch', not a worker's"; return 0; }
  job="$(timeout 3 python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1])
import drain
print(drain.live_job(sys.argv[2]) or "")' "$hook_dir/../../../drain" "$ws" 2>/dev/null)" \
    || { not_checked "live jobs could not be read"; return 0; }
  [ -z "$job" ] || return 0
  # timeout-status: anything but a count is reported as not checked.
  prs="$(cd "$cwd" && timeout 3 gh pr list --head "$branch" --state open --json number --jq length 2>/dev/null)"
  [[ "$prs" =~ ^[0-9]+$ ]] || { not_checked "the PRs of $branch could not be read"; return 0; }
  [ "$prs" = 0 ] || return 0
  open=""
  for t in $tickets; do
    # timeout-status: anything but OPEN or CLOSED is reported as not checked.
    state="$(cd "$cwd" && timeout 3 gh issue view "$t" --json state --jq .state 2>/dev/null)"
    case "$state" in
      OPEN) open="$t"; break ;;
      CLOSED) ;;
      *) not_checked "the state of #$t could not be read"; return 0 ;;
    esac
  done
  [ -n "$open" ] || return 0
  worker_alert_logline "$log" "$key" held "#$n: stopped with nothing running and no open PR on $branch" || return 0
  jq -nc --arg r "You are stopping with nothing running, no open PR on $branch and #$open open. Your controller is drain, so nobody answers a question left in this pane. Read the paragraph that starts 'A controller named drain is no session' in ~/.agents/skills/implement/references/controller-variants.md and act on it now: it says which stops you decide yourself and finish with a PR, and which end with no PR. You are sent back once only." \
    '{decision:"block", reason:$r}'
}
