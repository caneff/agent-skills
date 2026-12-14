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

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

# How a suite names each real file. vscode's is read only by the whole-tree
# scans, so its path pattern matches nothing.
declare -A COPIED_PATHS=(
  [claude/settings.json]='(\$here/(\.\./)?(claude/)?|\$(root|repo)/flow/claude/|CLAUDE / ")settings\.json'
  [agy/settings.json]='\$(here|root/flow|repo/flow)/agy/settings\.json'
  [vscode/settings.json]='\$(here|root/flow|repo/flow)/vscode/settings\.json'
)
# The script's own list and commit subject, so neither is typed twice.
eval "$(sed -n '/^declare -A SUITES=(/,/^)/p' "$here/backup-sync.sh")"
subject=$(sed -n 's/^SUBJECT="\(.*\)"$/\1/p' "$here/backup-sync.sh")
listed=$(printf '%s\n' "${SUITES[@]}" | tr -s ' \n' '\n' | grep . | sort -u)
mkdir -p "$tmp/stub-bin"; printf '#!/bin/sh\nexit 0\n' > "$tmp/stub-bin/uv"; chmod +x "$tmp/stub-bin/uv"
PATH="$tmp/stub-bin:$PATH"

# A scratch repo: backup-sync.sh's own dir doubles as the git repo `--commit`
# operates on ($here inside the script), so each case gets its own git-init'd
# copy rather than ever touching this real checkout.
scratch_repo() { # scratch_repo <dir> -> writes a patched backup-sync.sh + fixtures, git-inits it
  local dir="$1"
  mkdir -p "$dir/claude" "$dir/vscode" "$dir/fake-vscode" "$dir/agy"
  printf '{"agy":"repo"}\n' > "$dir/agy/settings.json"
  printf '{"env":{}}\n' > "$dir/claude/settings.json"
  printf '{"vscode":true}\n' > "$dir/vscode/settings.json"
  # The real live path is a pre-existing file the glob matches; a glob over a
  # not-yet-created path matches nothing, so the redirected fake live file
  # has to already exist too, or every case below silently skips it. Starts
  # identical to the repo copy (already "synced") so a case that only cares
  # about claude/settings.json doesn't pick up a spurious vscode commit too.
  printf '{"vscode":true}\n' > "$dir/fake-vscode/settings.json"
  # Redirect the one entry whose live path is absolute and machine-real.
  sed 's#/mnt/c/Users/\*/AppData/Roaming/Code/User/settings.json#'"$dir"'/fake-vscode/settings.json#' \
    "$here/backup-sync.sh" > "$dir/backup-sync.sh"
  chmod +x "$dir/backup-sync.sh"
  cp "$here/settings-hook-drops.sh" "$dir/settings-hook-drops.sh"
  git -C "$dir" init -q
  . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../tests/fixture-identity.sh"
  fixture_identity "$dir" "$tmp" || exit 2
  # Every suite the script lists exists here and passes; a case that wants a
  # red one rewrites it. A .py suite runs under uv, so uv is a stub too.
  local suite
  for suite in $listed; do
    mkdir -p "$(dirname "$dir/$suite")"; printf 'exit 0\n' > "$dir/$suite"
  done
  git -C "$dir" add -A
  # The subject --commit writes: it is what marks these repo copies as backed up.
  git -C "$dir" commit -q -m "$subject"
}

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
out=$(HOME="$tmp/commit-home" bash "$commit/backup-sync.sh" --commit 2>&1); rc=$?
after_sha=$(git -C "$commit" rev-parse HEAD)
if [ "$rc" -eq 0 ] && [ "$after_sha" != "$before_sha" ] \
   && git -C "$commit" show --stat HEAD | grep -q 'claude/settings.json'; then
  echo "PASS --commit commits a harness write to claude/settings.json"
else
  echo "FAIL --commit did not commit the settings.json change (rc=$rc, before=$before_sha, after=$after_sha): $out"; fails=1
fi

