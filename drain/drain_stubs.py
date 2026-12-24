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
# closed, no PR), DISPATCH_REFUSE, REFUSE_TICKETS (each refused as an answer about it), DRAFT_TICKETS, STATUS (merge state),
# NO_ANCHOR / UNCLOSED (what the PR's closing keywords leave out), EXTRA_CLOSE
# (tickets the PR closes that were never in the bundle), RESET_TO_OLD (build on
# the commit before main's tip), PR_AGENTS (the `AGENTS.md` the PR
# commits in place of main's), SEAM_AT (the PR body's lines after its
# `Closes`, `{head}` standing for the PR's head), DOOR (the body's door line,
# two-way unless set; empty leaves it out), PR_BASE (the base a slice's PR names in place
# of its integration branch), NO_SPEC_CLOSE (a one-slice spec's PR leaves the spec out). A
# slice (a ticket with a `parent`) builds on `spec-<p>` when origin has it.
STUB_DISPATCH = r"""#!/usr/bin/env python3
import json, os, subprocess, sys
env, argv = os.environ, sys.argv[1:]
repo = argv[argv.index("--repo") + 1]
if "--branch-only" in argv:  # a spec's integration branch alone: its slices are dispatched one by one
    if env.get("BRANCH_REFUSE"):
        sys.stderr.write("implement-dispatch: #1 has no sub-issue\n"); sys.exit(65)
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
if "--await-slot" in argv:  # waits for room, dispatching nothing
    with open(env["DISPATCH_LOG"] + ".await", "a") as f:
        f.write(json.dumps(argv) + "\n")
    if int(env.get("AWAIT_BOUND_TIMES", "0")) >= open(env["DISPATCH_LOG"] + ".await").read().count("\n"):
        sys.stderr.write("implement-dispatch: still no room after 1800s: 28 implement sessions are live\n"); sys.exit(69)
    if env.get("AWAIT_FAIL"):
        sys.stderr.write("implement-dispatch: herdr agent list failed or timed out, so the live implement sessions cannot be counted\n"); sys.exit(1)
    sys.exit(0)
tickets = [a for a in argv if a.isdigit()]
n = str(min(int(t) for t in tickets))
with open(env["DISPATCH_LOG"], "a") as f:
    f.write(json.dumps({"n": n, "tickets": tickets, "argv": argv, "antigravity_agent": env.get("ANTIGRAVITY_AGENT")}) + "\n")
if int(env.get("AT_CAP_TIMES", "0")) >= open(env["DISPATCH_LOG"]).read().count("\n"):
    sys.stderr.write("implement-dispatch: 28 implement sessions are live, at the cap of 28; dispatch again when one lands\n"); sys.exit(69)
if env.get("DISPATCH_REFUSE"):
    sys.stderr.write("implement-dispatch: no herdr server is running (herdr status)\n"); sys.exit(1)
if env.get("GEMINI_QUOTA_REFUSE") and "--backend" in argv and argv[argv.index("--backend") + 1] == "agy":
    sys.stderr.write("implement-dispatch: gemini weekly usage is 95% (at or above 80%, reset 1700000000); refusing without claiming\n"); sys.exit(1)
for t in tickets:
    if t in env.get("REFUSE_TICKETS", "").split():
        sys.stderr.write("implement-dispatch: #%s is labelled needs-info\n" % t); sys.exit(65)
branch = "implement-" + n
wt = os.path.join(repo, ".claude", "worktrees", branch)
if os.path.exists(wt):
    sys.stderr.write("implement-dispatch: %s already exists\n" % wt); sys.exit(65)
if subprocess.run(["git", "show-ref", "-q", "--verify", "refs/heads/" + branch], cwd=repo).returncode == 0:
    sys.stderr.write("implement-dispatch: branch %s already exists\n" % branch); sys.exit(65)
if env.get("READ_FAIL_TICKETS") and n in env["READ_FAIL_TICKETS"].split():
    left = int(env.get("READ_FAIL_TIMES", "99"))
    seen = open(env["DISPATCH_LOG"]).read().count('"n": "%s"' % n)
    if seen <= left:  # the first READ_FAIL_TIMES dispatches of this ticket fail their read
        sys.stderr.write("implement-dispatch: could not read #%s's body to check its blockers: timed out after 15s (after 3 tries)\n" % n)
        sys.exit(75)
st = json.load(open(env["FAKE_STATE"]))
parent = st["issues"][n].get("parent")  # a slice builds on its spec's integration branch when there is one
integration = bool(parent) and bool(subprocess.check_output(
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
if integration:
    subprocess.run(["git", "fetch", "-q", "origin"], cwd=repo, check=True)
    subprocess.run(["git", "config", "branch.%s.base" % branch, base], cwd=repo, check=True)
subprocess.run(["git", "worktree", "add", "-q", "--no-track", "-b", branch, wt, "origin/" + base], cwd=repo, check=True)
if env.get("DISPATCH_FAIL_AFTER_CLAIM"):
    sys.stderr.write("herdr agent start failed after the workspace exists\n"); sys.exit(1)
if "--subagent" in argv:  # prepares only: the host session starts the worker
    is_agy = "--backend" in argv and argv[argv.index("--backend") + 1] == "agy"
    model = argv[argv.index("--model") + 1] if "--model" in argv else ("pro" if is_agy else "sonnet")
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
if parent and not integration and not env.get("NO_SPEC_CLOSE"):  # the closing check of a one-slice spec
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
# HERDR_HOLD_FILE (`working` for as long as that file exists),
# FIX_AFTER_POLLS (a prompt naming a DIRTY PR has the worker push a commit to ticket 1's PR once
# that many `agent get` polls have been answered, the PR then reading FIX_STATUS, default CLEAN; a
# prompt naming a red run has it push the same way, the PR's status left as it is), FIX_PROMPT_FAILS
# (the first such prompt is delivered, and herdr still reports a failure).
# The hand of a spec's finish also acts as its worker: it makes the worktree on `spec-<n>`,
# merges main in and opens the integration PR, closing the spec and its slices, by the same
# FAIL_TICKETS (the spec's number), DOOR, SEAM_AT and PR_ON_PROMPT knobs as a ticket's, and
# LEAVE_OUT (the tickets its PR does not close).
# Every call is logged.
STUB_HERDR = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
env = os.environ
with open(env["HERDR_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
if args[:2] == ["agent", "prompt"] and args[3].startswith("Unattended drain, no controller above you"):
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
    if "references/finish.md" in args[3]:
        def git(*a, cwd=tree):
            return subprocess.check_output(["git", *a], cwd=cwd, text=True).strip()
        repo, branch = env["HERDR_REPO"], "spec-%d" % lowest
        git("fetch", "-q", "origin", cwd=repo)
        git("worktree", "add", "-q", "--detach", tree, "origin/main", cwd=repo)
        git("switch", "-q", branch)
        if tickets not in env.get("FAIL_TICKETS", "").split():
            git("merge", "-q", "--no-edit", "origin/main")
            git("commit", "-q", "--allow-empty", "-m", "fix round")
            git("push", "-q", "origin", branch)
            st = json.load(open(env["FAKE_STATE"]))
            closes = [lowest] + [int(n) for n, i in st["issues"].items() if i.get("parent") == lowest]
            closes = [n for n in closes if str(n) not in env.get("LEAVE_OUT", "").split()]
            head = git("rev-parse", "HEAD")
            body = "\n".join(["Closes #%d" % n for n in closes] + [env.get("DOOR", "Door: two-way: nothing"),
                              env.get("SEAM_AT", "").replace("{head}", head)])
            where = "held_prs" if env.get("PR_ON_PROMPT") else "prs"
            st.setdefault(where, {})[branch] = {
                "number": 100 + lowest, "url": "https://example.test/pull/%d" % (100 + lowest), "head": head,
                "closes": closes, "draft": False, "status": "CLEAN", "branch": branch, "base": "main", "body": body}
            json.dump(st, open(env["FAKE_STATE"], "w"))
elif args[:2] == ["agent", "prompt"] and env.get("PR_ON_PROMPT"):  # not the hand of the bundle
    st = json.load(open(env["FAKE_STATE"]))
    st["prs"].update(st.pop("held_prs", {}))
    json.dump(st, open(env["FAKE_STATE"], "w"))
fix = env["HERDR_LOG"] + ".fix"  # the polls left before the prompted worker pushes
if args[:2] == ["agent", "prompt"] and env.get("FIX_AFTER_POLLS") and ("is DIRTY" in args[3] or "on the PR merged into main" in args[3]):
    open(fix, "w").write(env["FIX_AFTER_POLLS"])
    open(fix + ".status", "w").write(env.get("FIX_STATUS", "CLEAN") if "is DIRTY" in args[3] else "")
    if env.get("FIX_PROMPT_FAILS") and not os.path.exists(fix + ".failed"):
        open(fix + ".failed", "w").close()
        sys.stderr.write("herdr: timed out\n"); sys.exit(1)
if args[:2] == ["agent", "get"] and os.path.exists(fix):
    left = int(open(fix).read())
    if left:
        open(fix, "w").write(str(left - 1))
    else:
        import subprocess
        os.remove(fix)
        wt = os.path.join(env["HERDR_REPO"], ".claude", "worktrees", "implement-1")
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "fix round"], cwd=wt, check=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:implement-1"], cwd=wt, check=True)
        st = json.load(open(env["FAKE_STATE"]))
        pr = st["prs"]["implement-1"]
        pr.update(status=open(fix + ".status").read() or pr["status"], head=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=wt, text=True).strip())
        json.dump(st, open(env["FAKE_STATE"], "w"))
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
    held = os.path.exists(env.get("HERDR_HOLD_FILE", "/nonexistent"))
    status = "working" if held or seen < int(env.get("HERDR_WORKING_POLLS", 0)) else env.get("HERDR_STATUS", "idle")
    print(json.dumps({"result": {"agent": {"agent_status": status, "pane_id": "w9:p1", "agent_session": {"value": env.get("HERDR_SESSION", "sess-1")}}}}))
"""


STUB_CLEANUP = """#!/bin/sh
echo "$@" >> "$CLEANUP_LOG"
[ -z "$CLEANUP_FAIL" ] || { echo "blockers: a live session"; echo "cleanup exploded" >&2; exit 1; }
"""
