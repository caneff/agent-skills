"""The one way a Python script asks GitHub about its issues, PRs and workflow runs, and writes
comments, issues and merges back (#1785, #1786, spec #1730).

`GhTracker` runs `gh`; `MemoryTracker` (`tracker_memory.py`) answers the same calls from a list, so
a test of a caller drives the real seam without faking a binary. A `gh` that cannot answer (it
failed, timed out, printed nothing, or printed something that is not the shape asked for) raises
`TrackerError`: never an empty answer, since an empty queue and an unreadable one are different
facts. Issues are GitHub REST objects. `TrackerError` and the other names both adapters share are
`tracker_core`'s, and a caller imports them from there."""

import json
import re
from urllib.parse import quote

import shellcmd
from tracker_core import (
    CLAIMED_LABEL,
    TrackerError,
    add_edges,
    blocker_refs,
    edge_target,
    read_text,
    with_blocked_by,
)


def gh_text(args, cwd=None):
    """`gh <args>`'s stdout, run in `cwd` when given. Raises TrackerError when gh cannot answer: the
    one place a `CmdError` becomes a `TrackerError`."""
    try:
        return shellcmd.gh(list(args), cwd=cwd).stdout
    except shellcmd.CmdError as exc:
        raise TrackerError(str(exc)) from None


def _parsed(args, out):
    """`out` parsed as JSON, empty output being None. Raises TrackerError on unreadable JSON."""
    try:
        return json.loads(out or "null")
    except ValueError as exc:
        raise TrackerError(
            f"gh {' '.join(args)}: unreadable JSON ({type(exc).__name__}: {exc}); "
            f"stdout began: {out[:200]!r}"
        ) from None


def gh_json(args):
    """`gh <args>` parsed as JSON (empty output is None). Raises TrackerError when gh cannot answer."""
    return _parsed(args, gh_text(args))


MERGED_LIMIT = 200  # `gh pr list --limit` for the merged PRs of one branch


