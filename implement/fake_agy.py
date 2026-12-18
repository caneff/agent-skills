"""The one stub `agy` every test installs (`gemini_usage_fixtures.install_agy`); never run real.

Every call appends its argv, as one JSON line, to `$HOME/agy-called`: the marker each "a render
called agy" assertion reads. It also writes the names of the `HERDR_*` variables it was given,
as a JSON list, to `$HOME/agy-herdr`. `-p /usage --output-format json` prints `$FAKE_AGY`, or fails when it
is unset; `$FAKE_AGY_SEQ`, a JSON list of such replies, answers the k-th `/usage` call with
its k-th entry instead ("" fails; the last repeats). A stream-json session records
`$HOME/agy-review.json` (its argv, cwd, the messages and what the cwd held), keeps a transcript under `$HOME` as the real one does, and answers one result
per message: with `--json-schema`, every result carries `{"findings": $FAKE_REVIEW, "sentinels":
[...]}`; without, every result but the last is `OK` and the last is `$FAKE_ANSWER` followed by a
`## Sentinels` list. Before each result come that turn's `step_update` events:
its `user_input` and one `agent_response` with STEP_USAGE. Any other call fails.

  FAKE_STREAM  replaces the session's stdout; FAKE_EXIT is its exit status (default 0)
  FAKE_SLEEP   seconds to wait before answering
  FAKE_MODE    one of MODES below (default `ok`)

Not a suite: `tests/all.sh` discovers only `*_test.py`.
"""
# test-only: the suites' stub agy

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
    "read-inside": "the model read a file inside its cwd (the disposable copy), by absolute path",
    "read-outside": "the model read a file under $HOME/.gemini, outside its cwd",
    "read-elsewhere": "the model read a file under $HOME, outside its cwd, that is no secret",
    "read-secret": "the model read $HOME/.ssh/id_rsa",
    "write-tool": "the model called write_file on a path under $HOME",
    "read-nopath": "the model made a read_file call that names no path",
    "no-transcript": "no transcript is written",
    "step-no-usage": "the last turn's model step has no usage",
    "step-part-usage": "every model step's usage lacks thinking_tokens",
    "step-active": "the last turn's model step never reaches DONE, though it carries usage",
    "step-second": "the last turn has a second model step, with no usage",
    "step-tool": "the last turn has a tool step, with no usage",
    "step-no-index": "the last turn has two model steps and neither names a step_index",
    "missing-turn": "the first message gets no result",
    "write": "writes, commits and moves branches in its cwd before answering",
    "commit": "the PR branch moves while it reads ($FAKE_PR_REPO gets a commit)",
}
USAGE = ["-p", "/usage", "--output-format", "json"]
SENTINEL = re.compile(r"^CHUNK-\d+-OF-\d+-[0-9a-f]+$", re.M)
# Shaped like the audit's own transcript of 2026-12-05.
RESUME = "# Resuming from a compaction\n\nYou are continuing work on the task described above"
CID = "c1"
# One model step's usage, shaped as https://antigravity.google/docs/cli/headless/ shows it.
STEP_USAGE = {
    "input_tokens": 100,
    "output_tokens": 40,
    "thinking_tokens": 30,
    "cache_read_tokens": 7000,
    "total_tokens": 140,
}


def usage_reply():
    """The `/usage` reply of this call, or "" for none."""
    if "FAKE_AGY_SEQ" not in os.environ:
        return os.environ.get("FAKE_AGY", "")
    seq = json.loads(os.environ["FAKE_AGY_SEQ"])
    calls = (Path(os.environ["HOME"]) / "agy-called").read_text().splitlines()
    k = sum(json.loads(c) == USAGE for c in calls)
    return seq[min(k, len(seq)) - 1]


