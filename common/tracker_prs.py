"""The PR and Actions-run half of `tracker.GhTracker`: `PullRequests` is a base class of it, so a
caller still asks one tracker. It reads and writes through the `_run`, `_json` and `_view` that
`GhTracker` defines, and `repo`."""

from collections.abc import Callable

from tracker_core import TrackerError

MERGED_LIMIT = 200  # `gh pr list --limit` for the merged PRs of one branch


class PullRequests:
    """`GhTracker`'s PR and run calls."""

    repo: str | None
    _run: Callable[..., str]
    _json: Callable[[list], object]
    _view: Callable[..., dict]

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
