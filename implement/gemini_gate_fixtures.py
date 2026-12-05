"""A stub `agy` for the Gemini pass's tests: it answers `-p /usage` and plays one review session
over stream-json, writing the transcript the real one keeps under `$HOME`. Its behaviour comes
from the environment:

  FAKE_AGY     the `-p /usage` reply (`gemini_usage_fixtures.reply`); unset fails the call
  FAKE_REVIEW  the `findings` list the review returns, as JSON (default: none)
  FAKE_MODE    one of the keys of `MODES` below (default `ok`)

Each review leaves `$HOME/agy-review.json`: its argv, cwd, the messages it was sent, and what the
cwd held. Not a suite: `tests/all.sh` discovers only `*_test.py`."""

import sys

MODES = {
    "ok": "answers every message",
    "quota": "the turn fails with agy's quota error",
    "error": "the turn fails with another error",
    "empty": "SUCCESS with an empty response",
    "nostructured": "SUCCESS with a response and no structured_output",
    "slow": "answers after 2 s, for a print timeout of 1 s",
    "nosentinel": "the answer lists no sentinel",
    "cut": "the transcript holds only the start of each message",
    "write": "writes, commits and moves branches in its cwd before answering",
    "commit": "the PR branch moves while it reads ($FAKE_PR_REPO gets a commit)",
}

FAKE_REVIEW_AGY = f"""#!{sys.executable}
import json, os, re, subprocess, sys, time
home = os.environ["HOME"]
argv = sys.argv[1:]
open(os.path.join(home, "agy-called"), "a").write(" ".join(argv) + "\\n")
if argv == ["-p", "/usage", "--output-format", "json"]:
    if not os.environ.get("FAKE_AGY"):
        sys.exit(1)
    print(os.environ["FAKE_AGY"])
    sys.exit(0)
mode = os.environ.get("FAKE_MODE", "ok")
sent = [json.loads(line)["message"]["content"] for line in sys.stdin if line.strip()]
with open(os.path.join(home, "agy-review.json"), "w") as f:
    json.dump({{"argv": argv, "cwd": os.getcwd(), "sent": sent, "files": sorted(os.listdir("."))}}, f)
if mode == "write":
    open("agy-wrote.txt", "w").write("x")
    subprocess.run("git add -A && git -c core.hooksPath=/dev/null commit -qm agy; git branch -f work HEAD; git push -qf origin HEAD:refs/heads/agy-pushed", shell=True, capture_output=True)
if mode == "commit":
    subprocess.run(["git", "-C", os.environ["FAKE_PR_REPO"], "commit", "--allow-empty", "-qm", "race"], check=True)
if mode == "slow":
    time.sleep(2)
cid = "conv-1"
logs = os.path.join(home, ".gemini/antigravity-cli/brain", cid, ".system_generated/logs")
os.makedirs(logs, exist_ok=True)
with open(os.path.join(logs, "transcript_full.jsonl"), "w") as f:
    for m in sent:
        f.write(json.dumps({{"type": "USER_INPUT", "status": "DONE", "content": "<USER_REQUEST>\\n" + (m[:100] if mode == "cut" else m)}}) + "\\n")
def result(**r):
    print(json.dumps({{"event": "result", "result": {{"conversation_id": cid, **r}}}}))
if mode in ("quota", "error"):
    why = "RESOURCE_EXHAUSTED (code 429): individual quota reached" if mode == "quota" else "model overloaded; disk quota exceeded"
    result(status="ERROR", response="", error=why)
    sys.exit(1)
seen = [] if mode == "nosentinel" else re.findall(r"^CHUNK-\\d+-OF-\\d+-[0-9a-f]+$", "\\n".join(sent), re.M)
payload = {{"findings": json.loads(os.environ.get("FAKE_REVIEW", "[]")), "sentinels": seen}}
for _ in sent:
    if mode == "empty":
        result(status="SUCCESS", response="")
    elif mode == "nostructured":
        result(status="SUCCESS", response="looks fine")
    else:
        result(status="SUCCESS", response=json.dumps(payload), structured_output=payload)
"""


def install(bindir):
    """The stub as `<bindir>/agy`."""
    agy = bindir / "agy"
    agy.write_text(FAKE_REVIEW_AGY)
    agy.chmod(0o755)
