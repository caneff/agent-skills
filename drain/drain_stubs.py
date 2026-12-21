"""The `claude`, `implement-dispatch`, `herdr` and `merge-cleanup` stubs of the `drain`
suites.
"""
# test-only: the drain suites' stubs

import json
import re
import time
from pathlib import Path


def _log_prompt(env, key, entry):
    if key in env:
        with Path(env[key]).open("a") as f:
            f.write(json.dumps(entry) + "\n")


def reply_prompt(prompt, argv, env, sleep_default=0):
    """Shared chooser/judge stub reply `(exit_code, text)` for `STUB_CLAUDE` and `fake_agy.py`."""
    if "visual judge" in prompt:
        _log_prompt(env, "JUDGE_LOG", {"prompt": prompt, "argv": argv})
        if env.get("JUDGE_SLEEP"):
            time.sleep(sleep_default or float(env["JUDGE_SLEEP"]))
        if env.get("JUDGE_FAIL"):
            return 1, ""
        names = re.findall(r"^- (\S+): base ", prompt, re.M)
        return 0, env.get("JUDGE_SAY") or "looked.\n" + "\n".join(
            f"verdict {n}: pass" for n in names
        )
    if "extra runs judge" in prompt:
        _log_prompt(env, "EXTRA_JUDGE_LOG", {"prompt": prompt, "argv": argv})
        if env.get("EXTRA_JUDGE_FAIL"):
            return 1, ""
        return 0, env.get("EXTRA_SAY") or "read it.\nextra runs: 0"
    anchor = re.search(r"#(\d+) is the anchor", prompt).group(1)
    _log_prompt(env, "CHOOSER_LOG", {"n": anchor, "prompt": prompt, "argv": argv})
    if env.get("CHOOSER_SLEEP"):
        time.sleep(sleep_default or float(env["CHOOSER_SLEEP"]))
    if env.get("CHOOSER_FAIL"):
        return 1, ""
    return 0, env.get("CHOOSER_SAY") or "thinking...\ndrain bundle: " + " ".join(
        [anchor, *env.get("TAKE", "").split()]
    )


# The visual judge (#2087), extra-runs judge (#2211), and bundle chooser share `reply_prompt`.
STUB_CLAUDE = f"""#!/usr/bin/env python3
import json, os, sys
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
import drain_stubs
prompt = sys.argv[sys.argv.index("-p") + 1]
with open(os.path.join(os.environ["HOME"], "claude-called"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
code, text = drain_stubs.reply_prompt(prompt, sys.argv[1:], os.environ, sleep_default=30)
if text:
    print(text)
sys.exit(code)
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
# two-way unless set; empty leaves it out), PR_BASE (the base a slice's PR names in place
# of its integration branch), NO_SPEC_CLOSE (a one-slice spec's PR leaves the spec out). A
# slice (a ticket with a `parent`) builds on `spec-<p>` when origin has it.
STUB_DISPATCH = r"""#!/usr/bin/env python3
import json, os, subprocess, sys
env, argv = os.environ, sys.argv[1:]
repo = argv[argv.index("--repo") + 1]
spec = "--spec" in argv
if "--branch-only" in argv:  # a spec's integration branch alone: the host session's spec run follows
    if env.get("BRANCH_REFUSE"):
        sys.stderr.write("implement-dispatch: #1 has no sub-issue\n"); sys.exit(1)
    if env.get("BRANCH_READ_FAIL"):
        sys.stderr.write("implement-dispatch: could not read #1's sub-issues: timed out\n"); sys.exit(75)
    ib = "spec-%s" % argv[argv.index("--spec") + 1]
    if env.get("CLAIM_ON_BRANCH"):  # another session claims the spec while drain starts it
        st = json.load(open(env["FAKE_STATE"]))
        st["issues"][ib[5:]]["labels"].append("in-progress")
        json.dump(st, open(env["FAKE_STATE"], "w"))
    subs = [i for i in json.load(open(env["FAKE_STATE"]))["issues"].values() if i.get("parent") == int(ib[5:])]
    if len(subs) == 1:
        print("integration branch: none (1 slice)"); sys.exit(0)
    there = subprocess.check_output(["git", "ls-remote", "origin", "refs/heads/" + ib], cwd=repo, text=True).strip()
    if not there:
        subprocess.run(["git", "push", "-q", "origin", "origin/main:refs/heads/" + ib], cwd=repo, check=True)
    subprocess.run(["git", "fetch", "-q", "origin"], cwd=repo, check=True)
    print("integration branch: %s (%s)" % (ib, "reused" if there else "created")); sys.exit(0)
