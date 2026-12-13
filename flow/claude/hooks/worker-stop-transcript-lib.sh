# shellcheck shell=bash
# Sourced by worker-stop-alert.sh: the transcript reader. Where this turn
# started and whether the worker reported since; the brief itself is read by
# worker_alert_read_brief (worker-alert-lib.sh). `worker_stop_entries` reads
# the hook's $transcript. The jq text
# is the head of one program; worker-stop-outstanding-lib.sh and the hook's
# verdict follow it.

# Transcript entries, skipping any line that does not parse (a line the
# harness is still writing).
worker_stop_entries() { jq -nc '[inputs | fromjson? | objects]' -R "$transcript" 2>/dev/null; }

# shellcheck disable=SC2016 # jq variables, not shell ones
worker_stop_jq_turn='
  # A peer message starts a turn only when the brief'"'"'s controller sent it: a
  # worker that dispatches workers of its own hears from them, and each of
  # those would otherwise start a turn owing the controller a report (#1945).
  # The sender is `.origin.from` (a `uds:` address) and `.origin.name`; both
  # are matched against what `worker_alert_resolve_controller` resolved, the
  # same names and sockets a report is matched against. A peer message
  # carrying neither is attributable to no one, so it starts no turn.
  def from_controller: (.origin.from | IN($socks[])) or (.origin.name | IN($c, $names[]));
  # A sub-worker'"'"'s own stop alert (once typed into this pane as a human
  # prompt, now a peer message) is that worker'"'"'s report to us, not a turn we
  # owe the controller.
  def msg_text: .message.content
      | if type == "string" then . else ([.[]? | .text? // empty] | join("")) end;
  def worker_alert: msg_text | startswith("[worker-stop-alert]");
  # A subagent'"'"'s interim task-notification: status `completed`, but the
  # agent is itself waiting on background work and delivers its report later
  # under the same task-id (#1960). Evidence it is alive, never a return.
  def interim: strings | test("<summary>[^<]*is waiting on its own background work");
  to_entries as $all
  | ($all | map(select(.value.type == "user"
      and ((.value.origin.kind == "human" and (.value | worker_alert | not))
           or (.value.origin.kind == "peer" and .value.origin.handback != true
               and (.value | from_controller)))))
   | map(.key)) as $starts
  # Under drain the whole session is one turn: the only later starter is
  # drain'"'"'s own prompt, which ends nothing the worker launched before it.
  | (if $c == "drain" then $starts[0] else $starts[-1] end // 0) as $start
  # Where the turn before this one began.
  | (if $c == "drain" then $start else $starts[-2] // 0 end) as $prev
  | .[($start + 1):] as $after
  | [$all[] | select(.value.type == "assistant") | .value.message.content[]?
      | select(.type == "tool_use" and .name == "SendMessage")
      | select(.input.to | strings | . as $to
          | any(($c, $names[]); . as $nm | $to == $nm or ($to | startswith($nm + " [")))
            or IN($socks[]))
      | .id] as $sends
  # Every delivered report, by its position in the transcript.
  | [$all[] | select(.value.type == "user" and (.value.toolUseResult | type) == "object"
        and .value.toolUseResult.success == true)
      | select([.value.message.content[]? | select(.type == "tool_result")
                | .tool_use_id | select(IN($sends[]))] | length > 0)
      | .key] as $reports
  | [$reports[] | select(. > $start)] as $delivered
  # An inbound controller message starts a turn, so a controller closing a loop
  # (`merged, sha X`) used to manufacture an alert on the next stop. A
  # report still stands while nothing has happened since it: any tool
  # call or tool result after the last delivered report is work that owes
  # the controller a new one.
  | ($reports | last) as $reported_at
  | [$all[] | select($reported_at != null and .key > $reported_at)
      | select((.value.type == "assistant"
                and ([.value.message.content[]? | select(.type == "tool_use")] | length > 0))
               or (.value.toolUseResult != null))] as $since_report
'
