# Between phases

A phase boundary is where one phase of the work has ended and the next has not
started: a plan is settled, a spec is published, a ticket has landed. Choose
the move there, not mid-phase.

## Order of moves

Take the first move that fits:

1. **Continue** in this session, while it has room for the next phase.
2. **`/clear`**, when files, tickets and commits already hold everything the
   next phase needs.
3. **`/handoff`**, when the next phase needs something only this session holds.
4. **A subagent**, when the next phase is a bounded job and its report is all
   this session needs back.
5. **`/compact`**, last: when none of the above fits.

Every move but continue leaves context behind: the next phase starts from a
lossy summary of this session, or, after `/clear`, from no summary at all. Each
move needs a reason to beat the one above it.
