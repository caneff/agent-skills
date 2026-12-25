# Claude and Gemini on the same audits

Question (Chris, 2026-12-24): when both models run every audit on one repo, what does each find, and how far can its findings be trusted?

Repo: `caneff/twitch-rules-scroller`. Claude ran 2026-12-23. The Gemini (`agy`) reports ran 2026-12-23 to 2026-12-25, some on newer code because the repo kept merging.

## How it was checked

Claude subagents read the code for 1,395 findings, nearly all raised by one model only, and gave each a verdict.
The judge is from the same family as one contestant, so read the gap between the models with that in mind.
`performance` was not part of that count; it is below.

## Result

| Raised by | true | false | already fixed | unsure | already rejected |
|---|---|---|---|---|---|
| Claude | 407 | 28 | 39 | 12 | 0 |
| Gemini | 578 | 297 | 3 | 14 | 4 |
| both | 12 | 0 | 0 | 1 | 0 |

- **`domain-drift` holds most of the wrong ones:** Gemini 253 false of 313, Claude 28 false of 168.
- **Leaving `domain-drift` out,** of the findings ruled true or false, Gemini was right on 518 of 562 (92%) and Claude on 267 of 267.
- **They seldom find the same thing.** A second model adds findings; it rarely confirms them.
- **Most findings are small.** True and worth `high`: Claude 9, Gemini 6. True and worth `medium`: Claude 40, Gemini 33, both 5.
- **Where Gemini found more:** `test-audit` (238 true against 49), `mechanism-audit` (27 against 4), `polish-audit` (44 against 22).
- **Where Claude found more:** `domain-drift` (140 true against 60), `comment-audit` (139 against 119).

## `performance`

Claude reported 2 fixes, one of them measured. Gemini reported 30, none measured.
One is shared: the art render draws the same panels again (Claude timed 14 s down to about 8 s).
Gemini missed Claude's other one, the out-of-date `usable_after_load` baseline.

Gemini's leading live-server claims were then timed on this machine (WSL node, not the Windows server):

| Gemini's claim | Measured |
|---|---|
| Levels poll parses a 430 KB file every 3 s | 0.5 ms each: noise |
| Script check hashes the files once per open tab | about 2.5 ms a tab, on a run whose hash came back null, so the full cost was not measured |
| Stream-note ring rewrites its style each time | two writes, then it settles: no loop |
| PNG decoder copies a pixel at a time | 101 ms down to 41 ms with direct copies, same pixels |
| Chat page never drops old messages | true by reading; cost not measured |

The other 24 fixes and the 10 code findings Gemini marked unsure were then read, and timed where that needed no OBS.
No claim read was wrong about the code, but none was worth its own ticket: the cost was milliseconds, sat off the path anyone waits on, or belonged to a bench due for deletion.
Examples: the crop write takes 1 to 9 ms in real rig logs, the notes look 0.008 ms, the rules-font fit 0.9 ms once a second.
So of Gemini's 30 fixes, three were worth a ticket: the art render, the chat page and the PNG decoder.

## What to do with it

- Time a Gemini `performance` finding before filing it.
- Do not run `domain-drift` on Gemini without checking every row.
- Gemini is worth its quota on `test-audit`, `mechanism-audit` and `polish-audit`.

Verdict files: `~/.cache/all-audits/compare-20261224/verdicts/` (local cache, not kept in the repo).
