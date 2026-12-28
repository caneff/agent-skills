"""The PR and Actions-run half of `tracker.GhTracker`: `PullRequests` is its base class, so a
caller still asks one tracker."""

from collections.abc import Callable

from tracker_core import TrackerError

MERGED_LIMIT = 200


class PullRequests:
    """`GhTracker`'s PR and run calls."""

    repo: str | None
    _run: Callable[..., str]
    _json: Callable[[list], object]
    _view: Callable[..., dict]

    def _merged(self, base, fields):
        """`gh pr list`'s PRs merged into `base`. A full page raises: it may be cut off, and a
        caller that checks every PR must not read a partial answer as complete."""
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
        return [pr.get("body") or "" for pr in self._merged(base, "body")]

    def merged_prs(self, base):
        prs = self._merged(base, "number,body")
        if not all(isinstance(pr.get("number"), int) for pr in prs):
            raise TrackerError("the merged-PR list held an entry with no number")
        return [{"number": pr["number"], "body": pr.get("body") or ""} for pr in prs]

    def open_prs(self, head):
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
                "number,url,baseRefName,isDraft",
            ]
        )
        if not isinstance(prs, list):
            raise TrackerError("the open-PR list was not a list")
        return prs

    def pr_view(self, pr, fields):
        """`gh pr view`'s object with `fields`. `pr` may be a number, a URL or a branch."""
        return self._view("pr", pr, fields)

    def pr_comments(self, pr):
        """The bodies of PR `pr`'s comments, oldest first."""
        comments = self._view("pr", pr, "comments").get("comments")
        if not isinstance(comments, list) or not all(
            isinstance(c, dict) for c in comments
        ):
            raise TrackerError(f"PR #{pr}: gh answered with no list of comments")
        return [c.get("body") or "" for c in comments]

    def runs(self, workflow, branch, event="schedule", limit=1):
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
        text = self._run(
            ["run", "view", str(run_id), "--repo", self.repo, "--log-failed"]
        )
        if not text.strip():
            raise TrackerError(f"run {run_id}: gh printed no log")
        return text.strip()

    def rerun_failed(self, run_id):
        self._run(["run", "rerun", str(run_id), "--repo", self.repo, "--failed"])

    def search_prs(self, since, limit):
        """The `repository` of up to `limit` PRs the viewer authored since `since` (`YYYY-MM-DD`),
        across every repo. `limit` is gh's own cap: the caller checks for a cut-off."""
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