stubrun = "--stub-run" in argv  # the spec run the host session was handed: only its build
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
    f.write(json.dumps({"n": n, "tickets": tickets, "argv": [a for a in argv if a != "--stub-run"], "antigravity_agent": env.get("ANTIGRAVITY_AGENT")}) + "\n")
if not stubrun and int(env.get("AT_CAP_TIMES", "0")) >= open(env["DISPATCH_LOG"]).read().count("\n"):
    sys.stderr.write("implement-dispatch: 28 implement sessions are live, at the cap of 28; dispatch again when one lands\n"); sys.exit(69)
if env.get("DISPATCH_REFUSE") and not stubrun:
    sys.stderr.write("implement-dispatch: no herdr server is running (herdr status)\n"); sys.exit(1)
if env.get("GEMINI_QUOTA_REFUSE") and not stubrun and "--backend" in argv and argv[argv.index("--backend") + 1] == "agy":
    sys.stderr.write("implement-dispatch: gemini weekly usage is 95% (at or above 80%, reset 1700000000); refusing without claiming\n"); sys.exit(1)
branch = ("spec-" if spec else "implement-") + n
wt = os.path.join(repo, ".claude", "worktrees", branch)
resume = stubrun
if resume and (not os.path.isdir(wt) or env.get("RESUME_REFUSE")):
    sys.stderr.write("implement-dispatch: no kept workspace to resume: %s\n" % wt); sys.exit(1)
if os.path.exists(wt) and not resume:
    sys.stderr.write("implement-dispatch: %s already exists\n" % wt); sys.exit(1)
if env.get("READ_FAIL_TICKETS") and not stubrun and n in env["READ_FAIL_TICKETS"].split():
    left = int(env.get("READ_FAIL_TIMES", "99"))
    seen = open(env["DISPATCH_LOG"]).read().count('"n": "%s"' % n)
    if seen <= left:  # the first READ_FAIL_TIMES dispatches of this ticket fail their read
        sys.stderr.write("implement-dispatch: could not read #%s's body to check its blockers: timed out after 15s (after 3 tries)\n" % n)
        sys.exit(75)
st = json.load(open(env["FAKE_STATE"]))
parent = st["issues"][n].get("parent")  # a slice builds on its spec's integration branch when there is one
integration = bool(parent) and not spec and bool(subprocess.check_output(
    ["git", "ls-remote", "origin", "refs/heads/spec-%s" % parent], cwd=repo, text=True).strip())
base = "spec-%s" % parent if integration else "main"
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
    if integration:
        subprocess.run(["git", "fetch", "-q", "origin"], cwd=repo, check=True)
        subprocess.run(["git", "config", "branch.%s.base" % branch, base], cwd=repo, check=True)
    subprocess.run(["git", "worktree", "add", "-q", "--no-track", "-b", branch, wt, "origin/" + base], cwd=repo, check=True)
if env.get("DISPATCH_FAIL_AFTER_CLAIM") and not stubrun:
    sys.stderr.write("herdr agent start failed after the workspace exists\n"); sys.exit(1)
if "--subagent" in argv:  # prepares only: the host session starts the worker
    is_agy = "--backend" in argv and argv[argv.index("--backend") + 1] == "agy"
    model = "flash" if is_agy else "sonnet"
    review = " -- Review wave: pass review_launch.py --review-model pro (required on agy)." if is_agy else ""
    print("prepared %s (%s, heavy tier, run %s, plain, subagent)" % (" ".join("#" + t for t in tickets), model, argv[argv.index("--run") + 1]))
    print("worker prompt:")
    print("/implement %s --tier heavy --controller subagent --run %s%s -- First step, before anything else: git switch -c %s origin/%s" % (" ".join(tickets), argv[argv.index("--run") + 1], review, branch, base))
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
if env.get("PR_EDIT"):  # the PR changes a file main already has
    open(env["PR_EDIT"], "a").write("# pr\n")
subprocess.run(["git", "add", "."], check=True)
subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "build %s" % n], check=True)
subprocess.run(["git", "push", "-q", "-f", "origin", "HEAD:" + branch], check=True)
head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
closes = ([] if env.get("NO_ANCHOR") else [int(n)]) + [int(t) for t in tickets if t != n and not env.get("UNCLOSED")]
closes += [int(t) for t in env.get("EXTRA_CLOSE", "").split()]
if parent and not spec and not integration and not env.get("NO_SPEC_CLOSE"):  # the closing check of a one-slice spec
    closes.append(parent)
says = closes
if integration:  # GitHub lists no closing reference on a PR into another branch
    base, closes = env.get("PR_BASE") or base, []
