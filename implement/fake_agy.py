"""The one stub `agy` every test installs (`gemini_usage_fixtures.install_agy`); never run real.

Every call appends its argv, as one JSON line, to `$HOME/agy-called`: the marker each "a render
called agy" assertion reads. `-p /usage --output-format json` prints `$FAKE_AGY`, or fails when it
is unset. A stream-json session records `$HOME/agy-review.json` (its argv, cwd, the messages and
what the cwd held), keeps a transcript under `$HOME` as the real one does, and answers one result
per message: with `--json-schema`, every result carries `{"findings": $FAKE_REVIEW, "sentinels":
[...]}`; without, every result but the last is `OK` and the last is `$FAKE_ANSWER` followed by a
`## Sentinels` list. Any other call fails.

  FAKE_STREAM  replaces the session's stdout; FAKE_EXIT is its exit status (default 0)
  FAKE_SLEEP   seconds to wait before answering
  FAKE_MODE    one of MODES below (default `ok`)

Not a suite: `tests/all.sh` discovers only `*_test.py`.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

MODES = {
    "ok": "answers every message",
    "quota": "the turn fails with agy's quota error",
    "error": "the turn fails with another error",
    "empty": "SUCCESS with an empty response",
    "nostructured": "SUCCESS with a response and no structured_output",
    "slow": "answers after 2 s, for a print timeout of 1 s",
    "nosentinel": "the answer lists no sentinel",
    "lost-sentinel": "the answer lists every sentinel but the first",
    "cut": "the transcript holds only the start of the first message",
    "compaction": "the transcript has a CHECKPOINT step",
    "compaction-text": "a GENERIC step opens with the compaction heading",
    "cancelled": "the transcript's last step is CANCELED",
    "tool-use": "the model called a tool",
    "no-transcript": "no transcript is written",
    "missing-turn": "the first message gets no result",
    "write": "writes, commits and moves branches in its cwd before answering",
    "commit": "the PR branch moves while it reads ($FAKE_PR_REPO gets a commit)",
}
USAGE = ["-p", "/usage", "--output-format", "json"]
SENTINEL = re.compile(r"^CHUNK-\d+-OF-\d+-[0-9a-f]+$", re.M)
# Shaped like the audit's own transcript of 2026-12-05.
RESUME = "# Resuming from a compaction\n\nYou are continuing work on the task described above"
CID = "c1"


def main():
    home = Path(os.environ["HOME"])
    argv = sys.argv[1:]
    with (home / "agy-called").open("a") as f:
        f.write(json.dumps(argv) + "\n")
    if argv == USAGE and os.environ.get("FAKE_AGY"):
        print(os.environ["FAKE_AGY"])
        return 0
    if "--input-format" not in argv:
        return 1
    mode = os.environ.get("FAKE_MODE", "ok")
    sent = [
        json.loads(line)["message"]["content"] for line in sys.stdin if line.strip()
    ]
    record = {
        "argv": argv,
        "cwd": str(Path.cwd()),
        "sent": sent,
        "files": sorted(p.name for p in Path.cwd().iterdir()),
    }
    (home / "agy-review.json").write_text(json.dumps(record))
    if mode == "write":
        subprocess.run(
            "echo x > agy-wrote.txt; git add -A && git -c core.hooksPath=/dev/null commit -qm agy;"
            " git branch -f work HEAD; git push -qf origin HEAD:refs/heads/agy-pushed",
            shell=True,
            capture_output=True,
        )
    if mode == "commit":
        repo = os.environ["FAKE_PR_REPO"]
        subprocess.run(
            ["git", "-C", repo, "commit", "--allow-empty", "-qm", "race"], check=True
        )
    time.sleep(2 if mode == "slow" else float(os.environ.get("FAKE_SLEEP", "0")))
    if "FAKE_STREAM" in os.environ:
        sys.stdout.write(os.environ["FAKE_STREAM"])
        return int(os.environ.get("FAKE_EXIT", "0"))

    steps = []
    for k, text in enumerate(sent):
        if mode == "cut" and k == 0:
            text = text[:50] + "<truncated 9 bytes>"
        steps.append(
            {
                "type": "USER_INPUT",
                "status": "DONE",
                "content": "<USER_REQUEST>\n" + text,
            }
        )
        steps.append({"type": "PLANNER_RESPONSE", "status": "DONE"})
    if mode == "compaction":
        steps.append(
            {
                "source": "SYSTEM",
                "type": "CHECKPOINT",
                "status": "DONE",
                "content": RESUME,
            }
        )
    if mode == "compaction-text":
        steps.append(
            {"source": "SYSTEM", "type": "GENERIC", "status": "DONE", "content": RESUME}
        )
    if mode == "tool-use":
        call = {"name": "read_file", "args": {"Path": "transcript.jsonl"}}
        steps.append(
            {"type": "PLANNER_RESPONSE", "status": "DONE", "tool_calls": [call]}
        )
    if mode == "cancelled":
        steps[-1]["status"] = "CANCELED"
    if mode != "no-transcript":
        logs = home / ".gemini/antigravity-cli/brain" / CID / ".system_generated/logs"
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "transcript_full.jsonl").write_text(
            "".join(json.dumps(s) + "\n" for s in steps)
        )

    def result(**r):
        r = {"conversation_id": CID, "usage": {"input_tokens": 1234}, **r}
        print(json.dumps({"event": "result", "result": r}))

    if mode in ("quota", "error"):
        why = (
            "RESOURCE_EXHAUSTED (code 429): individual quota reached"
            if mode == "quota"
            else "model overloaded; disk quota exceeded"
        )
        result(status="ERROR", response="", error=why)
        return 1
    seen = SENTINEL.findall("\n".join(sent))
    seen = [] if mode == "nosentinel" else seen[1:] if mode == "lost-sentinel" else seen
    if "--json-schema" in argv:
        payload = {
            "findings": json.loads(os.environ.get("FAKE_REVIEW", "[]")),
            "sentinels": seen,
        }
        answers = [
            {"response": ""}
            if mode == "empty"
            else {"response": "looks fine"}
            if mode == "nostructured"
            else {"response": json.dumps(payload), "structured_output": payload}
            for _ in sent
        ]
    else:
        last = (
            os.environ.get("FAKE_ANSWER", "answer")
            + "\n\n## Sentinels\n\n"
            + "\n".join(seen)
        )
        answers = [{"response": "OK"} for _ in sent[1:]]
        answers.append({"response": "" if mode == "empty" else last})
    if mode == "missing-turn":
        answers = answers[1:]
    for answer in answers:
        result(status="SUCCESS", **answer)
    return int(os.environ.get("FAKE_EXIT", "0"))


if __name__ == "__main__":
    sys.exit(main())