noop="$tmp/noop"; scratch_repo "$noop"
before_sha=$(git -C "$noop" rev-parse HEAD)
HOME="$tmp/noop-home" bash "$noop/backup-sync.sh" --commit >/dev/null 2>&1
after_sha=$(git -C "$noop" rev-parse HEAD)
if [ "$after_sha" = "$before_sha" ]; then
  echo "PASS --commit with no changes makes no commit"
else
  echo "FAIL --commit made an empty commit when nothing changed"; fails=1
fi

# A commit that drops a hook entry keeps settings.json out (#2004): the other
# manifest files still commit, the notice names the dropped command, and the
# hook still exits 0.
HOOKS2='{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"bash /x/worker-stop-alert.sh"}]}],"SessionStart":[{"hooks":[{"type":"command","command":"bash /x/other.sh"}]}]}}'
HOOKS1='{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"bash /x/other.sh"}]}]}}'
with_hooks() { # scratch repo whose committed settings.json has two hooks
  scratch_repo "$1"
  printf '%s\n' "$HOOKS2" > "$1/claude/settings.json"
  git -C "$1" commit -q -am hooks
}
drop="$tmp/drop"; with_hooks "$drop"
printf '%s\n' "$HOOKS1" > "$drop/claude/settings.json"
printf '{"vscode":"changed"}\n' > "$drop/fake-vscode/settings.json"
before_sha=$(git -C "$drop" rev-parse HEAD)
out=$(HOME="$tmp/drop-home" bash "$drop/backup-sync.sh" --commit 2>&1); rc=$?
after_sha=$(git -C "$drop" rev-parse HEAD)
committed=$(git -C "$drop" show --name-only --format= HEAD)
if [ "$rc" -eq 0 ] && [ "$after_sha" != "$before_sha" ] \
   && printf '%s' "$committed" | grep -q 'vscode/settings.json' \
   && ! printf '%s' "$committed" | grep -q 'claude/settings.json' \
   && [ -n "$(git -C "$drop" status --porcelain -- claude/settings.json)" ] \
   && printf '%s' "$out" | grep -qF 'bash /x/worker-stop-alert.sh'; then
  echo "PASS --commit leaves a hook-dropping settings.json uncommitted, commits the rest, names the command"
else
  echo "FAIL hook drop not refused as expected (rc=$rc): committed=[$committed] out=[$out]"; fails=1
fi

perm="$tmp/perm"; with_hooks "$perm"
printf '%s\n' "${HOOKS2%\}}"',"permissions":{"allow":["Bash(ls)"]}}' > "$perm/claude/settings.json"
before_sha=$(git -C "$perm" rev-parse HEAD)
HOME="$tmp/perm-home" bash "$perm/backup-sync.sh" --commit >/dev/null 2>&1; rc=$?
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
out=$(HOME="$tmp/multi-home" bash "$multi/backup-sync.sh" --commit 2>&1); rc=$?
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
  out=$(HOME="$tmp/bad-home" bash "$b/backup-sync.sh" --commit 2>&1); rc=$?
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
out=$(HOME="$tmp/agyc-home" bash "$agyc/backup-sync.sh" --commit 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ "$(git -C "$agyc" show HEAD:agy/settings.json)" = '{"agy":"granted"}' ]; then
  echo "PASS --commit backs up and commits a live agy settings.json"
else
  echo "FAIL --commit did not commit the agy settings (rc=$rc): $out"; fails=1
fi

# The suites that read a file run before it is committed (#2633). One red or
# missing suite keeps its file out; the rest still commit.
for case in failed missing; do
  c="$tmp/suite-$case"; scratch_repo "$c"
  if [ "$case" = failed ]; then
    printf 'echo "FAIL: agent view"; exit 1\n' > "$c/claude/hooks/name-slice-ask.test.sh"
  else
    rm "$c/claude/hooks/name-slice-ask.test.sh"
  fi
  git -C "$c" commit -q -am suite
  printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
  printf '{"vscode":"changed"}\n' > "$c/fake-vscode/settings.json"
  out=$(HOME="$tmp/suite-home" bash "$c/backup-sync.sh" --commit 2>&1); rc=$?
  committed=$(git -C "$c" show --name-only --format= HEAD)
  if [ "$rc" -eq 0 ] && [ "$committed" = vscode/settings.json ] \
     && printf '%s' "$out" | grep -q "^NOT committed: claude/settings.json.*name-slice-ask.test.sh ($case)"; then
    echo "PASS --commit keeps out a settings.json whose suite is $case"
  else
    echo "FAIL $case suite (rc=$rc): committed=[$committed] out=[$out]"; fails=1
  fi