class GhTracker:
    """The issues, PRs and runs of one repo, read and written through `gh`. Every call goes through
    `run(args)`, which returns gh's stdout and is the seam a test of this adapter replaces;
    `repo_identity` alone passes `cwd=<checkout>` too, so a replacement accepts that keyword."""

    def __init__(self, repo=None, run=gh_text):
        self.repo = repo
        self._run = run

    def _json(self, args):
        return _parsed(args, self._run(args))

    def _path(self, tail):
        return f"repos/{quote(self.repo, safe='/')}/{tail}"

    def _pages(self, path, what):
        """Every item of every page of `path`. A non-list page is an error, and so is empty output:
        `--slurp` prints `[[]]` for an empty list, so nothing printed is no answer."""
        pages = self._json(["api", "--paginate", "--slurp", path])
        if not isinstance(pages, list) or not all(isinstance(p, list) for p in pages):
            raise TrackerError(f"gh answered with something other than pages of {what}")
        return [item for page in pages for item in page]

    def issues(self, label):
        """Every open issue with `label` (pull requests included), from the REST endpoint: the
        GraphQL one `gh issue list` uses carries no `issue_dependencies_summary`. The label is
        percent-encoded, since a raw `#` is a fragment marker gh drops, answering a broader queue."""
        return self._pages(
            self._path(
                f"issues?state=open&per_page=100&labels={quote(label, safe='')}"
            ),
            "issues",
        )

    def claimed(self):
        """Every open issue carrying the in-progress label: the one claimed-queue read."""
        return self.issues(CLAIMED_LABEL)

    def issue(self, number):
        """One issue's REST object."""
        answer = self._json(["api", self._path(f"issues/{int(number)}")])
        if not isinstance(answer, dict) or "number" not in answer:
            raise TrackerError(f"issue #{number}: gh answered with no issue")
        return answer

    def state(self, number):
        """`"open"`, `"closed"`, or None when it cannot be read: a number that names nothing here is
        not a closed blocker, and neither is a failed lookup."""
        try:
            return (self._json(["api", self._path(f"issues/{int(number)}")]) or {}).get(
                "state"
            )
        except TrackerError:
            return None

    def parent_link(self, ticket):
        """The issue `ticket` is a sub-issue of, or None on the endpoint's 404 (no link). Any other
        failure raises: a call that did not answer is not "no parent"."""
        try:
            answer = self._json(
                ["api", self._path(f"issues/{int(ticket['number'])}/parent")]
            )
        except TrackerError as exc:
            # gh's own status marker, not a bare "404": a failed call's message can carry a URL.
            if "(HTTP 404)" in str(exc):
                return None
            raise
        if not isinstance(answer, dict) or "number" not in answer:
            raise TrackerError("the parent endpoint answered with no issue")
        return answer

    def native_blockers(self, ticket):
        """Open native blockers: an in-repo one as its number, one in another repo as
        `owner/repo#N` (a bare number there would name an issue here). A closed blocker in any
        repo is met. A bad entry, or a foreign one whose repo cannot be read, raises."""
        out = []
        for b in self._pages(
            self._path(
                f"issues/{int(ticket['number'])}/dependencies/blocked_by?per_page=100"
            ),
            "issues",
        ):
            if not isinstance(b, dict) or not isinstance(b.get("number"), int):
                raise TrackerError("a native blocker came back malformed")
            if b.get("state") == "closed":  # met, in any repo
                continue
            url = str(b.get("repository_url") or "")
            if url.endswith(f"/repos/{self.repo}"):
                name = b["number"]
            elif found := re.search(r"/repos/([\w.-]+/[\w.-]+)$", url):
                name = f"{found.group(1)}#{b['number']}"
            else:
                raise TrackerError(
                    f"native blocker #{b['number']} has no readable repo: {url!r}"
                )
            if b.get("state") == "open":
                out.append(name)
        return out

    def _merged(self, base, fields):
        """`gh pr list`'s answer for the PRs merged into `base`, which is a list, and not as long
        as the read's limit: a longer one may be cut off, and a caller that checks every PR must
        not read a partial answer as a complete one."""
        prs = self._json(
            [
                "pr",
                "list",
                "--repo",
                self.repo,
                "--base",
                base,
                "--state",
                "merged",
                "--json",
                fields,
                "--limit",
                str(MERGED_LIMIT),
            ]
        )
        if not isinstance(prs, list):
            raise TrackerError("the merged-PR list was not a list")
        if len(prs) >= MERGED_LIMIT:
            raise TrackerError(
                f"{len(prs)} PRs merged into {base}: the list may be cut off"
            )
        return [pr for pr in prs if isinstance(pr, dict)]

    def merged_bodies(self, base):
        """The bodies of the PRs merged into `base`."""
        return [pr.get("body") or "" for pr in self._merged(base, "body")]

    def merged_prs(self, base):
        """`[{number, body}]` for the PRs merged into `base`; an entry with no number raises."""
        prs = self._merged(base, "number,body")
        if not all(isinstance(pr.get("number"), int) for pr in prs):
            raise TrackerError("the merged-PR list held an entry with no number")
        return [{"number": pr["number"], "body": pr.get("body") or ""} for pr in prs]

    def open_prs(self, head):
        """`[{number, url, baseRefName}]` for the open PRs from branch `head`."""
        prs = self._json(
            [
                "pr",
                "list",
                "--repo",
                self.repo,
                "--head",
                head,
                "--state",
                "open",
                "--json",
                "number,url,baseRefName",
            ]
        )
        if not isinstance(prs, list):
            raise TrackerError("the open-PR list was not a list")
        return prs

    def _view(self, kind, number, fields):
        answer = self._json(
            [kind, "view", str(number), "--repo", self.repo, "--json", fields]
        )
        if not isinstance(answer, dict):
            raise TrackerError(
                f"gh {kind} view {number}: answered with something other than an object"
            )
        return answer

    def issue_view(self, number, fields):
        """`gh issue view`'s object with the comma-separated `fields` (`body,comments` carries each
        comment's author, time and hidden marker, which the REST object does not)."""
        return self._view("issue", number, fields)

    def pr_view(self, pr, fields):
        """`gh pr view`'s object with `fields`. `pr` may be a number, a URL or a branch."""
        return self._view("pr", pr, fields)

    def pr_comments(self, pr):
        """The bodies of PR `pr`'s comments, oldest first; a comment with no body reads as ''."""
        comments = self._view("pr", pr, "comments").get("comments")
        if not isinstance(comments, list) or not all(
            isinstance(c, dict) for c in comments
        ):
            raise TrackerError(f"PR #{pr}: gh answered with no list of comments")
        return [c.get("body") or "" for c in comments]

    def runs(self, workflow, branch, event="schedule", limit=1):
        """The newest `limit` runs of `workflow` on `branch` for `event`, as gh's run objects."""
        runs = self._json(
            [
                "run",
                "list",
                "--repo",
                self.repo,
                "--workflow",
                workflow,
                "--event",
                event,
                "--branch",
                branch,
                "--limit",
                str(limit),
                "--json",
                "databaseId,status,conclusion,headSha,createdAt,url",
            ]
        )
        if not isinstance(runs, list):
            raise TrackerError("the run list was not a list")
        return runs

    def run_failed_log(self, run_id):
        """The failed steps' log of run `run_id`. An empty log raises: nothing to read is not a log."""
        text = self._run(
            ["run", "view", str(run_id), "--repo", self.repo, "--log-failed"]
        )
        if not text.strip():
            raise TrackerError(f"run {run_id}: gh printed no log")
        return text.strip()

    def rerun_failed(self, run_id):
        """Re-run the failed jobs of Actions run `run_id` (`gh run rerun --failed`)."""
        self._run(["run", "rerun", str(run_id), "--repo", self.repo, "--failed"])

    def create_issue(self, title, body, labels, blockers=()):
        """File an issue and return its URL. The body ends with a `## Blocked by` section
        (`with_blocked_by`), and each of `blockers` gets a native edge once the issue exists; an
        edge that fails raises `BlockedByEdgeError` and the issue stays."""
        refs = blocker_refs(blockers, self.repo)
        body = with_blocked_by(body, refs, self.repo)
        args = [
            "issue",
            "create",
            "--repo",
            self.repo,
            "--title",
            title,
            "--body",
            body,
        ]
        for label in labels:
            args += ["--label", label]
        url = self._run(args).strip()
        if not url:
            raise TrackerError("gh issue create printed no URL")
        add_edges(
            url,
            refs,
            lambda number, ref: self._run(
                [
                    "issue",
                    "edit",
                    str(number),
                    "--repo",
                    self.repo,
                    "--add-blocked-by",
                    edge_target(ref),
                ]
            ),
        )
        return url

    def create_issue_from_file(self, title, body_file, labels, blockers=()):
        """`create_issue` with the body read from `body_file`; returns the URL."""
        return self.create_issue(title, read_text(body_file), labels, blockers)

    def comment_from_file(self, number, body_file):
        """`comment` with the body read by gh from `body_file`."""
        self._run(
            [
                "issue",
                "comment",
                str(number),
                "--repo",
                self.repo,
                "--body-file",
                body_file,
            ]
        )

    def relabel(self, number, add, remove, unassign=None):
        """Add the labels `add`, remove the labels `remove` and, when `unassign` names a login
        (`@me` included), drop that assignee, in one `gh issue edit`."""
        args = ["issue", "edit", str(number), "--repo", self.repo]
        for label in remove:
            args += ["--remove-label", label]
        for label in add:
            args += ["--add-label", label]
        if unassign:
            args += ["--remove-assignee", unassign]
        self._run(args)

    def closed_events(self, number):
        """The `closed` events of issue `number`, every page, oldest first."""
        events = self._pages(self._path(f"issues/{int(number)}/events"), "events")
        if not all(isinstance(e, dict) for e in events):
            raise TrackerError(f"issue #{number}: an event came back malformed")
        return [e for e in events if e.get("event") == "closed"]

    def repo_identity(self, checkout):
        """`(owner login, name)` of the GitHub repo the checkout `checkout` is a clone of. A reply
        that does not name both raises."""
        try:
            reply = _parsed(
                ["repo", "view"],
                self._run(["repo", "view", "--json", "owner,name"], cwd=checkout),
            )
            owner, name = reply["owner"]["login"], reply["name"]
        except (KeyError, TypeError):
            raise TrackerError(
                "gh repo view: the reply does not name an owner and a repo"
            ) from None
        if not isinstance(owner, str) or not isinstance(name, str):
            raise TrackerError(
                "gh repo view: the reply does not name an owner and a repo"
            )
        return owner, name

    def label_names(self):
        """The set of the repo's label names (up to 1000)."""
        rows = self._json(
            ["label", "list", "--repo", self.repo, "--limit", "1000", "--json", "name"]
        )
        if not isinstance(rows, list) or not all(
            isinstance(r, dict) and "name" in r for r in rows
        ):
            raise TrackerError(
                "gh label list answered with something other than named labels"
            )
        return {r["name"] for r in rows}

    def open_issues(self, fields, limit):
        """The open issues as `gh issue list --json <fields>` prints them, at most `limit`."""
        rows = self._json(
            [
                "issue",
                "list",
                "--repo",
                self.repo,
                "--state",
                "open",
                "--limit",
                str(limit),
                "--json",
                fields,
            ]
        )
        if not isinstance(rows, list):
            raise TrackerError(
                "gh issue list answered with something other than a list"
            )
        return rows

    def search_prs(self, since, limit):
        """The `repository` of up to `limit` PRs the viewer authored since `since` (`YYYY-MM-DD`),
        across every repo; the caller owns the cut-off check, since `limit` is gh's own cap."""
        rows = self._json(
            [
                "search",
                "prs",
                "--author",
                "@me",
                "--created",
                f">={since}",
                "--json",
                "repository",
                "--limit",
                str(limit),
            ]
        )
        if not isinstance(rows, list):
            raise TrackerError(
                "gh search prs answered with something other than a list"
            )
        return rows

    def workflow_texts(self):
        """The text of every workflow file in `.github/workflows` on the repo's default branch; `[]`
        only when the directory does not exist (a 404). Any other failure raises: an unreadable
        directory is not a repo with no workflows."""
        try:
            entries = self._json(["api", self._path("contents/.github/workflows")])
        except TrackerError as exc:
            # gh's own status ends the message; the command before it names the repo, whose name may hold "404".
            if not re.search(r"\(HTTP 404\)\s*$", str(exc)):
                raise
            self._json(
                ["api", f"repos/{quote(self.repo, safe='/')}"]
            )  # a 404 for the whole repo raises here
            return []
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) for e in entries
        ):
            raise TrackerError("the workflow directory listing was not a list of files")
        files = [
            e
            for e in entries
            if e.get("type") == "file"
            and str(e.get("name", "")).endswith((".yml", ".yaml"))
        ]
        if not all(isinstance(e.get("path"), str) for e in files):
            raise TrackerError("a workflow directory entry named no path")
        return [
            self._run(
                [
                    "api",
                    "-H",
                    "Accept: application/vnd.github.raw",
                    self._path(f"contents/{quote(e['path'])}"),
                ]
            )
            for e in files
        ]

    def file_text(self, path, ref):
        """The text of `path` as committed at `ref`; `None` when gh answers 404 for it."""
        where = self._path(f"contents/{quote(path)}?ref={quote(ref, safe='')}")
        try:
            return self._run(["api", "-H", "Accept: application/vnd.github.raw", where])
        except TrackerError as exc:
            if not re.search(r"\(HTTP 404\)\s*$", str(exc)):
                raise
            return None

    def viewer_login(self):
        """The login `gh` is authenticated as."""
        login = self._run(["api", "user", "--jq", ".login"]).strip()
        if not login:
            raise TrackerError("gh api user printed no login")
        return login

    def comment(self, number, body):
        """Comment on issue or PR `number`."""
        self._run(
            ["issue", "comment", str(number), "--repo", self.repo, "--body", body]
        )

    def upsert_comment(self, number, prefix, body):
        """One note kept current: edit the viewer's own latest comment on issue or PR `number`
        that starts with `prefix` to read `body`, else post `body` as a new comment."""
        login = self.viewer_login()
        comments = self._pages(self._path(f"issues/{int(number)}/comments"), "comments")
        if not all(
            isinstance(c, dict)
            and isinstance(c.get("id"), int)
            and isinstance(c.get("body"), str)
            and isinstance(c.get("user"), (dict, type(None)))
            for c in comments
        ):
            raise TrackerError(
                f"#{number}: a comment came back without an id, a body or a user"
            )
        mine = [
            c
            for c in comments
            if (c["user"] or {}).get("login") == login and c["body"].startswith(prefix)
        ]
        if not mine:
            self.comment(number, body)
            return
        self._run(
            [
                "api",
                "-X",
                "PATCH",
                self._path(f"issues/comments/{mine[-1]['id']}"),
                "-f",
                f"body={body}",
            ]
        )

    def merge(self, pr, head):
        """Squash-merge `pr`, only if its head is still `head`."""
        self._run(
            [
                "pr",
                "merge",
                str(pr),
                "--repo",
                self.repo,
                "--squash",
                "--match-head-commit",
                head,
            ]
        )
