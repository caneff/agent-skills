"""`MemoryTracker`: `tracker.GhTracker`'s answers from a list, for a test of a caller. Callers
import it from here: `tracker` does not pass it on."""
# test-only: the suites' in-memory tracker adapter

import datetime

from tracker_core import (
    CLAIMED_LABEL,
    TrackerError,
    add_edges,
    blocker_refs,
    labels,
    open_blockers,
    read_text,
    with_blocked_by,
)


class MemoryTracker:
    """`GhTracker`'s answers from a list of REST issue dicts. An issue may carry `parent` (a number)
    and `blockers` (open native blockers, or `{blocker: state}`); `prs` are `{number, url, head}`; `merged` maps a
    base branch to its merged PR bodies; `broken` maps an operation name (`op` or `op:<key>`, the
    key a ticket number or base branch) to the message it raises.
    `pr_views` maps a PR number to its `gh pr view` object, `pr_files` to its changed files
    (`run_hold`'s read), `pr_comments` to its comment bodies,
    `runs` is the workflow-run list and `logs` maps a run id to its failed log.
    `comments`, `merges` and the issues `create_issue` adds record what was written; a comment is
    also appended to its issue's own `comments`, as `issue_view` reads it back. An issue may carry
    `events` (its timeline). `identity` is the `(owner, name)` every checkout
    answers, `workflows` the text of each workflow file, `files` maps `(ref, path)`
    to a file's text, and `labels_defined` the repo's label names."""

    def __init__(
        self,
        issues=(),
        prs=(),
        viewer="me",
        merged=None,
        broken=None,
        repo="owner/repo",
        pr_views=None,
        pr_comments=None,
        runs=(),
        logs=None,
        identity=None,
        labels_defined=(),
        workflows=(),
        files=None,
        pr_files=None,
    ):
        self.repo = repo
        self._issues = {i["number"]: i for i in issues}
        self._prs = list(prs)
        self._viewer = viewer
        self._merged = merged or {}
        self._broken = broken or {}
        self._pr_views = pr_views or {}
        self._pr_comments = pr_comments or {}
        self._pr_files = pr_files or {}
        self._runs = list(runs)
        self._logs = logs or {}
        self._identity = identity
        self._workflows = list(workflows)
        self._files = files or {}
        self._labels_defined = set(labels_defined)
        self.edges = []  # (issue number, blocker as written) per native blocked-by edge added
        self.comments = []
        self.merges = []

    def _check(self, op, key=None):
        for name in (f"{op}:{key}", op):
            if name in self._broken:
                raise TrackerError(self._broken[name])

    def issues(self, label):
        self._check("issues")
        return [
            i
            for i in self._issues.values()
            if i["state"] == "open" and label in labels(i)
        ]

    def claimed(self):
        self._check("claimed")
        return self.issues(CLAIMED_LABEL)

    def issue(self, number):
        self._check("issue")
        if number not in self._issues:
            raise TrackerError(f"issue #{number}: Not Found (HTTP 404)")
        return self._issues[number]

    def state(self, number):
        return self._issues[number]["state"] if number in self._issues else None

    def parent_link(self, ticket):
        self._check("parent_link", ticket["number"])
        parent = self._issues.get(ticket["number"], {}).get("parent")
        return self._issues[parent] if parent else None

    def native_edges(self, ticket):
        """The stored `blockers`, in the form `GhTracker.native_edges` returns."""
        self._check("native_blockers", ticket["number"])
        stored = self._issues.get(ticket["number"], {}).get("blockers", [])
        return dict(
            stored if isinstance(stored, dict) else dict.fromkeys(stored, "open")
        )

    def native_blockers(self, ticket):
        return open_blockers(self.native_edges(ticket))

    def sub_issues(self, number):
        """The stored issues whose `parent` is `number`."""
        self._check("sub_issues", number)
        return [i for i in self._issues.values() if i.get("parent") == number]

    def merged_bodies(self, base):
        self._check("merged_bodies", base)
        return [m["body"] for m in self.merged_prs(base)]

    def merged_prs(self, base):
        """`merged`'s entries as `{number, body}`: a bare body takes the number 1000 + its place."""
        self._check("merged_bodies", base)
        return [
            m if isinstance(m, dict) else {"number": 1000 + i, "body": m}
            for i, m in enumerate(self._merged.get(base, []))
        ]

    def open_prs(self, head):
        self._check("open_prs")
        return [
            {"number": p["number"], "url": p["url"], "baseRefName": p.get("base")}
            for p in self._prs
            if p.get("head") == head
        ]

    def issue_view(self, number, fields):
        self._check("issue_view", number)
        if number not in self._issues:
            raise TrackerError(f"issue #{number}: Not Found (HTTP 404)")
        return {f: self._issues[number].get(f) for f in fields.split(",")}

    def pr_view(self, pr, fields):
        self._check("pr_view", pr)
        if pr not in self._pr_views:
            raise TrackerError(f"PR #{pr}: Not Found (HTTP 404)")
        return self._pr_views[pr]

    def pr_files(self, pr):
        self._check("pr_files", pr)
        if pr not in self._pr_files:
            raise TrackerError(f"PR #{pr}: Not Found (HTTP 404)")
        return list(self._pr_files[pr])

    def pr_comments(self, pr):
        self._check("pr_comments", pr)
        if pr not in self._pr_comments:
            raise TrackerError(f"PR #{pr}: Not Found (HTTP 404)")
        return list(self._pr_comments[pr])

    def runs(self, workflow, branch, event="schedule", limit=1):
        self._check("runs")
        return self._runs[:limit]

    def run_failed_log(self, run_id):
        self._check("run_failed_log", run_id)
        if run_id not in self._logs:
            raise TrackerError(f"run {run_id}: gh printed no log")
        return self._logs[run_id]

    def rerun_failed(self, run_id):
        self._check("rerun_failed", run_id)

    def create_issue(self, title, body, labels, blockers=()):
        self._check("create_issue")
        refs = blocker_refs(blockers, self.repo)
        number = max(self._issues, default=0) + 1
        self._issues[number] = {
            "number": number,
            "title": title,
            "body": with_blocked_by(body, refs, self.repo),
            "state": "open",
            "labels": [{"name": x} for x in labels],
        }
        url = f"https://github.com/{self.repo}/issues/{number}"
        add_edges(
            url,
            refs,
            lambda n, ref: (
                self._check("add_blocked_by", ref),
                self.edges.append((n, ref)),
            ),
        )
        return url

    def viewer_login(self):
        self._check("viewer_login")
        return self._viewer

    def comment(self, number, body):
        self._check("comment")
        self.comments.append((number, body))
        if number in self._issues:
            posted = self._issues[number].setdefault("comments", [])
            # One second apart, so a reader that sorts by time keeps the posting order.
            stamp = (
                datetime.datetime(2000, 1, 1) + datetime.timedelta(seconds=len(posted))
            ).isoformat()
            posted.append(
                {
                    "author": {"login": self._viewer},
                    "body": body,
                    "createdAt": stamp + "Z",
                    "isMinimized": False,
                }
            )

    def upsert_comment(self, number, prefix, body):
        self._check("upsert_comment", number)
        at = [
            k
            for k, (n, b) in enumerate(self.comments)
            if n == number and b.startswith(prefix)
        ]
        if not at:
            self.comment(number, body)
            return
        self.comments[at[-1]] = (number, body)
        posted = [
            c
            for c in self._issues.get(number, {}).get("comments", [])
            if c["body"].startswith(prefix)
        ]
        if posted:
            posted[-1]["body"] = body

    def create_issue_from_file(self, title, body_file, labels, blockers=()):
        return self.create_issue(title, read_text(body_file), labels, blockers)

    def comment_from_file(self, number, body_file):
        self.comment(number, read_text(body_file))

    def relabel(self, number, add, remove, unassign=None, assign=None):
        self._check("relabel", number)
        if number not in self._issues:
            raise TrackerError(f"issue #{number}: Not Found (HTTP 404)")
        i = self._issues[number]
        kept = [x for x in i["labels"] if x["name"] not in set(remove)]
        i["labels"] = kept + [
            {"name": a} for a in add if a not in {x["name"] for x in kept}
        ]
        if unassign:
            login = self._viewer if unassign == "@me" else unassign
            i["assignees"] = [
                a for a in i.get("assignees", []) if a.get("login") != login
            ]
        if assign:
            login = self._viewer if assign == "@me" else assign
            i.setdefault("assignees", []).append({"login": login})

    def closed_events(self, number):
        self._check("closed_events", number)
        if number not in self._issues:
            raise TrackerError(f"issue #{number}: Not Found (HTTP 404)")
        return [
            e
            for e in self._issues[number].get("events", [])
            if e.get("event") == "closed"
        ]

    def repo_identity(self, checkout):
        self._check("repo_identity")
        if self._identity is None:
            raise TrackerError(f"{checkout}: no repo identity")
        return self._identity

    def workflow_texts(self):
        self._check("workflow_texts")
        return list(self._workflows)

    def file_text(self, path, ref):
        self._check("file_text")
        return self._files.get((ref, path))

    def label_names(self):
        self._check("label_names")
        return set(self._labels_defined)

    def open_issues(self, fields, limit):
        self._check("open_issues")
        names = fields.split(",")
        return [
            {f: i.get(f) for f in names}
            for i in self._issues.values()
            if i["state"] == "open"
        ][:limit]

    def merge(self, pr, head):
        self._check("merge")
        self.merges.append((pr, head))
