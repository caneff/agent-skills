# What a SubagentStop block does to a subagent (#2978)

Probed 2026-12-20 on Claude Code 2.1.347, 2.1.349 and 2.1.353 with `haiku`
subagents.

## Result

| How the subagent stops | 2.1.347, 2.1.349 | 2.1.353 |
| --- | --- | --- |
| `SubagentHandback` | The report is delivered, then `SubagentStop` fires with an empty `last_assistant_message`. A block does nothing: no further turn. | `SubagentStop` fires before delivery, and `last_assistant_message` is the report. A block withholds it (`"success": false`, "Your report wasn't delivered because a SubagentStop hook blocked it", then the reason) and the subagent takes another turn. |
| Plain end of turn, no hand-back | A block gives another turn. | A block gives another turn. |

The live check of #2907 that #2978 reports ran on 2.1.347: the hand-back row of
the older column. Only the three versions above were probed: 2.1.350 to
2.1.352 were not installed, and 2.1.345, 2.1.346 and 2.1.348 were not run, so
the version that changed the behaviour is somewhere after 2.1.349. The hook
does not check the version.
So `flow/claude/hooks/subagent-stop-hold.py` needs no other way to reach the
worker on 2.1.353, and the controller has nothing to do for it.

Two things seen on the way:

- The second stop after a block carries `stop_hook_active: true`, on a second
  hand-back too, and that one is delivered.
- A subagent that ends a turn in plain text also gets the harness's own
  `[handback-send-enforce]` reminder. One told not to hand back ends with no
  report delivered, and the caller is told to ask for it by `SendMessage`.

## How it was probed

Interactive session, 2.1.353, the installed hook unchanged: a throwaway run
(`runfile.py start` on an empty scratch repo), two background `haiku` agents
registered on it with `runfile.py clump` while each slept, one ending through
`SubagentHandback` and one in plain text. Both were told to append
`sent back` to a file if sent back. Both did, and each left a `.silent` mark.

Headless, all three versions (the old binaries under
`~/.local/share/claude/versions/`): `claude -p --permission-mode auto
--settings <file>`, the settings file adding a `SubagentStop` hook that logs
its event and blocks once per agent, and a prompt that makes one `haiku`
`Agent` call. The hand-back and plain-stop cases are separate runs.

A `PreToolUse` hook matching `SubagentHandback` can also deny the call with a
reason, after which the subagent keeps working (2.1.353). It is not used.