st = json.load(open(env["FAKE_STATE"]))
st["prs"][branch] = {"number": 100 + int(n), "url": "https://example.test/pull/%d" % (100 + int(n)),
                     "head": head, "closes": closes, "draft": n in env.get("DRAFT_TICKETS", "").split(),
                     "status": env.get("STATUS", "CLEAN"), "branch": branch}
st["prs"][branch]["base"] = base
st["prs"][branch]["body"] = "%s\n\n%s\n%s\n" % (
    "\n".join("Closes #%s" % c for c in says) if integration else "Closes #" + n, env.get("DOOR", "Door: two-way: nothing"), env.get("SEAM_AT", "").replace("{head}", head))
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
if args[:2] == ["agent", "prompt"] and args[3].startswith("/implement-spec "):  # the host is handed a spec run: it builds
    import subprocess
    subprocess.run(["implement-dispatch", "--repo", env["HERDR_REPO"], "--spec", args[3].split()[1], "--stub-run"], check=True)
elif args[:2] == ["agent", "prompt"] and args[3].startswith("Unattended drain, no controller above you"):
    # the hand of a plain bundle: the host registers its subagent
    import re, subprocess
    run_id, tickets = re.search(r"runfile\.py clump (\S+) --tickets (\S+)", args[3]).groups()
    lowest = min(int(t) for t in tickets.split(","))
    if "--backend agy" in args[3]:
        sb_branch = "subagent-Worker-%d-self-a%d" % (lowest, lowest)
        tree = os.path.join(env["HOME"], ".gemini", "antigravity-cli", "worktrees", "host-conv", sb_branch)
        subprocess.run([sys.executable, env["RUNFILE"], "clump", run_id, "--tickets", tickets,
                        "--agent", "conv-a%d" % lowest, "--workspace", tree, "--backend", "agy",
                        "--subagent-branch", sb_branch], check=True, stdout=subprocess.DEVNULL)
    else:
        tree = os.path.join(env["HERDR_REPO"], ".claude", "worktrees", "agent-a%d" % lowest)
        subprocess.run([sys.executable, env["RUNFILE"], "clump", run_id, "--tickets", tickets,
                        "--agent", "a%d" % lowest, "--workspace", tree], check=True, stdout=subprocess.DEVNULL)
elif args[:2] == ["agent", "prompt"] and env.get("PR_ON_PROMPT"):  # not the hand of the bundle
    st = json.load(open(env["FAKE_STATE"]))
    st["prs"].update(st.pop("held_prs", {}))
    json.dump(st, open(env["FAKE_STATE"], "w"))
if args[:2] == ["agent", "list"]:  # HERDR_AGENTS: the agents `run_hold` sees
    print(json.dumps({"result": {"agents": json.loads(env.get("HERDR_AGENTS", "[]"))}}))
if args[:2] == ["workspace", "list"]:  # the repo's workspace, which the host's tab is made in
    print(json.dumps({"result": {"workspaces": [{"workspace_id": "w1", "worktree": {"checkout_path": env.get("HERDR_REPO", "")}}]}}))
if args[:2] == ["agent", "start"]:
    if env.get("HERDR_RESUME_FAIL") and ("--resume" in args or "--conversation" in args):  # no session to resume
        sys.stderr.write("herdr: claude exited: No conversation found\n"); sys.exit(1)
    if env.get("HERDR_UNSTARTED"):
        open(env["HERDR_LOG"] + ".started." + args[2], "w").write("1")
if args[:2] == ["tab", "create"]:
    print(json.dumps({"result": {"root_pane": {"pane_id": "w9:p1"}}}))
if args[:2] == ["agent", "get"]:
    if env.get("HERDR_HANG"):
        import time; time.sleep(60)
    flaky = env["HERDR_LOG"] + ".flaky"
    failed = int(open(flaky).read()) if os.path.exists(flaky) else 0
    if env.get("HERDR_DOWN") or failed < int(env.get("HERDR_FLAKY", 0)):
        open(flaky, "w").write(str(failed + 1))
        sys.stderr.write("herdr: no server\n"); sys.exit(1)
    if env.get("HERDR_GONE") or (env.get("HERDR_UNSTARTED") and not os.path.exists(env["HERDR_LOG"] + ".started." + args[2])):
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
    print(json.dumps({"result": {"agent": {"agent_status": status, "pane_id": "w9:p1", "agent_session": {"value": env.get("HERDR_SESSION", "sess-1")}}}}))
"""


STUB_CLEANUP = """#!/bin/sh
echo "$@" >> "$CLEANUP_LOG"
[ -z "$CLEANUP_FAIL" ] || { echo "blockers: a live session"; echo "cleanup exploded" >&2; exit 1; }
"""