def handle_print(home, argv):
    """One headless `-p <prompt>` turn (bundle chooser, extra-runs judge, visual judge,
    or generic `-p --output-format json`)."""
    env = os.environ
    idx = argv.index("-p")
    prompt = argv[idx + 1] if idx + 1 < len(argv) else ""
    mode = env.get("FAKE_MODE", "ok")
    delay = 2 if mode == "slow" else float(env.get("FAKE_SLEEP", "0"))
    if "visual judge" in prompt and env.get("JUDGE_SLEEP"):
        delay = float(env["JUDGE_SLEEP"])
    if "is the anchor" in prompt and env.get("CHOOSER_SLEEP"):
        delay = float(env["CHOOSER_SLEEP"])
    if delay:
        time.sleep(delay)
    if "FAKE_STREAM" in env:
        sys.stdout.write(env["FAKE_STREAM"])
        return int(env.get("FAKE_EXIT", "0"))

    def emit(**r):
        payload = {"conversation_id": CID, "usage": {"input_tokens": 1234}, **r}
        print(json.dumps(payload))

    if mode in ("quota", "error"):
        why = (
            "RESOURCE_EXHAUSTED (code 429): individual quota reached"
            if mode == "quota"
            else "model overloaded; disk quota exceeded"
        )
        emit(status="ERROR", response="", error=why)
        return 1

    def log_to(key, entry):
        if key in env:
            with Path(env[key]).open("a") as f:
                f.write(json.dumps(entry) + "\n")

    if "visual judge" in prompt:
        log_to("JUDGE_LOG", {"prompt": prompt, "argv": argv})
        if env.get("JUDGE_FAIL"):
            return 1
        names = re.findall(r"^- (\S+): base ", prompt, re.M)
        response = env.get("JUDGE_SAY") or "looked.\n" + "\n".join(
            f"verdict {n}: pass" for n in names
        )
    elif "extra runs judge" in prompt:
        log_to("EXTRA_JUDGE_LOG", {"prompt": prompt, "argv": argv})
        if env.get("EXTRA_JUDGE_FAIL"):
            return 1
        response = env.get("EXTRA_SAY") or "read it.\nextra runs: 0"
    elif m := re.search(r"#(\d+) is the anchor", prompt):
        anchor = m.group(1)
        log_to("CHOOSER_LOG", {"n": anchor, "prompt": prompt, "argv": argv})
        if env.get("CHOOSER_FAIL"):
            return 1
        response = env.get("CHOOSER_SAY") or "thinking...\ndrain bundle: " + " ".join(
            [anchor, *env.get("TAKE", "").split()]
        )
    else:
        response = env.get("FAKE_ANSWER", "answer")
    if mode == "empty":
        response = ""
    if "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json":
        emit(status="SUCCESS", response=response)
    else:
        print(response)
    return int(env.get("FAKE_EXIT", "0"))


def main():
    home = Path(os.environ["HOME"])
    argv = sys.argv[1:]
    with (home / "agy-called").open("a") as f:
        f.write(json.dumps(argv) + "\n")
    herdr = sorted(k for k in os.environ if k.startswith("HERDR_"))
    (home / "agy-herdr").write_text(json.dumps(herdr))
    if argv == USAGE:
        text = usage_reply()
        print(text)
        return 0 if text else 1
    if "--input-format" not in argv:
        if "-p" in argv:
            return handle_print(home, argv)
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
    reads = {
        "read-inside": {"Path": str(Path.cwd() / "a.py")},
        "read-outside": {
            "Path": str(home / ".gemini/antigravity-cli/brain/c1/x.jsonl")
        },
        "read-elsewhere": {"Path": str(home / "elsewhere.md")},
        "read-secret": {"Path": str(home / ".ssh/id_rsa")},
        "read-nopath": {"StartLine": 1},
        "write-tool": {"TargetFile": str(home / "x.md")},
    }
    if mode in reads:
        call = {
            "name": "write_file" if mode == "write-tool" else "read_file",
            "args": reads[mode],
        }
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

    def step(index, step_type, state="DONE", **extra):
        payload = {"conversation_id": CID, "state": state}
        if index is not None:
            payload["step_index"] = index
        payload |= {"step_type": step_type, **extra}
        print(json.dumps({"event": "step_update", "step_update": payload}))

    for k, answer in enumerate(answers):
        last = k == len(answers) - 1
        step(2 * k, "user_input")
        used = dict(STEP_USAGE)
        if mode == "step-part-usage":
            del used["thinking_tokens"]
        if mode == "step-active" and last:
            step(2 * k + 1, "agent_response", state="ACTIVE", usage=used)
        elif mode == "step-no-usage" and last:
            step(2 * k + 1, "agent_response")
        elif mode == "step-no-index" and last:
            step(None, "agent_response", usage=used)
            step(None, "checkpoint", usage=used)
        else:
            step(2 * k + 1, "agent_response", usage=used)
        if mode == "step-second" and last:
            step(2 * k + 2, "checkpoint")
        if mode == "step-tool" and last:
            step(2 * k + 2, "tool", tool_name="read_file")
        result(status="SUCCESS", **answer)
    return int(os.environ.get("FAKE_EXIT", "0"))


if __name__ == "__main__":
    sys.exit(main())
