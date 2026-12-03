# Why `/implement` workers stop before the PR (#2220)

Read 2026-12-02 from the session transcripts under `~/.claude/projects/`, for
every case #2151 names. Times are UTC. The oldest transcripts are deleted after
about 30 days, so the rows below are the record.

**Answer.** No named worker stopped between the review wave or the seam and the
PR. Of the 12 named cases, three had stopped on something only Chris could
answer (#1946, #1342, spec #1074), and nobody reads a `drain` worker's pane.
Seven were waiting on work that was running, or had reported already. One hit a
usage limit, and one left no transcript. All three of the real stops were right
to stop: #1342's ticket told it to. The stops that were wrong are in the wider
set below: a worker that asked Chris about a choice it could have made, or just
ended.

## The named cases

"Session" is the first characters of the transcript's file name.

| Case, session | Last step done | Final turn before the rescue, quoted | Waiting for | What restarted it | Cause |
| --- | --- | --- | --- | --- | --- |
| agent-skills #1946, `b5e3b3f8`, 11-21 | Build, 26 seconds in; auto mode denied a read the ticket's protocol work needed | "**What I need from Chris:** the peer-message wire format, or permission to read it from the harness." and "Under `drain` this run now ends with no PR, which `drain` reads as a failed build handed to you." | Chris | drain's prompt at 19:02. It committed a research note and stopped again: "I won't go around the denial." A new session (`adaebc39`) built it the next day in 16 minutes | Denied step |
| twitch-rules-scroller #1342, `aa099107`, 11-21 | Build committed; the live `LMD round trip` gate run refused to start | "I'm idle, waiting for the userscript to be refreshed so the gate run can be redone." The turn before ended on "**Two decisions for Chris:**" | Chris, or a deploy it may not run | drain's prompt at 15:40. PR #1402 followed in 10 minutes, saying "The **visual gate was not done**". The ticket says "stop until Chris has looked"; drain merged the PR and closed it | Question left in the pane, at a gate the ticket sets |
| sudokupad-scripts spec #1074, `d35a4856`, 11-22 | Last slice's checks green; that slice is `ready-for-human` | "The run is still idle until Chris merges #1140 with the line in my previous message." | Chris's merge | drain's prompt at 13:15 changed nothing. Chris merged and a new controller ran `e7248954`, which put up #1150 | Hand-off left in the pane |
| sudokupad-scripts #925, `4cc824b8`, 11-16 | Build; a measurement job of about 1.7 hours running under `job-run` | "I'm ending the turn; the job-wake hook will wake me when it finishes or prints a failure." Last turn: "the `fuzz-925-measure2` job wakes me when both finish." | Its own job, which was alive | drain prompted it at 12:40 and then closed its pane as a failed build. The job ended at 13:44, with no session left to wake. A new worker (`3c170c38`) finished it | Real wait, read as a stop |
| sudokupad-scripts #927, `4aba8cbf`, 11-16 | Build; mutant hunts running under `job-run` | "I'm ending the turn until the group finishes." Last turn: "Shards 0–3 are still alive, with 24 of 33 hunts at 300 s written. Ending the turn until they finish." | Its own jobs, alive | As #925: prompted at 14:29, then replaced by `5efaf0f1` | Real wait, read as a stop |
| sudokupad-scripts spec #967, `84133dce`, 11-18 | Four slices merged, the last three dispatched | "#985, #986 and #982 are still building, and I'm idle until one reports." | Its slice workers | drain's prompt at 16:57, answered by "You've hit your weekly limit". All three workers had ended on the same line at 16:27. Run again as `967545ab` on 11-21 | Usage limit |
| sudokupad-scripts spec #967, second nudge | not established | No transcript on disk holds a second drain prompt to this run | not established | not established | **Unclear.** Not guessed |
| penpa-edit spec #373, `d42ec71b`, 11-22 | Seven slices merged, #381 building | "#381 has moved on to its full test set, a 4-core job. Nothing is needed from me." | Slice worker #381, which was itself idle beside its own CI watch job | drain's prompt at 16:26, which needed no action. #381 carried on by itself | Real wait, read as a stop |
| sudokupad-scripts spec #967, alerts, `967545ab`, 11-21 | Slices building | "No workers are waiting on an answer from me." | Its slice workers | A worker's message. PR #1094 went up at 16:16 | False alert, five times |
| sudokupad-scripts spec #968, alert, `d6cbb2c0`, 11-21 | PR #1085 up and reported | "I'm still idle until your controller session tells me #1051 has landed." | The controller, which had promised to say so | The controller's message | False alert |
| twitch-rules-scroller #1339, alerts, `f5ec9f83`, 11-17 | 14:11, the full e2e run was going; 15:01, the seam was | "The full `./e2e.sh` is still running. When it ends, I'll message the controller at once" and "The test run is still going." | Its own background run, alive | The run's end notice, both times. PR #1343 was up at 15:10 | False alert, twice |
| twitch-rules-scroller #1344, alert, `6f7ea685`, 11-17 | PR #1351 merged | "Nothing is outstanding on my side, so I'm going idle for the controller's `merge-cleanup`." | Nothing | Nothing was needed | False alert |

The same numbers exist in other repos. sudokumaker-custom-constraints #967
(`eda07c59`) and #968 (`0ac2cbb5`) each went from brief to "PR up" in one turn:
"I'm going idle so the controller can run `merge-cleanup`" and "I have no open
questions, so I'm going idle for `merge-cleanup`." They are not the cases. Nor
are sudokumaker-custom-constraints #1074, sudokupad-scripts #1342 and #1344, or
twitch-rules-scroller #925, which no nudge or alert of that week names; their
transcripts were not read. The later sessions named in the "restarted" column
each ended with a PR.

spec #968 also has an 11-18 session, `2630a799`, whose only turn is "You've hit
your weekly limit".

## The causes, separated

| Cause | Named cases | State |
| --- | --- | --- |
| A wait on a job or subagent that never woke it | none | #925's job outlived its pane: drain had closed it |
| A wait on something alive, read as a stop | #925, #927, #373 | #925 and #927 are fixed: drain has counted a live `job-run` job as work since #1715 (`be866d57`), the day they stopped. #373 is one case, below |
| A denied step | #1946 | One named case; 8 or more in the wider set. The worker is right to stop, and drain hands it to Chris after its grace |
| A question left in the pane | #1342, at its ticket's own gate | One named case. In the wider set most were choices the worker could make: fixed here |
| A merge only Chris makes | spec #1074 | drain has passed over a spec with a `ready-for-human` slice since #2006 |
| A turn that simply ended | none named; #362 and #1726 in the wider set | Fixed here |
| Usage limit | spec #967 | No step can prevent it |
| A false `worker-stop-alert` | #967, #968, #1339, #1344 | No turn ended early. #967's are fixed (#1945); the rest are #2226 |

## The wider set: every worker drain had to prompt

Twelve cases are few, so I also read every transcript on disk in which drain
prompted a ticket worker with "the PR is not up yet": 24 sessions, 11-16 to
11-30.

| Why it had stopped | Workers | PR after the prompt |
| --- | --- | --- |
| A question or blocker left in the pane | 17: agent-skills #1946, #1954, #1976; grid-hunts #189, #200; penpa-edit #396; sudoku-kit #105, #123; sudokumaker-custom-constraints #1001; sudokupad-scripts #1065, #1067, #1087, #1155; twitch-rules-scroller #1342, #1417, #1434, #1553 | 8: #1954, #1976, #105, #1065, #1067, #1087, #1342, #1417. #1001 followed once Chris answered |
| Said it was waiting, or just ended, with nothing running | 2: penpa-edit #362, agent-skills #1726 | 2 |
| Work still running | 4: sudokupad-scripts #925, #927, #935; agent-skills #1705 | #935 |
| An API error ended the turn | 1: sudokupad-scripts #1283 | 1 |

The 17 hold two causes. Some had a choice to make and a recommendation already
written: #105 and #1976 (already fixed, or nothing to find), #1065 and #1067
(did not reproduce), #1417 (an investigation with no fix). All five put a PR up
within minutes of being told that nobody would answer, four of them a test or a
note. The others had been refused a step. #189, #396, #123, #1155 and #1434 were
denied a new dependency, which is Chris's to allow, and they were right to stay
stopped.

drain also sent a spec run "you are idle with no integration PR" in
spec-373, spec-1074, spec-1472, spec-2011 and spec-2012, and the older prompt in
spec-967 and spec-1359. None put its PR up because of the prompt: their blockers
were other tickets, merges and a usage limit.

## Why the text did not hold

`implement/SKILL.md` § Control already said a question under `drain` is decided
by the worker. The same sentence went on: "one you cannot decide leaves you idle
with no PR, which `drain` reads as a failed build". Workers took that as a
permitted ending and quoted it as they stopped (#1087, #1155, #1434, #123). It
did not say which questions are the worker's, or that a bug that does not
reproduce still ends in a PR. It is also read once at the start, a whole build
before the moment it applies.

## The fix

**The rule**, in § Control: a choice a revert undoes is the worker's, and ends in
a PR. A step that was refused stays undone. When the ticket asks for that step
there is no PR, because `drain` would merge it and close the ticket.

**The mechanism**: `flow/claude/hooks/worker-stop-alert.sh` already judges each
stop as reported, waiting or silent, and skipped `drain` workers. It now judges a
heavy `/implement` worker under `drain` too. A silent stop is held once per
session when no `job-run` job is alive in the workspace, the branch has no open
PR and a ticket of the brief is open. The message sends the worker back to the
rule at the moment it applies. Spec runs are not held: what they wait for is
other tickets and merges.

**The cases it would have prevented** are in the wider set, not the named one:
#362 and #1726, which ended with nothing running, and #105, #1065, #1067, #1417
and #1976, which asked about a choice. Each sat about 30 minutes until drain's
prompt. Of the named cases it would have held #1946 and #1342 once. Both should
then have said what blocked them and stopped, with no PR.

**Replayed** over real transcripts, with GitHub stubbed to "no PR, ticket open"
and no job directories: the hook holds 18 of the 19 workers in the first two rows
of the wider set before drain's prompt. It misses #1001, whose transcript holds a
background launch with no end notice, so it reads as waiting and drain's grace
still applies. #925, #927 and #935 are held in the replay only because it has no
job directories. In a sample of 60 from 385 drain sessions that were never
prompted, two were held before their PR: sudokupad-scripts #817, beside a live
`job-run` job that the real hook sees, and twitch-rules-scroller #1382, which had
stopped with no PR.

## Seen and not fixed here

- **drain's prompt pushes a worker past a gate its ticket sets** (#1342), and
  drain prompts a spec run whose slice is idle beside its own job (spec #373,
  `slices_working`). Both are #2227: drain's resume path is out of #2220's scope.
- **Three kinds of false alert still fire on replay** (#1339 twice, #968, #1344).
  They cost the controller a look at the pane. #2226.
