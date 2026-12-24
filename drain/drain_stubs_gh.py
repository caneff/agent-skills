"""The fake `gh` of the `drain` suites, over a JSON state file."""
# test-only: the drain suites' fake gh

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
elif args[0] == "api" and re.search(r"/pulls/\d+/files", args[-1]):
    out([[dict(filename="drain/drain.py")]])
elif args[0] == "api" and "/contents/AGENTS.md?ref=" in args[-1]:
    # `FUZZ` (a check's state) also declares `fuzz` advisory on the base branch
    if not os.environ.get("FUZZ"):
        sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    print("## End-to-end seam\n\n- **Advisory checks**: `fuzz`\n")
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
    elif re.search(r"/issues/\d+/sub_issues\?", url):
        up = int(re.search(r"/issues/(\d+)/", url).group(1))
        out([[dict(number=int(n), state=i["state"], title=i["title"], body=i["body"], labels=names(i),
                   assignees=[dict(login=a) for a in i.get("assignees", [])])
              for n, i in state["issues"].items() if i.get("parent") == up]])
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
    out([dict(number=100 + i, body=b) for i, b in enumerate(state.get("merged_prs", {}).get(opt("--base"), []))])
elif args[:2] == ["pr", "list"]:
    # FAIL_PR_LIST: every read fails, or with `dispatched` those after the first dispatch, or
    # with a branch that branch's
    fails = os.environ.get("FAIL_PR_LIST")
    if fails == "dispatched" and not os.path.exists(os.environ["DISPATCH_LOG"]):
        fails = None
    if fails in ("1", "dispatched", opt("--head")):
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
    if os.environ.get("FUZZ"):  # "FAILURE", or "PENDING": running for the first 30 reads
        pr["fuzz_reads"] = pr.get("fuzz_reads", 0) + 1
        save()
        running = os.environ["FUZZ"] == "PENDING" and pr["fuzz_reads"] <= 30
        sibling.append(dict(__typename="CheckRun", name="fuzz", detailsUrl=os.environ.get("FUZZ_URL", ""),
                            status="IN_PROGRESS" if running else "COMPLETED",
                            conclusion="" if running else os.environ["FUZZ"].replace("PENDING", "SUCCESS")))
    out({"isDraft": pr["draft"], "mergeStateStatus": pr["status"], "state": "OPEN",
         "statusCheckRollup": sibling + [dict(__typename="CheckRun", name="gate", status="COMPLETED",
                                    detailsUrl=os.environ.get("CHECK_URL", "https://github.com/o/r/actions/runs/777/job/1"),
                                    conclusion="SUCCESS" if green else os.environ.get("CHECK_CONCLUSION", "SUCCESS"))],
         "headRefOid": pr["head"], "url": pr["url"], "number": pr["number"],
         "baseRefName": pr.get("base", "main"), "headRefName": pr.get("branch", "implement-1"),
         "closingIssuesReferences": [dict(number=n) for n in pr["closes"]], "body": pr.get("body", ""),
         "mergeCommit": {"oid": "m" + pr["head"]}})
elif args[:2] == ["run", "rerun"]:
    # `RERUN_FAILS` makes the re-run red again; `RERUN_REFUSED` makes the call itself fail
    if os.environ.get("RERUN_REFUSED"):
        sys.stderr.write("fake gh: rerun refused\n"); sys.exit(1)
    assert "--failed" in args
    state.setdefault("reruns", []).append(args[2])
    state.setdefault("fuzz_at_rerun", state["prs"][next(iter(state["prs"]))].get("fuzz_reads", 0))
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
    base = pr.get("base", "main")
    if base.startswith("spec-"):  # the integration branch takes the head in, and its tickets stay open
        import subprocess
        def git(*a):
            return subprocess.check_output(["git", *a], cwd=os.environ["HERDR_REPO"], text=True).strip()
        git("fetch", "-q", "origin")
        tree = git("merge-tree", "--write-tree", "origin/" + base, pr["head"])
        git("push", "-q", "origin", git("commit-tree", tree, "-p", "origin/" + base, "-m", "squash") + ":refs/heads/" + base)
        state.setdefault("merged_prs", {}).setdefault(base, []).append(pr["body"])
        state.setdefault("merged_into", []).append([args[2], base])
    else:
        state.setdefault("merged", []).append([pr["closes"], pr["head"]])
    save()
else:
    sys.stderr.write("fake gh: unhandled %r\n" % args); sys.exit(2)
"""
