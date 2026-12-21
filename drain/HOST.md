# A lost host session

The contract's lost-host rule, read when a host session is gone mid-bundle (`drain/CONTRACT.md`).

**A lost host session** is started again, once per bundle's wait. A host that is gone while its
bundle has no PR and no live work is no failed build the first time: `drain` ensures the host
again, resuming the session id recorded for it (`claude --resume <id>` for `<repo-short>-host`,
kept under the log directory as `host-<owner>__<repo>.session`; `agy --conversation <id>` for
`<repo-short>-host-agy`, kept as `host-<owner>__<repo>-agy.session`, written whenever drain
finds or starts the host) and starting a fresh one in the same pane only when that session cannot
be resumed, then prompts it with the run file `drain-<repo>-<anchor>` to resume from (`runfile.py
resume` — using `SendMessage` on `claude`, or `send_message` with `conversationId` on `agy`)
and, for a worker that died with the old session, the prompt that worker first had (kept as
`<repo>-drain-<repo>-<anchor>.prompt`), to start again with no isolation (`Workspace: "inherit"` on
`agy`, preserving `--backend agy --subagent-branch`) in the dead worker's kept worktree, which
holds `implement-<n>` and its commits (a new isolation worktree cannot check out a branch
another worktree holds). A first prompt that was not kept, or a run file that cannot be
read, is said in that prompt and the host starts nothing. A spec parent's host (on `claude`) is
handed the spec run's brief again as a resumed run. It says `restarted:`, lists the restart under
`What was tried:`, restarts the grace, and waits on. A host still there is never replaced: it is prompted
as above. Gone again after that is a failed build. A herdr that cannot start the host (or a
missing `agy` precondition) stops the drain.
