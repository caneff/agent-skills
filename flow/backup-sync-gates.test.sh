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
  out=$(HOME="$tmp/suite-home" commit_wait "$c"); rc=$?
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
  out=$(HOME="$tmp/edit-home" commit_wait "$c"); rc=$?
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
HOME="$tmp/edit-home" commit_wait "$c" >/dev/null
printf '{"vscode":"later"}\n' > "$c/fake-vscode/settings.json"
out=$(HOME="$tmp/edit-home" commit_wait "$c")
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
HOME="$tmp/retry-home" commit_wait "$c" >/dev/null
held=$(git -C "$c" show HEAD:agy/settings.json)
printf '{"agy":"good"}\n' > "$tmp/retry-home/$agy_rel"
out=$(HOME="$tmp/retry-home" commit_wait "$c")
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
out=$(HOME="$tmp/held-home" commit_wait "$c"); rc=$?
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
out=$(HOME="$tmp/raced-home" commit_wait "$c")
if [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ] \
   && printf '%s' "$out" | grep -q '^NOT committed: claude/settings.json changed while its suites ran'; then
  echo "PASS --commit holds a file rewritten while its suites ran"
else
  echo "FAIL raced write committed: out=[$out]"; fails=1
fi

# stdout is what the SessionStart hook shows the session: refusals only.
c="$tmp/quiet"; scratch_repo "$c"
printf '{"vscode":"changed"}\n' > "$c/fake-vscode/settings.json"
routine=$(HOME="$tmp/quiet-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
printf 'exit 1\n' > "$c/settings-lint.test.sh"
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
HOME="$tmp/quiet-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1; wait_run "$c"
refused=$(HOME="$tmp/quiet-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
hook=$(jq -r '.hooks.SessionStart[].hooks[].command | select(test("backup-sync\\.sh --commit"))' "$here/claude/settings.json")
if [ -z "$routine" ] && grep -q '^NOT committed' <<<"$refused" \
   && [[ $hook == *"--commit 2>/dev/null || true" ]]; then
  echo "PASS the SessionStart hook shows the refusals and nothing else"
else
  echo "FAIL routine=[$routine] refused=[$refused] hook=[$hook]"; fails=1
fi

# A variable the env block of claude/settings.json names never reaches a suite
# (#3207): the list is read from the tree, so a variable added there is covered.
c="$tmp/envclear"; scratch_repo "$c"
printf '{"env":{"SEAM_ENV_PROBE":"1"}}\n' > "$c/claude/settings.json"
git -C "$c" commit -q -am env
printf 'echo "$SEAM_ENV_PROBE" > "$(dirname "$0")/.probe"; [ -z "${SEAM_ENV_PROBE:-}" ] || exit 1\n' > "$c/settings-lint.test.sh"
git -C "$c" commit -q -am suite
printf '{"env":{"SEAM_ENV_PROBE":"2","OTHER":"x"}}\n' > "$c/claude/settings.json"
out=$(SEAM_ENV_PROBE=leaked HOME="$tmp/envclear-home" commit_wait "$c" | grep -v "^skip")
if [ "$(git -C "$c" show --name-only --format= HEAD)" = claude/settings.json ] && [ -z "$out" ]; then
  echo "PASS a variable named in the env block does not reach a suite started by --commit"
else
  echo "FAIL env variable reached a suite: probe=[$(cat "$c/.probe" 2>&1)] out=[$out]"; fails=1
fi
for case in malformed noenv; do
  c="$tmp/env-$case"; scratch_repo "$c"
  # A hook-less settings.json passes the hook-drop check: the env block refuses it.
  if [ "$case" = malformed ]; then printf '{"env":[1]}\n' > "$c/claude/settings.json"
  else printf '{"permissions":{}}\n' > "$c/claude/settings.json"; fi
  before_sha=$(git -C "$c" rev-parse HEAD)
  out=$(HOME="$tmp/env-home" commit_wait "$c")
  if [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ] \
     && printf '%s' "$out" | grep -q '^NOT committed: claude/settings.json, on its suites: (cannot read the env block of'; then
    echo "PASS --commit refuses when the env block is $case, not reading it as no variables"
  else
    echo "FAIL $case env block: out=[$out] head=$(git -C "$c" log --oneline -1)"; fails=1
  fi
done

# --commit returns once the copy step is done (#3204): the run that tests,
# commits and pushes is detached and holds none of the hook's output, so this
# command substitution would block on it if it did.
c="$tmp/bg"; scratch_repo "$c"
printf 'echo x >> "$(dirname "$0")/.runs"; sleep 3\n' > "$c/settings-lint.test.sh"
git -C "$c" commit -q -am slow
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
before_sha=$(git -C "$c" rev-parse HEAD)
start=$(date +%s%N)
out=$(HOME="$tmp/bg-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); rc=$?
ms=$(( ($(date +%s%N) - start) / 1000000 ))
alive=$(flock -n "$c/.git/backup-sync/lock" echo free || echo busy)
# A session that starts while the run is alive does not start another.
HOME="$tmp/bg-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1
HOME="$tmp/bg-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1
if [ "$rc" -eq 0 ] && [ "$ms" -lt 2000 ] && [ "$alive" = busy ] && [ -z "$out" ] \
   && [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ]; then
  echo "PASS --commit returns at once, with the run alive and nothing committed yet (${ms} ms)"
else
  echo "FAIL --commit waited or ran in the foreground (rc=$rc, ${ms} ms, run $alive): out=[$out]"; fails=1
fi
wait_run "$c"
if [ "$(wc -l < "$c/.runs")" = 1 ] && [ "$(git -C "$c" show --name-only --format= HEAD)" = claude/settings.json ]; then
  echo "PASS two more --commit calls during the run started none; the run then committed"
else
  echo "FAIL runs=$(wc -l < "$c/.runs") head=$(git -C "$c" log --oneline -1)"; fails=1
fi

# A refusal found in the background is saved, printed by the next --commit, and
# cleared once the file commits or no longer differs.
c="$tmp/saved"; scratch_repo "$c"
printf 'exit 1\n' > "$c/settings-lint.test.sh"
git -C "$c" commit -q -am red
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
first=$(HOME="$tmp/saved-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
second=$(HOME="$tmp/saved-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
# Two runs have refused it by now; the file holds the latest verdict once.
if [ -z "$first" ] && grep -q '^NOT committed: claude/settings.json.*settings-lint.test.sh (failed)' <<<"$second" \
   && [ "$(wc -l < "$c/.git/backup-sync/refused/claude_settings.json")" = 1 ]; then
  echo "PASS a refusal the background run found is printed by the next --commit"
else
  echo "FAIL saved refusal: first=[$first] second=[$second]"; fails=1
fi
printf 'exit 0\n' > "$c/settings-lint.test.sh"; git -C "$c" commit -q -m green -- settings-lint.test.sh
HOME="$tmp/saved-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1; wait_run "$c"
third=$(HOME="$tmp/saved-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
if [ -z "$third" ] && [ "$(git -C "$c" show --name-only --format= HEAD)" = claude/settings.json ]; then
  echo "PASS the refusal is gone once the file commits"
else
  echo "FAIL refusal outlived the commit: [$third]"; fails=1
fi
printf 'exit 1\n' > "$c/settings-lint.test.sh"; git -C "$c" commit -q -m red -- settings-lint.test.sh
printf '{"env":{"CHANGED2":true}}\n' > "$c/claude/settings.json"
HOME="$tmp/saved-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1; wait_run "$c"
git -C "$c" checkout -q -- claude/settings.json
gone=$(HOME="$tmp/saved-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
if [ -z "$gone" ] && [ -z "$(ls "$c/.git/backup-sync/refused" 2>/dev/null)" ]; then
  echo "PASS the refusal is gone once the file no longer differs"
else
  echo "FAIL refusal outlived the change: [$gone] $(ls "$c/.git/backup-sync/refused")"; fails=1
fi

# The commit is pushed from main only: the commit went onto whatever HEAD is.
for branch in main feature; do
  c="$tmp/push-$branch"; scratch_repo "$c"
  git init -q --bare "$tmp/push-$branch.git"
  git -C "$c" branch -M main
  git -C "$c" remote add origin "$tmp/push-$branch.git"; git -C "$c" push -q origin main
  [ "$branch" = main ] || git -C "$c" switch -q -c feature
  printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
  HOME="$tmp/push-home" commit_wait "$c" >/dev/null
  remote=$(git -C "$tmp/push-$branch.git" rev-parse main)
  log=$(cat "$c/.git/backup-sync/last-run.log")
  if [ "$branch" = main ] && [ "$remote" = "$(git -C "$c" rev-parse HEAD)" ]; then
    echo "PASS the background run pushes a commit made on main"
  elif [ "$branch" = feature ] && [ "$remote" != "$(git -C "$c" rev-parse HEAD)" ] \
       && grep -q 'not pushed: HEAD is not main' <<<"$log"; then
    echo "PASS the background run does not push from another branch"
  else
    echo "FAIL push from $branch: remote=$remote head=$(git -C "$c" rev-parse HEAD) log=[$log]"; fails=1
  fi
done

# A run killed before it finished is a refusal, not a success.
c="$tmp/died"; scratch_repo "$c"
printf 'echo $$ > "$(dirname "$0")/.suite-pid"; exec sleep 300\n' > "$c/settings-lint.test.sh"
git -C "$c" commit -q -am slow
printf '{"env":{"CHANGED":true}}\n' > "$c/claude/settings.json"
before_sha=$(git -C "$c" rev-parse HEAD)
HOME="$tmp/died-home" bash "$c/backup-sync.sh" --commit >/dev/null 2>&1
for _ in $(seq 50); do [ -s "$c/.suite-pid" ] && break; sleep 0.1; done
[ -s "$c/.suite-pid" ] || { echo "FAIL the suite of the run never started"; fails=1; }
suite_pid=$(cat "$c/.suite-pid" 2>/dev/null)
run_pid=$(ps -eo pid,args --no-headers | awk -v c="$c/backup-sync.sh --commit-run" 'index($0, c) { print $1; exit }')
# The run and the suite it started: timeout puts the suite in a group of its own.
[ -n "$run_pid" ] && kill -KILL -- "-$run_pid" 2>/dev/null
[ -n "$suite_pid" ] && kill -KILL "$suite_pid" 2>/dev/null
wait_run "$c"
# The retry that follows is a red one, so nothing commits.
printf 'exit 1\n' > "$c/settings-lint.test.sh"; git -C "$c" commit -q -m red -- settings-lint.test.sh
before_sha=$(git -C "$c" rev-parse HEAD)
out=$(HOME="$tmp/died-home" bash "$c/backup-sync.sh" --commit 2>/dev/null); wait_run "$c"
if [ -n "$run_pid" ] && [ -n "$suite_pid" ] \
   && grep -q '^NOT committed: claude/settings.json, the background run .* died before it finished' <<<"$out" \
   && [ "$(git -C "$c" rev-parse HEAD)" = "$before_sha" ]; then
  echo "PASS a run that dies before it finishes is reported, not read as success"
else
  echo "FAIL dead run: run=[$run_pid] suite=[$suite_pid] out=[$out] head=$(git -C "$c" log --oneline -2)"; fails=1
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
