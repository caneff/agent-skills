# `agy` headless: a cut message, a timeout read as success, and a compacted session (2026-12-05)

Ticket #2246, a slice of spec #2241. Three real model runs, all attempts at or
toward the first `fresh-eyes` contradiction audit: a single message (below), a
two-message canary and an eleven-message audit
(§ The multi-message route). None produced the audit; it is ticket #2262.

## The first run: one message

- Command: `agy --input-format stream-json --output-format stream-json
  --model gemini-4-carbon-high --sandbox --disable-slash-commands
  --print-timeout 540s`, one `user` event on stdin, in an empty temporary
  directory.
- Prompt: 1,797,093 bytes, 343 tracked Markdown files plus the question.
- Outcome as `fresh_eyes.py` saw it: a result with status `SUCCESS` and an
  empty `response`.

## What `agy`'s own records show

From `~/.gemini/antigravity-cli/brain/f2747446-2c83-41e4-988a-7e925be9f277/.system_generated/logs/transcript_full.jsonl`
and `~/.gemini/antigravity-cli/log/cli-20261205_094038.log` (outside this
repo, so they may not last).

1. **The message was cut.** The first step's content is 190,905 characters:
   the first 192,000 bytes of the prompt, then
   `<truncated 1605513 bytes>` and `NOTE: The output was truncated because it
   was too long. Use a more targeted query or a smaller range to get the
   information you need.` 33 of the 343 file headers survived. The model step
   records 52,579 input tokens and 10,206 cached, far under what 1.8 MB is.
   Nothing in the result event says so.
2. **The print timeout cancels and reports success.** The log reads `Print
   mode: print timeout after 9m0s with turn in progress`; the model step is
   `CANCELED` with 47,787 output tokens and no content. `fresh_eyes.py` got
   `SUCCESS` and an empty response, and no error.

## What follows

- `fresh_eyes.py` keeps each message under 180,000 bytes, and refuses a run
  whose wall time reached its print timeout.
- A 1M-token model context does not mean `agy` headless accepts 1M tokens in
  one message. The limit was seen once, on the stream-json route; `agy -p` was
  not tried (Linux caps one argument at 128 KiB).
- `--sandbox` and `--disable-slash-commands` are accepted with stream-json;
  the log reads `slash command expansion disabled`.

## The multi-message route (later the same day)

`fresh_eyes.py` then sent one session of messages under 180,000 bytes, each
ending in a random sentinel.

| Run | Prompt | Outcome | Weekly quota used |
|---|---|---|---|
| canary | 271,211 bytes, 2 messages | both sentinels back, both messages whole | 1.2% to 2.1% |
| audit | 1,790,497 bytes, 342 files, 11 messages | `agy` exited 3, `Individual quota reached`; no note | 2.1% to 26.0% |

From the audit's transcript
(`brain/85db3d6a-e5b8-4040-aef5-7df7f77d8adf/.system_generated/logs/transcript_full.jsonl`):

1. **All 11 messages arrived whole, then `agy` compacted the session.** A
   `CHECKPOINT` step follows the 11th message: `# Resuming from a compaction
   ... you have lost access to the full conversation history`. The last
   ordinary turn before it carried about 480,000 input tokens (47,752 plus
   430,924 cached).
2. **The model then read the history back with tools.** Told not to use
   tools, it made `read_file` calls and five `run_command` Python calls on its
   own transcript, and recovered all 11 sentinels that way. A sentinel check
   alone would have passed a compacted run; the compaction and tool-call
   checks on the transcript are what fail it.
3. **Headless `agy` ran shell commands under `--sandbox`**, with no
   `--dangerously-skip-permissions` and without `BypassSandbox`, reading files
   outside its working directory (its own records under `~/.gemini`). The five
   command lines open no file for writing and name no path outside `~/.gemini`.
4. **The 5-hour bucket ran out during the tool loop** (`remaining_fraction`
   0).

So the whole Markdown corpus outside `docs/research` (about 1.77 MB) does not
fit one `agy` headless session on `gemini-4-carbon-high`. `fresh_eyes.py` now
refuses a session over 1,150,000 bytes. **No real run has shown that size
fits**: the largest that passed was the canary's 271,211 bytes. It also refuses
a transcript with a compaction step or heading, or any tool call.

## Not tested

- Files placed in the working directory for the model to read with its tools.
- Whether the message limit is a fixed byte count or depends on the model.
- The exact size at which `agy` compacts.
