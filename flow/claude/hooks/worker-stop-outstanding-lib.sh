# shellcheck shell=bash
# Sourced by worker-stop-alert.sh: the outstanding-work judge. What makes a
# stop with nothing sent a wait: subagents, background shells, Monitors, live
# dispatched workers and the controller's "wait". `worker_stop_live_workers`
# reads the hook's $transcript.

# Files some process holds open for writing among the harness's task outputs
# (#2226): a running background shell holds its own one so. Read off /proc; a
# reader of the file is not counted. A listing that fails or is cut short by the
# timeout names fewer files, never more, so it errs toward an alert. Narrowed to
# task outputs first: every open file of the box overflows one argument.
worker_stop_writers() { # -> the task outputs some process holds open for writing
  timeout 1 find /proc/[0-9]*/fd -maxdepth 1 -perm -u+w -printf '%l\n' 2>/dev/null \
    | grep '/tasks/[^/]*\.output$' | sort -u
}

# The middle of the jq program worker-stop-transcript-lib.sh begins.
# shellcheck disable=SC2016 # jq variables, not shell ones
worker_stop_jq_outstanding='
  # Holding for the controller (#1960): the last delivered send is an open
  # request (it opens with "ready for seam" or ends in "?") and the latest
  # turn-starting message since, from the controller or a human prompt, is a
  # hold ("wait: ... you'"'"'re next"). Ending the turn then is waiting for the
  # promised "go" or ruling. No message since, or any other one (a "go", a
  # ruling, a human prompt), means the request was answered or never held,
  # and a stop with nothing sent is silent.
  | ([$all[] | select(.key == $reported_at) | .value.message.content[]?
      | select(.type == "tool_result") | .tool_use_id | select(IN($sends[]))]
      | first) as $last_id
  | ([$all[] | .value | select(.type == "assistant") | .message.content[]?
      | select(.type == "tool_use" and .id == $last_id)
      | .input.message | if type == "string" then . else tojson end]
      | first // "") as $last_sent
  | ([$all[] | select(.key > $reported_at)
      | .value | select(.type == "user"
          and ((.origin.kind == "human" and (worker_alert | not))
               or (.origin.kind == "peer" and .origin.handback != true
                   and from_controller)))
      | msg_text] | last // "") as $last_starter
  | ($last_id != null
      and ($last_sent | test("^\\s*ready for seam|\\?\\s*$"; "i"))
      and ($last_starter | test("^\\s*(wait|hold)\\s*:"; "i"))
      and ($last_starter | test("\\bgo\\b"; "i") | not)) as $holding
  # Two more things the controller says that make a stop with nothing sent no
  # news to it (#2226), each read off the latest turn-starting message since the
  # last delivered report. It promised to write again and said to wait for that
  # ("When I tell you #1051 has landed, ... Until then, stay idle"). Or it
  # released the worker: the PR is merged and, opening a sentence, "go idle" or
  # "end your turn", so a check before going idle owes no report.
  | ($reported_at != null
      and ($last_starter | test("\\bwhen I tell you\\b"; "i"))
      and ($last_starter | test("\\buntil then, stay idle\\b"; "i"))) as $promised
  | ($reported_at != null
      and ($last_starter | test("\\bmerged (as|into)\\b"; "i"))
      and ($last_starter | test("(^|[.;!>]\\s+)(go idle|end your turn)\\b"; "i"))) as $released
  # Under drain, a human prompt that is not drain'"'"'s own (`nudge_text` in
  # drain) is someone at the pane, who reads the answer (#2220).
  | ($c == "drain" and any($all[] | select(.key > $start) | .value;
      .type == "user" and .origin.kind == "human"
      and (msg_text | startswith("Unattended drain, no controller:") | not))) as $attended
  # Liveness evidence: a launch from an earlier turn counts as out only
  # if something since the start of this turn names its id — a tool call
  # by the worker whose task_id, shell_id, agentId or `to` is that id (a
  # `BashOutput`/`TaskOutput` poll, a `SendMessage` to the subagent), or a
  # task-notification carrying it without a `<status>` (a Monitor event). A message that arrives while a
  # job is out restarts the turn but not the evidence, so an id nothing has
  # touched since is treated as abandoned, not carried: 45% of launches
  # never emit a terminal notification (docs/research/
  # 2026-09-19-background-task-terminal-states.md), and carrying every one
  # would hold the verdict at `waiting` for the rest of the session. Returns
  # and finishes are read over the whole transcript; an id ends wherever it
  # ends. A launch this turn needs no evidence.
  # A probe counts only once it has an answer: a poll the classifier denied,
  # or one that errored, is a call and not evidence of life.
  | [$after[] | select(.type == "user") | .message.content | arrays[]
      | select(.type == "tool_result" and .is_error != true) | .tool_use_id] as $answered
  # A Monitor timeout notification (exactly `<event>[Monitor timed out —
  # re-arm if needed.]</event>`, no `<status>`) is the monitor stopping, not
  # a tick: it reads a finish, not a touch, or the launch it names stays
  # outstanding across every later turn. Matched on the literal marker
  # inside `<event>`, not a bare substring test, so a monitor whose own
  # tailed output happens to mention "Monitor timed out" in free text is
  # not misread as its own end.
  | [$all[] | .value | select(.type == "user" and .origin.kind == "task-notification")
      | .message.content | strings | select(test("<status>") | not)
      | select(test("<event>\\[Monitor timed out — re-arm if needed\\.\\]</event>"))
      | scan("<task-id>([^<]+)</task-id>")[0]] as $timed_out
  # A background shell still writing its output file is alive with no poll
  # (#2226). Only one launched since the previous turn began: a shell that stays
  # up for good, such as a dev server, is carried across one message, not every
  # later one. The path is the launch result'"'"'s own field, or its text where
  # the harness writes no field.
  | ($writers | split("\n")) as $open
  | [$all[] | select(.key > $prev) | .value | select(.type == "user")
      | (.toolUseResult | objects) as $r
      | ($r.backgroundTaskId | strings) as $id
      | ($r.backgroundOutputPath
         // (.message.content | arrays[] | select(.type == "tool_result") | .content
             | if type == "string" then . else ([.[]? | .text? // empty] | join("")) end
             | capture("Output is being written to: (?<f>\\S+?\\.output)") | .f))
      | select(IN($open[])) | $id] as $held
  | ([$after[] | select(.type == "assistant") | .message.content[]?
        | select(.type == "tool_use" and (.id | IN($answered[]))) | .input | objects
        | (.task_id, .shell_id, .bash_id, .agentId, .agent_id, .to) | strings]
     + [$after[] | select(.type == "user" and .origin.kind == "task-notification")
        | .message.content | strings | select((test("<status>") | not) or interim)
        | scan("<task-id>([^<]+)</task-id>")[0]
        | select(IN($timed_out[]) | not)]
     + $held) as $touched
  # An id is compared whole, in the fields that name a task or an agent, and
  # never searched for inside free text: an id that merely appears in a
  # command, a written file or a peer message is not evidence of life.
  | def alive: [., sub("@session-[^@]*$"; "")] | any(.[]; IN($touched[]));
  def outstanding($launches; $now): [$launches[] | select(IN($now[]) or alive)] | unique;
  [$all[] | .value | select(.type == "user") | .toolUseResult? | objects
      | select(.status == "async_launched" or .status == "teammate_spawned")
      | (.agentId // .agent_id) | select(strings)] as $launched_all
  | [$after[] | .toolUseResult? | objects
      | select(.status == "async_launched" or .status == "teammate_spawned")
      | (.agentId // .agent_id) | select(strings)] as $launched_now
  | [$all[] | .value | select(.type == "user") | (.origin.senderTaskId // empty),
      (.message.content | select(interim | not) | strings | scan("<task-id>([^<]+)</task-id>")[0]),
      (.message.content | strings | scan("<teammate-message teammate_id=\"([^\"]+)\"")[0])] as $returned
  | [$all[] | .value | select(.type == "user") | .toolUseResult? | objects
      | (.backgroundTaskId // .taskId) | select(strings)] as $tasks_all
  | [$after[] | .toolUseResult? | objects
      | (.backgroundTaskId // .taskId) | select(strings)] as $tasks_now
  | [($all[] | .value | select(.type == "user") | .message.content | strings
       | select(test("<status>")) | scan("<task-id>([^<]+)</task-id>")[0]),
     $timed_out[],
     ($all[] | .value | select(.type == "assistant") | .message.content[]?
       | select(.type == "tool_use" and .name == "TaskStop")
       | (.input.task_id // .input.shell_id) | select(strings))] as $finished
  | outstanding($tasks_all; $tasks_now) as $tasks
  | ($tasks - $finished) as $unfinished
  # A teammate launch id is qualified (name@session-...); its reply id is
  # bare. Neither form appearing in $returned (both survive the set
  # difference, so the length is 2) means this launch is still unresolved.
  | outstanding($launched_all; $launched_now) as $launched
  | [$launched[] | select(([., sub("@session-[^@]*$"; "")] - $returned | length) == 2)] as $unresolved
'

# True when a worker this transcript's session dispatched is still alive.
# A worker waiting on workers it dispatched through herdr is waiting, not
# stopped (#1945): every `agent:` line of an `implement-dispatch` report in
# this transcript names one, and an agent still in `herdr agent list` is
# alive (merge-cleanup closes its pane when it lands). A list that cannot be
# read names nobody alive, so the stop is judged as it was before: silent.
# The report is read as text from any tool result, not only a `stdout`
# object: a dispatch that exited non-zero is saved as an `Error: Exit code N`
# string, and a controller's own loop may prefix each line with `[<n>] `
# (both shapes in the #1945 evidence transcript). Only lines that mention
# `dispatched #` are parsed at all, so the scan stays cheap on a big
# transcript.
worker_stop_live_workers() {
  local dispatched live
  dispatched="$(grep -F 'dispatched #' "$transcript" 2>/dev/null | jq -Rr 'fromjson? | objects
    | select(.type == "user") | .message.content | arrays[] | select(.type == "tool_result")
    | .content | if type == "string" then . else ([.[]? | .text? // empty] | join("\n")) end
    | select(test("(^|\n)(\\[[0-9]+\\] )?dispatched #"))
    | split("\n")[] | capture("^(\\[[0-9]+\\] )?agent:\\s+(?<a>\\S+)\\s*$") | .a' 2>/dev/null)"
  if [ -n "$dispatched" ]; then
    # timeout-status: an empty list reads as no live worker, which errs toward an alert.
    live="$(timeout 2 herdr agent list 2>/dev/null | jq -r '.result.agents[]? | .name // empty' 2>/dev/null)"
    [ -n "$live" ] && grep -qxFf <(printf '%s\n' "$dispatched") <<<"$live" && return 0
  fi
  return 1
}
