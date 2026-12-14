#!/usr/bin/env bash
# What backup-sync.sh --commit holds back (#2633): a file whose suites do not
# pass, and a repo copy changed since the last backup. Plus the two things that
# keep that honest: the suite list is complete, and the refusals reach a session.
# Run: bash flow/backup-sync-gates.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fails=0
# shellcheck source=backup-sync-fixture.sh
. "$here/backup-sync-fixture.sh"
agy_rel=.gemini/antigravity-cli/settings.json

# How a suite names each real file. vscode's is read only by the whole-tree
# scans, so its path pattern matches nothing.
declare -A COPIED_PATHS=(
  ["claude/settings.json"]='(\$here/(\.\./)?(claude/)?|\$(root|repo)/flow/claude/|CLAUDE / ")settings\.json'
  ["agy/settings.json"]='\$(here|root/flow|repo/flow)/agy/settings\.json'
  ["vscode/settings.json"]='\$(here|root/flow|repo/flow)/vscode/settings\.json'
)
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

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
