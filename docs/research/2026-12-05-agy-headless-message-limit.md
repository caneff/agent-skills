# `agy` headless cuts a long stdin message, and a print timeout reads as success (2026-12-05)

Ticket #2246, a slice of spec #2241. One real run: the first `fresh-eyes`
contradiction audit.

## The run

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

- `fresh_eyes.py` refuses a prompt over 180,000 bytes, and a run whose wall
  time reached its print timeout.
- A 1M-token model context does not mean `agy` headless accepts 1M tokens in
  one message. The limit was seen once, on the stream-json route; `agy -p` was
  not tried (Linux caps one argument at 128 KiB).
- `--sandbox` and `--disable-slash-commands` are accepted with stream-json;
  the log reads `slash command expansion disabled`.

## Not tested

- Several turns in one session, each under the limit.
- Files placed in the working directory for the model to read with its tools.
- Whether the limit is a fixed byte count or depends on the model.
