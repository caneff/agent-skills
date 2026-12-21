# Promotion: moving prod to the default branch

Read this before you promote, or undo a promotion, in any repo that declares
a prod branch (`flow/claude/WORKFLOW.md` § Undoable or not). Work lands on
the default branch. The **prod branch** is the one the repo's
`**Prod branch**:` line names, and it is what users get.

The repo needs a GitHub Actions workflow named `ci.yml` that runs on a push
to the default branch: step 4 reads it, and without one every promotion is
refused.

## When

On Chris's word only ("promote"), and then with no second confirmation.
Nothing else moves the prod branch: no merge, no auto-ship, no urgent fix (it
goes through the default branch, and its promotion ships whatever else waits
there).

## Steps

Run them in this order from any checkout of the repo; none needs the prod
branch checked out. A command that fails is a refusal, never an empty answer.
Stop at a refusal and tell Chris the reason.

1. **Fetch**, and read the names and the one sha every later step uses:

   ```
   git fetch origin &&
     git remote set-head origin --auto &&
     default=$(git symbolic-ref --short refs/remotes/origin/HEAD) &&
     default=${default#origin/} &&
     slug=$(gh repo view "$(git remote get-url origin)" --json nameWithOwner --jq .nameWithOwner) &&
     sha=$(git rev-parse "origin/$default") &&
     echo "default=$default slug=$slug sha=$sha" &&
     git show "$sha:AGENTS.md" | grep -F '**Prod branch**:'
   ```

   **Refuse** unless it printed exactly one `**Prod branch**:` line, and set
   `prod` to the branch named in backticks on it.

   A new shell loses `default`, `slug`, `sha` and `prod`. Set them again from
   the values this step printed, never by running it again: a second run can
   read a newer sha than the one the checks passed.

2. **List what the prod branch lacks**, commits with the PR each came from:

   ```
   git log --reverse --format='%h %s' "origin/${prod:?}..${sha:?}"
   (set -o pipefail
    for c in $(git rev-list --reverse "origin/${prod:?}..${sha:?}"); do
      gh api "repos/${slug:?}/commits/$c/pulls" --jq '.[] | "#\(.number) \(.title)"' || exit 1
    done | uniq)
   ```

   An empty list from a `git log` that succeeded: run step 3 before you say
   anything, because a prod branch strictly ahead of the default branch also
   lists nothing. If step 3 passes, say there is nothing to promote, and stop.

3. **Refuse unless the prod branch is an ancestor of the default branch**:

   ```
   git merge-base --is-ancestor "origin/${prod:?}" "${sha:?}"
   ```

   A non-zero exit means the prod branch holds a commit the default branch
   lacks. Report those (`git log --oneline "${sha:?}..origin/${prod:?}"`).
   Nothing is forced.

4. **Refuse unless the default branch's latest CI run is green**:

   ```
   gh run list --repo "${slug:?}" --workflow ci.yml --branch "${default:?}" --event push --limit 1 --json headSha,status,conclusion,url
   ```

   Green is one run whose `headSha` is `$sha`, `status` `completed` and
   `conclusion` `success`. Anything else is a refusal that names what was
   read: a failed or cancelled run, one still going, no run, or a latest run
   for another commit, which says nothing about this one.

5. **Fast-forward the prod branch and push**, naming the sha the checks read:

   ```
   git push origin "${sha:?}:refs/heads/${prod:?}"
   ```

   A plain push: git refuses it if it is not a fast-forward. Never add
   `--force`. Keep the `:?`: a push with an empty sha deletes the prod branch.

6. **Report** the list from step 2 and the new prod sha
   (`git fetch origin && git rev-parse "origin/${prod:?}"`).

## Rollback

A bad promotion is undone on the default branch: revert or fix the commit
there, then promote again. The prod branch is never moved back.
