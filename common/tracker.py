"""`GhTracker` runs `gh`; `MemoryTracker` (`tracker_memory.py`) answers the same calls from a list.
A `gh` that cannot answer (it failed, timed out, printed nothing or printed the wrong shape) raises
`TrackerError`, never an empty answer: an empty queue and an unreadable one are different facts.
Issues are GitHub REST objects. Names both adapters share are `tracker_core`'s; import them from
there."""

import json
import re
import time
from urllib.parse import quote

import shellcmd
from tracker_core import (
    CLAIMED_LABEL,
    CONNECT_PAUSE,
    CONNECT_SECONDS,
    TrackerError,
    add_edges,
    blocker_refs,
    connection_lost,
    edge_target,
    is_read,
    open_blockers,
    read_text,
    with_blocked_by,
)
from tracker_prs import PullRequests


def gh_text(args, cwd=None):
    """`gh <args>`'s stdout. A read that cannot connect to GitHub is asked again for
    `CONNECT_SECONDS`, then raises with the last error; a write is never asked again here."""
    deadline = time.monotonic() + CONNECT_SECONDS
    asked = 1
    while True:
        try:
            return shellcmd.gh(list(args), cwd=cwd).stdout
        except shellcmd.CmdError as exc:
            error = TrackerError(str(exc))
            if not (is_read(args) and connection_lost(error)):
                raise error from None
            if time.monotonic() + CONNECT_PAUSE >= deadline:
                raise TrackerError(
                    f"{error} (asked {asked} times over {CONNECT_SECONDS}s)"
                ) from None
        asked += 1
        time.sleep(CONNECT_PAUSE)


def _parsed(args, out):
    try:
        return json.loads(out or "null")
    except ValueError as exc:
        raise TrackerError(
            f"gh {' '.join(args)}: unreadable JSON ({type(exc).__name__}: {exc}); "
            f"stdout began: {out[:200]!r}"
        ) from None


class GhTracker(PullRequests):
    """One repo's issues, PRs and runs through `gh`. `run(args)` is the seam a test replaces;
    `repo_identity` also passes `cwd=`, so a replacement accepts that keyword."""

    def __init__(self, repo=None, run=gh_text):
        self.repo = repo
        self._run = run

    def _json(self, args):
        return _parsed(args, self._run(args))

    def _path(self, tail):
        return f"repos/{quote(self.repo, safe='/')}/{tail}"

    def _pages(self, path, what):
        """Every item of every page of `path`. Empty output is an error: `--slurp` prints `[[]]`
        for an empty list."""
        pages = self._json(["api", "--paginate", "--slurp", path])
        if not isinstance(pages, list) or not all(isinstance(p, list) for p in pages):
            raise TrackerError(f"gh answered with something other than pages of {what}")
        return [item for page in pages for item in page]

    def issues(self, label):
        """Every open issue with `label`, PRs included. REST, since `gh issue list` carries no
        `issue_dependencies_summary`; the label is percent-encoded because gh drops a raw `#` as a
        fragment and answers a broader queue."""
        return self._pages(
            self._path(
                f"issues?state=open&per_page=100&labels={quote(label, safe='')}"
            ),
            "issues",
        )

    def claimed(self):
        return self.issues(CLAIMED_LABEL)

    def issue(self, number):
        answer = self._json(["api", self._path(f"issues/{int(number)}")])
        if not isinstance(answer, dict) or "number" not in answer:
            raise TrackerError(f"issue #{number}: gh answered with no issue")
        return answer

    def state(self, number):
        """`"open"`, `"closed"`, or None when unreadable: a failed lookup is not a closed
        blocker."""
        try:
            return (self._json(["api", self._path(f"issues/{int(number)}")]) or {}).get(
                "state"
            )
        except TrackerError:
            return None

    def parent_link(self, ticket):
        """The issue `ticket` is a sub-issue of, or None on the endpoint's 404 (no link). Any other
        failure raises."""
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

    def native_edges(self, ticket):
        """`{blocker: "open" | "closed"}` over every native blocker: an in-repo one as its number,
        one in another repo as `owner/repo#N`. A closed blocker whose repo cannot be read is left
        out, being met wherever it lives. A bad entry, or an open one whose repo cannot be read,
        raises."""
        out = {}
        for b in self._pages(
            self._path(
                f"issues/{int(ticket['number'])}/dependencies/blocked_by?per_page=100"
            ),
            "issues",
        ):
            if not isinstance(b, dict) or not isinstance(b.get("number"), int):
                raise TrackerError("a native blocker came back malformed")
            state = b.get("state")
            if state not in ("open", "closed"):
                raise TrackerError(
                    f"native blocker #{b['number']} has no readable state: {state!r}"
                )
            url = str(b.get("repository_url") or "")
            if url.endswith(f"/repos/{self.repo}"):
                name = b["number"]
            elif found := re.search(r"/repos/([\w.-]+/[\w.-]+)$", url):
                name = f"{found.group(1)}#{b['number']}"
            elif state == "closed":
                continue
            else:
                raise TrackerError(
                    f"native blocker #{b['number']} has no readable repo: {url!r}"
                )
            out[name] = state
        return out

    def native_blockers(self, ticket):
        """The open blockers of `native_edges`, as a list."""
        return open_blockers(self.native_edges(ticket))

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

    def create_issue(self, title, body, labels, blockers=()):
        """File an issue and return its URL. The body gets a `## Blocked by` section and each of
        `blockers` a native edge; an edge that fails raises `BlockedByEdgeError` and the issue
        stays."""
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
        return self.create_issue(title, read_text(body_file), labels, blockers)

    def comment_from_file(self, number, body_file):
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

    def relabel(self, number, add, remove, unassign=None, assign=None):
        args = ["issue", "edit", str(number), "--repo", self.repo]
        for label in remove:
            args += ["--remove-label", label]
        for label in add:
            args += ["--add-label", label]
        if unassign:
            args += ["--remove-assignee", unassign]
        if assign:
            args += ["--add-assignee", assign]
        self._run(args)

    def closed_events(self, number):
        """The `closed` events of issue `number`, oldest first."""
        events = self._pages(self._path(f"issues/{int(number)}/events"), "events")
        if not all(isinstance(e, dict) for e in events):
            raise TrackerError(f"issue #{number}: an event came back malformed")
        return [e for e in events if e.get("event") == "closed"]

    def repo_identity(self, checkout):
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

    def workflow_texts(self):
        """The text of every workflow file in `.github/workflows` on the default branch; `[]` only
        when the directory does not exist (a 404). Any other failure raises."""
        try:
            entries = self._json(["api", self._path("contents/.github/workflows")])
        except TrackerError as exc:
            # Anchored on gh's trailing status: the repo name earlier in the message may hold "404".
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
        where = self._path(f"contents/{quote(path)}?ref={quote(ref, safe='')}")
        try:
            return self._run(["api", "-H", "Accept: application/vnd.github.raw", where])
        except TrackerError as exc:
            if not re.search(r"\(HTTP 404\)\s*$", str(exc)):
                raise
            return None

    def viewer_login(self):
        login = self._run(["api", "user", "--jq", ".login"]).strip()
        if not login:
            raise TrackerError("gh api user printed no login")
        return login

    def comment(self, number, body):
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