done

# A repo copy that changed since the last backup is not overwritten, committed
# or uncommitted (#2633).
for case in committed uncommitted; do
  c="$tmp/repo-edit-$case"; scratch_repo "$c"
  printf '{"vscode":"repo-edit"}\n' > "$c/vscode/settings.json"
  [ "$case" = committed ] && git -C "$c" commit -q -am 'edit the repo copy'
  printf '{"vscode":"live-edit"}\n' > "$c/fake-vscode/settings.json"
  before_sha=$(git -C "$c" rev-parse HEAD)
  out=$(HOME="$tmp/edit-home" bash "$c/backup-sync.sh" --commit 2>&1); rc=$?
  if [ "$rc" -eq 0 ] && [ "$(cat "$c/vscode/settings.json")" = '{"vscode":"repo-edit"}' ] \
     && [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ] \
     && printf '%s' "$out" | grep -q '^NOT backed up: vscode/settings.json'; then
    echo "PASS a $case repo edit is neither overwritten nor committed as a backup"
  else
    echo "FAIL $case repo edit (rc=$rc): repo=$(cat "$c/vscode/settings.json") out=[$out]"; fails=1
  fi
done

# Making the two match re-arms the backup.
c="$tmp/repo-edit-committed"
cp "$c/vscode/settings.json" "$c/fake-vscode/settings.json"
HOME="$tmp/edit-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1
printf '{"vscode":"later"}\n' > "$c/fake-vscode/settings.json"
out=$(HOME="$tmp/edit-home" bash "$c/backup-sync.sh" --commit 2>&1)
if [ "$(git -C "$c" show HEAD:vscode/settings.json)" = '{"vscode":"later"}' ]; then
  echo "PASS a live change after repo and live matched is backed up again"
else
  echo "FAIL backup stayed refused after reconciling: $out"; fails=1
fi

# A backup its suites kept out is still the last backup: the fixed live file
# copies over it.
c="$tmp/retry"; scratch_repo "$c"
printf 'grep -q bad "$(dirname "$0")/agy/settings.json" && exit 1; exit 0\n' > "$c/settings-lint.test.sh"
git -C "$c" commit -q -am suite
mkdir -p "$tmp/retry-home/.gemini/antigravity-cli"
printf '{"agy":"bad"}\n' > "$tmp/retry-home/$agy_rel"
HOME="$tmp/retry-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1
held=$(git -C "$c" show HEAD:agy/settings.json)
printf '{"agy":"good"}\n' > "$tmp/retry-home/$agy_rel"
out=$(HOME="$tmp/retry-home" bash "$c/backup-sync.sh" --commit 2>&1)
if [ "$held" = '{"agy":"repo"}' ] && [ "$(git -C "$c" show HEAD:agy/settings.json)" = '{"agy":"good"}' ]; then
  echo "PASS a red agy suite holds the file, and the fixed one commits"
else
  echo "FAIL held=$held out=[$out]"; fails=1
fi

# No record and no earlier backup commit is not "unchanged".
c="$tmp/unrecorded"; scratch_repo "$c"
git -C "$c" commit -q --amend -m base
printf '{"vscode":"live-edit"}\n' > "$c/fake-vscode/settings.json"
out=$(HOME="$tmp/unrec-home" bash "$c/backup-sync.sh" 2>&1)
if [ "$(cat "$c/vscode/settings.json")" = '{"vscode":true}' ] && printf '%s' "$out" | grep -q '^NOT backed up: vscode/settings.json has no backup on record'; then
  echo "PASS a repo copy with no backup on record is not overwritten"
else
  echo "FAIL unrecorded copy overwritten: $(cat "$c/vscode/settings.json") out=[$out]"; fails=1
fi

