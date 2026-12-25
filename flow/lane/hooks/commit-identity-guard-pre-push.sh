#!/bin/sh
# lane commit-identity pre-push guard. Installed as
# hooks/commit-identity-guard-pre-push by implement-dispatch, which also
# makes pre-push call it. The pre-commit guard (commit-identity-guard.sh)
# fires only on `git commit`, so a rebase, cherry-pick or other replay can
# rewrite a commit's email past it, and the lane rebases before every push.
# This hook checks author and committer email of every commit about to be
# pushed against the checkout's configured value, read with `-c` overrides
# stripped, since those are what it guards against. A commit this checkout
# never authored (imported, co-authored) is refused too, as intended; use
#   COMMIT_IDENTITY_OVERRIDE="<why>" git push ...
# there (the reason is required and is printed).

if [ -n "${COMMIT_IDENTITY_OVERRIDE:-}" ]; then
  echo "commit-identity guard (pre-push): override in effect — $COMMIT_IDENTITY_OVERRIDE" >&2
  exit 0
fi

configured=$(env -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT git config user.email)
if [ -z "$configured" ]; then
  echo "commit-identity guard (pre-push): refused — no user.email is configured for this checkout; set it in the repo config (git config user.email <addr>) before pushing." >&2
  exit 1
fi

# A fixture identity configured on a checkout outside every temp root is
# refused: commit-identity-guard.sh says why, and why an unresolvable root is
# skipped.
configured_name=$(env -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT git config user.name)
fixture=
case "$configured" in t@t|t@example.*) fixture="user.email '$configured'" ;; esac
[ "$configured_name" = t ] && fixture="${fixture:+$fixture and }user.name 't'"
if [ -n "$fixture" ]; then
  top=$(cd "$(git rev-parse --show-toplevel)" && pwd -P)
  inside=
  for root in "${TMPDIR:-/tmp}" /tmp /var/tmp; do
    r=$(cd "$root" 2>/dev/null && pwd -P) || continue
    case "$top" in "$r"/*) inside=1 ;; esac
  done
  case "$inside" in
    1) ;;
    *)
      echo "commit-identity guard (pre-push): refused — this checkout's configured $fixture looks like a test-fixture identity on a checkout outside every temp root ($top), where a suite may have written it. Restore the real identity (git config user.email <addr>; git config user.name <name>) before pushing. A legitimate other identity: COMMIT_IDENTITY_OVERRIDE=\"<why>\" git push ..." >&2
      exit 1 ;;
  esac
fi

zero=0000000000000000000000000000000000000000
remote_name=${1:-origin}
bad=0
saw_a_ref=0
while read -r local_ref local_sha remote_ref remote_sha; do
  saw_a_ref=1
  [ -z "${local_sha:-}" ] && continue
  [ "$local_sha" = "$zero" ] && continue
  # A new branch has no remote sha to exclude; an existing one excludes it.
  # Either way skip what any remote ref already holds, not just $remote_sha:
  # a rebase onto the default branch pulls in GitHub's own squash-merge
  # commits (committer noreply@github.com), already on origin and not ours to
  # re-check. Do not simplify this back to $remote_sha..$local_sha.
  exclude=
  [ -n "${remote_sha:-}" ] && [ "$remote_sha" != "$zero" ] && exclude=$remote_sha
  # A remote sha this checkout never fetched means the branch is behind or
  # diverged, and rev-list below would die on "bad object". Say the real cause,
  # and refuse: a forced push would send the commits.
  if [ -n "$exclude" ] && ! git cat-file -e "${exclude}^{commit}" 2>/dev/null; then
    echo "commit-identity guard (pre-push): refused — $remote_ref on $remote_name is at $exclude, a commit this checkout has not fetched, so $local_ref is behind or has diverged from it. Run git fetch $remote_name and rebase or merge, then push again." >&2
    bad=1
    continue
  fi
  # $exclude unquoted: empty must vanish, not become an empty revision.
  range=$(git rev-list "$local_sha" --not $exclude --remotes="$remote_name") || {
    echo "commit-identity guard (pre-push): refused — could not enumerate the commits $local_ref is pushing (git rev-list $local_sha --not $exclude --remotes=$remote_name failed); refusing rather than reading that as nothing to check." >&2
    bad=1
    continue
  }
  for sha in $range; do
    author_email=$(git log -1 --format=%ae "$sha") || {
      echo "commit-identity guard (pre-push): refused — could not read $sha's author email; refusing rather than reading that as a match." >&2
      bad=1
      continue
    }
    committer_email=$(git log -1 --format=%ce "$sha") || {
      echo "commit-identity guard (pre-push): refused — could not read $sha's committer email; refusing rather than reading that as a match." >&2
      bad=1
      continue
    }
    for pair in "AUTHOR $author_email" "COMMITTER $committer_email"; do
      role=${pair%% *}; email=${pair#* }
      if [ "$email" != "$configured" ]; then
        echo "commit-identity guard (pre-push): refused — $sha's $role email is '$email' but this checkout's configured user.email is '$configured'. This commit was likely replayed by a rebase or cherry-pick under a different identity; identity comes from the checkout, never from session context. A legitimate other identity: COMMIT_IDENTITY_OVERRIDE=\"<why>\" git push ..." >&2
        bad=1
      fi
    done
  done
done
if [ "$saw_a_ref" -eq 0 ]; then
  # git lists only refs it will send, leaving out one already equal to the
  # remote's and one it will reject as non-fast-forward, so an empty list is a
  # push with nothing to check; git reports a stale or diverged branch itself.
  # A starved stdin is closed one layer up: the lane's wrapper fails the push
  # when it cannot buffer the list.
  echo "commit-identity guard (pre-push): no ref updates on stdin — nothing to push, nothing to check (the branch is already up to date, or git will reject it itself as non-fast-forward)." >&2
fi
exit $bad
