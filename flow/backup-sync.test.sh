#!/usr/bin/env bash
# Contract test for backup-sync.sh (#1031): claude/settings.json moved off
# the copy-only manifest (install.sh symlinks it now, previous commit), so
# --restore must not touch it at all, while --commit must still pick up and
# push a harness write that landed on it through the link.
#
# Every case below runs a scratch COPY of backup-sync.sh with its
# vscode/settings.json entry redirected under $tmp first (#1031 review
# finding C1/P2): the real entry is an absolute /mnt/c/... path that ignores
# $HOME, so running the unpatched script's --restore against a live machine
# overwrites the operator's real Windows VS Code settings — confirmed on this
# box (mtime moved to the run's own minute) before this redirect was added.
# Run: bash flow/backup-sync.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fails=0

# shellcheck source=backup-sync-fixture.sh
. "$here/backup-sync-fixture.sh"

# --restore must not touch a symlinked settings.json: it is no longer in the
# manifest, install.sh owns the link, and a copy through it would clobber
# whatever the harness has written since.
restore="$tmp/restore"; scratch_repo "$restore"
printf '{"vscode":"stale-live"}\n' > "$restore/fake-vscode/settings.json"
mkdir -p "$tmp/restore-home/.claude"
printf 'SENTINEL\n' > "$tmp/restore-home/.claude/settings-target.json"
ln -s "$tmp/restore-home/.claude/settings-target.json" "$tmp/restore-home/.claude/settings.json"
out=$(HOME="$tmp/restore-home" bash "$restore/backup-sync.sh" --restore 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  echo "PASS backup-sync.sh --restore exits 0 with a symlinked settings.json in place"
else
  echo "FAIL backup-sync.sh --restore exited $rc: $out"; fails=1
fi
if [ -L "$tmp/restore-home/.claude/settings.json" ] \
   && [ "$(readlink "$tmp/restore-home/.claude/settings.json")" = "$tmp/restore-home/.claude/settings-target.json" ] \
   && [ "$(cat "$tmp/restore-home/.claude/settings-target.json")" = SENTINEL ]; then
  echo "PASS --restore leaves the settings.json symlink and its content intact"
else
  echo "FAIL --restore touched settings.json: $(ls -la "$tmp/restore-home/.claude/settings.json" 2>&1) $(cat "$tmp/restore-home/.claude/settings-target.json" 2>&1)"; fails=1
fi
if [ "$(cat "$restore/fake-vscode/settings.json")" = '{"vscode":true}' ]; then
  echo "PASS the vscode entry restores under the scratch repo, never a real machine path"
else
  echo "FAIL the vscode redirect did not take effect as expected: $(cat "$restore/fake-vscode/settings.json")"; fails=1
fi

# --commit must still pick up a harness write to claude/settings.json:
# install.sh symlinks it, so the harness writes straight into the repo file,
# and nothing else backs that write up once it is out of the copy-based
# manifest — --commit has to stage and commit it directly.
commit="$tmp/commit"; scratch_repo "$commit"
printf '{"env":{"CHANGED":true}}\n' > "$commit/claude/settings.json"
before_sha=$(git -C "$commit" rev-parse HEAD)
out=$(HOME="$tmp/commit-home" commit_wait "$commit"); rc=$?
after_sha=$(git -C "$commit" rev-parse HEAD)
if [ "$rc" -eq 0 ] && [ "$after_sha" != "$before_sha" ] \
   && git -C "$commit" show --stat HEAD | grep -q 'claude/settings.json'; then
  echo "PASS --commit commits a harness write to claude/settings.json"
else
  echo "FAIL --commit did not commit the settings.json change (rc=$rc, before=$before_sha, after=$after_sha): $out"; fails=1
fi

# A failed `git add` or `git commit` is a refusal, never a "committed backup
# snapshot" line or a push (the run used to say it committed and push anyway).
badc="$tmp/badcommit"; scratch_repo "$badc"
printf '#!/bin/sh\necho nope >&2\nexit 1\n' > "$badc/.git/hooks/pre-commit"; chmod +x "$badc/.git/hooks/pre-commit"
printf '{"env":{"CHANGED":1}}\n' > "$badc/claude/settings.json"
out=$(HOME="$tmp/badc-home" commit_wait "$badc")
if printf '%s' "$out" | grep -q 'NOT committed: claude/settings.json, git commit failed' \
   && ! grep -q 'committed backup snapshot' "$badc/.git/backup-sync/last-run.log"; then
  echo "PASS a failing git commit is refused, not reported as committed"
else
  echo "FAIL failing git commit: out=[$out] log=[$(cat "$badc/.git/backup-sync/last-run.log" 2>&1)]"; fails=1
fi
bada="$tmp/badadd"; scratch_repo "$bada"
printf '{"env":{"CHANGED":2}}\n' > "$bada/claude/settings.json"
: > "$bada/.git/index.lock"
out=$(HOME="$tmp/bada-home" commit_wait "$bada")
if printf '%s' "$out" | grep -q 'NOT committed: claude/settings.json, git add failed' \
   && ! printf '%s' "$out" | grep -q 'git commit failed' \
   && ! grep -q 'committed backup snapshot' "$bada/.git/backup-sync/last-run.log"; then
  echo "PASS a failing git add is refused, not hidden"
else
  echo "FAIL failing git add: out=[$out] log=[$(cat "$bada/.git/backup-sync/last-run.log" 2>&1)]"; fails=1
fi

noop="$tmp/noop"; scratch_repo "$noop"
before_sha=$(git -C "$noop" rev-parse HEAD)
HOME="$tmp/noop-home" commit_wait "$noop" >/dev/null
after_sha=$(git -C "$noop" rev-parse HEAD)
if [ "$after_sha" = "$before_sha" ]; then
  echo "PASS --commit with no changes makes no commit"
else
  echo "FAIL --commit made an empty commit when nothing changed"; fails=1
fi

# A commit that drops a hook entry keeps settings.json out (#2004): the other
# manifest files still commit, the notice names the dropped command, and the
# hook still exits 0.
HOOKS2='{"env":{},"hooks":{"Stop":[{"hooks":[{"type":"command","command":"bash /x/stop-hook.sh"}]}],"SessionStart":[{"hooks":[{"type":"command","command":"bash /x/other.sh"}]}]}}'
HOOKS1='{"env":{},"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"bash /x/other.sh"}]}]}}'
with_hooks() { # scratch repo whose committed settings.json has two hooks
  scratch_repo "$1"
  printf '%s\n' "$HOOKS2" > "$1/claude/settings.json"
  git -C "$1" commit -q -am hooks
}
drop="$tmp/drop"; with_hooks "$drop"
printf '%s\n' "$HOOKS1" > "$drop/claude/settings.json"
printf '{"vscode":"changed"}\n' > "$drop/fake-vscode/settings.json"
before_sha=$(git -C "$drop" rev-parse HEAD)
out=$(HOME="$tmp/drop-home" commit_wait "$drop"); rc=$?
after_sha=$(git -C "$drop" rev-parse HEAD)
committed=$(git -C "$drop" show --name-only --format= HEAD)
if [ "$rc" -eq 0 ] && [ "$after_sha" != "$before_sha" ] \
   && printf '%s' "$committed" | grep -q 'vscode/settings.json' \
   && ! printf '%s' "$committed" | grep -q 'claude/settings.json' \
   && [ -n "$(git -C "$drop" status --porcelain -- claude/settings.json)" ] \
   && printf '%s' "$out" | grep -qF 'bash /x/stop-hook.sh'; then
  echo "PASS --commit leaves a hook-dropping settings.json uncommitted, commits the rest, names the command"
else
  echo "FAIL hook drop not refused as expected (rc=$rc): committed=[$committed] out=[$out]"; fails=1
fi

perm="$tmp/perm"; with_hooks "$perm"
printf '%s\n' "${HOOKS2%\}}"',"permissions":{"allow":["Bash(ls)"]}}' > "$perm/claude/settings.json"
before_sha=$(git -C "$perm" rev-parse HEAD)
HOME="$tmp/perm-home" commit_wait "$perm" >/dev/null; rc=$?
if [ "$rc" -eq 0 ] && [ "$(git -C "$perm" rev-parse HEAD)" != "$before_sha" ] \
   && git -C "$perm" show --name-only --format= HEAD | grep -q 'claude/settings.json'; then
  echo "PASS --commit still commits a permissions-only settings.json change"
else
  echo "FAIL permissions-only change was not committed (rc=$rc)"; fails=1
fi

# Two documents in one file: jq reads their union, a parser reads an error.
multi="$tmp/multi"; with_hooks "$multi"
printf '{"permissions":{}}\n%s\n' "$HOOKS2" > "$multi/claude/settings.json"
before_sha=$(git -C "$multi" rev-parse HEAD)
out=$(HOME="$tmp/multi-home" commit_wait "$multi"); rc=$?
if [ "$rc" -eq 0 ] && [ "$(git -C "$multi" rev-parse HEAD)" = "$before_sha" ] \
   && printf '%s' "$out" | grep -qi 'unreadable'; then
  echo "PASS --commit refuses a settings.json holding several JSON documents"
else
  echo "FAIL multi-document settings.json was committed or unreported (rc=$rc): $out"; fails=1
fi

for bad in live head; do
  b="$tmp/bad-$bad"; with_hooks "$b"
  printf '{not json\n' > "$b/claude/settings.json"
  if [ "$bad" = head ]; then
    git -C "$b" commit -q -am broken
    printf '%s\n' "$HOOKS1" > "$b/claude/settings.json"
  fi
  before_sha=$(git -C "$b" rev-parse HEAD)
  out=$(HOME="$tmp/bad-home" commit_wait "$b"); rc=$?
  if [ "$rc" -eq 0 ] && [ "$(git -C "$b" rev-parse HEAD)" = "$before_sha" ] \
     && [ -n "$(git -C "$b" status --porcelain -- claude/settings.json)" ] \
     && printf '%s' "$out" | grep -qi 'unreadable'; then
    echo "PASS --commit refuses settings.json when the $bad side is not JSON"
  else
    echo "FAIL unreadable $bad side was committed or unreported (rc=$rc): $out"; fails=1
  fi
done

# agy's settings.json (#2413): agy replaces a symlink with a regular file when
# it writes, so it is copy-only, and --restore only seeds a missing live file.
agy_rel=.gemini/antigravity-cli/settings.json
seed="$tmp/seed"; scratch_repo "$seed"
out=$(HOME="$tmp/seed-home" bash "$seed/backup-sync.sh" --restore 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ -f "$tmp/seed-home/$agy_rel" ] && [ ! -L "$tmp/seed-home/$agy_rel" ] \
   && [ "$(cat "$tmp/seed-home/$agy_rel")" = '{"agy":"repo"}' ] \
   && [ "$(stat -c %a "$tmp/seed-home/$agy_rel")" = 600 ]; then
  echo "PASS --restore seeds a missing agy settings.json as a private regular file"
else
  echo "FAIL --restore did not seed agy settings.json (rc=$rc): $(ls -la "$tmp/seed-home/$agy_rel" 2>&1) out=[$out]"; fails=1
fi
printf '{"agy":"live"}\n' > "$tmp/seed-home/$agy_rel"
out=$(HOME="$tmp/seed-home" bash "$seed/backup-sync.sh" --restore 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ "$(cat "$tmp/seed-home/$agy_rel")" = '{"agy":"live"}' ]; then
  echo "PASS --restore never overwrites a live agy settings.json"
else
  echo "FAIL --restore overwrote the live agy settings.json (rc=$rc): $(cat "$tmp/seed-home/$agy_rel") out=[$out]"; fails=1
fi
rm "$tmp/seed-home/$agy_rel"
ln -s "$tmp/seed-home/nowhere" "$tmp/seed-home/$agy_rel"
out=$(HOME="$tmp/seed-home" bash "$seed/backup-sync.sh" --restore 2>&1); rc=$?
# GNU cp refuses a dangling link by itself; the guard is what keeps that an
# untried write, not an error install.sh could die on.
if [ "$rc" -eq 0 ] && [ -L "$tmp/seed-home/$agy_rel" ] && [ ! -e "$tmp/seed-home/nowhere" ] \
   && ! printf '%s' "$out" | grep -q 'cp:' \
   && printf '%s' "$out" | grep -q 'skip agy/settings.json: .*dangling link'; then
  echo "PASS --restore does not write through a dangling agy settings link"
else
  echo "FAIL --restore wrote through or replaced a dangling link (rc=$rc): out=[$out]"; fails=1
fi

agyc="$tmp/agyc"; scratch_repo "$agyc"
mkdir -p "$tmp/agyc-home/.gemini/antigravity-cli"
printf '{"agy":"granted"}\n' > "$tmp/agyc-home/$agy_rel"
out=$(HOME="$tmp/agyc-home" commit_wait "$agyc"); rc=$?
if [ "$rc" -eq 0 ] && [ "$(git -C "$agyc" show HEAD:agy/settings.json)" = '{"agy":"granted"}' ]; then
  echo "PASS --commit backs up and commits a live agy settings.json"
else
  echo "FAIL --commit did not commit the agy settings (rc=$rc): $out"; fails=1
fi

# agy writes every folder it is told to trust into its live settings, so an
# agy run in a worktree or scratch merge leaves that path behind once the work
# has merged and the folder is gone. The backup drops those entries and keeps
# the rest; a second run with nothing new commits nothing.
agyt="$tmp/agyt"; scratch_repo "$agyt"
mkdir -p "$tmp/agyt-home/.gemini/antigravity-cli"
cat > "$tmp/agyt-home/$agy_rel" <<'JSON'
{
  "model": "m",
  "trustedWorkspaces": [
    "/home/u/src/repo",
    "/home/u/src/repo/.claude/worktrees/implement-7",
    "/home/u/src/repo/.scratch/merge-9"
  ]
}
JSON
out=$(HOME="$tmp/agyt-home" commit_wait "$agyt"); rc=$?
got=$(git -C "$agyt" show HEAD:agy/settings.json 2>&1)
if [ "$rc" -eq 0 ] && printf '%s' "$got" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(d["trustedWorkspaces"]!=["/home/u/src/repo"] or d["model"]!="m")'; then
  echo "PASS --commit backs up agy settings without worktree and scratch trusted folders"
else
  echo "FAIL agy backup kept a worktree or scratch trust, or broke the JSON (rc=$rc): $got $out"; fails=1
fi
before=$(git -C "$agyt" rev-parse HEAD)
HOME="$tmp/agyt-home" commit_wait "$agyt" >/dev/null
if [ "$(git -C "$agyt" rev-parse HEAD)" = "$before" ] && [ -z "$(git -C "$agyt" status --porcelain -- agy/settings.json)" ]; then
  echo "PASS a second backup with nothing new commits nothing and leaves the copy clean"
else
  echo "FAIL a second agy backup changed the repo: $(git -C "$agyt" log --oneline -2)"; fails=1
fi

# install-check reads the same drop live each session start, so the notice
# repeats until the drop is restored or committed by hand.
ic="$tmp/ic"; with_hooks "$ic"
printf '%s\n' "$HOOKS1" > "$ic/claude/settings.json"
out=$(bash "$here/settings-hook-drops.sh" "$ic" 2>&1); rc=$?
if [ "$rc" -eq 1 ] && printf '%s' "$out" | grep -qF 'bash /x/stop-hook.sh'; then
  echo "PASS settings-hook-drops.sh reports the dropped command (exit 1)"
else
  echo "FAIL settings-hook-drops.sh rc=$rc out=[$out]"; fails=1
fi
# git that fails on HEAD's tree is not "nothing dropped": a shim git whose
# ls-tree fails, everything else real.
shim="$tmp/shim"; mkdir -p "$shim"; real_git=$(command -v git)
printf '#!/bin/sh\nfor a in "$@"; do [ "$a" = ls-tree ] && exit 128; done\nexec %s "$@"\n' "$real_git" > "$shim/git"
chmod +x "$shim/git"
out=$(PATH="$shim:$PATH" bash "$here/settings-hook-drops.sh" "$ic" 2>&1); rc=$?
if [ "$rc" -eq 2 ] && printf '%s' "$out" | grep -q 'unreadable'; then
  echo "PASS settings-hook-drops.sh exits 2 when git cannot read HEAD"
else
  echo "FAIL settings-hook-drops.sh with a failing git: rc=$rc out=[$out]"; fails=1
fi
git -C "$ic" checkout -q -- claude/settings.json
if bash "$here/settings-hook-drops.sh" "$ic" >/dev/null 2>&1; then
  echo "PASS settings-hook-drops.sh is silent once the drop is restored"
else
  echo "FAIL settings-hook-drops.sh still reports after restore"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