# Every file held: nothing is committed, least of all what else sits staged.
c="$tmp/all-held"; scratch_repo "$c"
printf 'exit 1\n' > "$c/settings-lint.test.sh"
printf '{"vscode":"repo-edit"}\n' > "$c/vscode/settings.json"
git -C "$c" commit -q -am suite
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
printf '{"vscode":"live-edit"}\n' > "$c/fake-vscode/settings.json"
mkdir -p "$tmp/held-home/.gemini/antigravity-cli"
printf '{"agy":"live"}\n' > "$tmp/held-home/$agy_rel"
printf 'other work\n' > "$c/unrelated"; git -C "$c" add unrelated
before_sha=$(git -C "$c" rev-parse HEAD)
out=$(HOME="$tmp/held-home" bash "$c/backup-sync.sh" --commit 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ]; then
  echo "PASS --commit with every file held commits nothing that was staged"
else
  echo "FAIL all held (rc=$rc): $(git -C "$c" show --name-only --format=%s HEAD) out=[$out]"; fails=1
fi

# A write that lands while the suites run was not the content they passed.
c="$tmp/raced"; scratch_repo "$c"
printf 'echo "{\\"env\\":{\\"LATE\\":1}}" > "$(dirname "$0")/claude/settings.json"\n' > "$c/settings-lint.test.sh"
git -C "$c" commit -q -am suite
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
before_sha=$(git -C "$c" rev-parse HEAD)
out=$(HOME="$tmp/raced-home" bash "$c/backup-sync.sh" --commit 2>&1)
if [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ] \
   && printf '%s' "$out" | grep -q '^NOT committed: claude/settings.json changed while its suites ran'; then
  echo "PASS --commit holds a file rewritten while its suites ran"
else
  echo "FAIL raced write committed: out=[$out]"; fails=1
fi

# stdout is what the SessionStart hook shows the session: refusals only.
c="$tmp/quiet"; scratch_repo "$c"
printf '{"vscode":"changed"}\n' > "$c/fake-vscode/settings.json"
routine=$(HOME="$tmp/quiet-home" bash "$c/backup-sync.sh" --commit 2>/dev/null)
printf 'exit 1\n' > "$c/settings-lint.test.sh"
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
refused=$(HOME="$tmp/quiet-home" bash "$c/backup-sync.sh" --commit 2>/dev/null)
hook=$(jq -r '.hooks.SessionStart[].hooks[].command | select(test("backup-sync\\.sh --commit"))' "$here/claude/settings.json")
if [ -z "$routine" ] && grep -q '^NOT committed' <<<"$refused" \
   && [[ $hook == *"--commit 2>/dev/null || true" ]]; then
  echo "PASS the SessionStart hook shows the refusals and nothing else"
else
  echo "FAIL routine=[$routine] refused=[$refused] hook=[$hook]"; fails=1
fi

# A list goes stale in silence: a suite that names a real copied file by path,
# or scans every tracked file, is in that file's entry.
for rel in "${!COPIED_PATHS[@]}"; do
  unlisted=$( { git -C "$here" grep -lE "${COPIED_PATHS[$rel]}" -- ':(top)*.test.sh' ':(top)*_test.py'
      git -C "$here" grep -l '^# all\.sh: repo-wide (scans every tracked file)' -- ':(top)*_test.py'
    } | while read -r f; do
      f=$(realpath --relative-to="$here" "$here/$f")
      grep -qwF -- "$f" <<<"${SUITES[$rel]:-}" || echo "$f"
    done)
  if [ -z "$unlisted" ]; then
    echo "PASS every suite that reads $rel is in its SUITES entry"
  else
    echo "FAIL suites missing from SUITES[$rel]: [$unlisted]"; fails=1
  fi
done

# install-check reads the same drop live each session start, so the notice
# repeats until the drop is restored or committed by hand.
ic="$tmp/ic"; with_hooks "$ic"
printf '%s\n' "$HOOKS1" > "$ic/claude/settings.json"
out=$(bash "$here/settings-hook-drops.sh" "$ic" 2>&1); rc=$?
if [ "$rc" -eq 1 ] && printf '%s' "$out" | grep -qF 'bash /x/worker-stop-alert.sh'; then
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
