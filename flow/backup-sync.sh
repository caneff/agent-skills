#!/usr/bin/env bash
# backup-sync — copy-only backups for files a repo symlink can't hold (the
# live file lives on the Windows side of WSL, or its writer replaces a link
# with a regular file). Walks a manifest of repo<->live pairs; one line per
# file.
#
#   backup-sync.sh            repo <- live   (refresh the snapshots)
#   backup-sync.sh --commit   repo <- live, then commit any that changed (hook use)
#   backup-sync.sh --restore  live <- repo   (write the snapshots onto this machine;
#                             a SEED_ONLY entry only where no live file exists)
#
# --commit does the copy step and returns. A file with something to commit goes
# to one detached background run (#3204) that holds neither the hook's stdout
# nor its stderr: the run tests, commits and pushes, and saves each refusal in
# <git dir>/backup-sync/refused/ for the next --commit to print, until the file
# commits or no longer differs. One run lives at a time (a lock the --commit
# that starts it hands on), and a run that dies before it ends is reported by
# the next --commit as a refusal, never read as success.
#
# The run stages the manifest paths plus claude/settings.json (symlinked by
# install.sh: a harness write lands straight in it, so it still needs committing
# even though nothing here copies it), and nothing else — it never sweeps an
# unrelated working-tree edit into its commit. It holds back a file that fails a
# check: a settings.json that drops a hook entry (settings-hook-drops.sh,
# #2004), a red suite that reads it, or a repo copy changed since the last
# backup (#2633). stdout carries only those refusals, each starting "NOT ",
# since the SessionStart hook shows it to the session; progress goes to stderr
# (to <git dir>/backup-sync/last-run.log in the background run).
# Never exits nonzero for one, or for a missing live file (a SessionStart hook
# must not break the session).
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# repo-relative path  ->  live path (first glob match wins). Add a line per file.
# Whole-file copies — keep secrets out of every listed file. Machine-local
# secrets belong in settings.local.json, which is symlinked (by install.sh)
# and never copied here.
declare -A COPIES=(
  ["vscode/settings.json"]="/mnt/c/Users/*/AppData/Roaming/Code/User/settings.json"
  ["agy/settings.json"]="$HOME/.gemini/antigravity-cli/settings.json"
)
# Entries --restore must never overwrite. agy writes its own grants and trusted
# folders into settings.json, and replaces a symlink there with a regular file
# (#2413). Each live path here is one literal path, not a glob.
declare -A SEED_ONLY=(["agy/settings.json"]=1)
# What gets backed up for each live file: the file itself, except agy's, which
# drops trusted folders under a .claude/worktrees/ or .scratch/ directory. agy
# writes every folder it is told to trust into its live settings, and those
# folders are gone once their work merges (#3003). The copy is byte-identical
# when nothing is dropped; JSON python cannot read is backed up as it stands.
snap_dir=$(mktemp -d); trap 'rm -rf "$snap_dir"' EXIT
snapshot() { # snapshot <rel> <live> -> the path to back up
  [ "$1" = agy/settings.json ] || { echo "$2"; return; }
  local out="$snap_dir/${1//\//_}"
  if python3 - "$2" "$out" <<'PY_EOF'
import json, re, sys
src, dst = sys.argv[1:]
with open(src) as f:
    data = json.load(f)
gone = re.compile(r"/(\.claude/worktrees|\.scratch)/")
kept = [p for p in data.get("trustedWorkspaces", []) if not gone.search(p)]
if kept == data.get("trustedWorkspaces", kept):
    sys.exit(1)
data["trustedWorkspaces"] = kept
with open(dst, "w") as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
    f.write("\n")
PY_EOF
  then echo "$out"; else echo "$2"; fi
}
# The suites that read each file --commit stages, relative to this directory;
# backup-sync-gates.test.sh holds the list to the suites that name or scan each one.
declare -A SUITES=(
  ["claude/settings.json"]="
    settings-lint.test.sh settings-rules.test.sh cron-check.test.sh
    install-check.test.sh install.test.sh install-host.test.sh bin/nvbroadcast-mcp-wait.test.sh
    settings-env-names.test.sh backup-sync-gates.test.sh
    claude/hooks/name-slice-ask.test.sh claude/hooks/subagent-stop-hold.test.sh
    claude/hooks/warn-ci-download.test.sh claude/hooks/flag-masked-exit.test.sh
    ../tests/disclosure_levels_e2e_test.py
    ../tests/retired_name_test.py ../tests/retired_engine_test.py
    ../tests/permission_flag_test.py"
  ["agy/settings.json"]="
    settings-lint.test.sh install-check.test.sh install-agy.test.sh
    ../tests/retired_name_test.py ../tests/retired_engine_test.py
    ../tests/permission_flag_test.py"
  ["vscode/settings.json"]="
    ../tests/retired_name_test.py ../tests/retired_engine_test.py
    ../tests/permission_flag_test.py"
)

# "Since the last backup": the blob each repo copy held when it last matched the
# live file, kept in the git dir. With no record, the newest backup commit that
# touched it stands in; with neither, nothing matches and the copy is refused.
SUBJECT="chore(flow): auto-backup live settings"
state="$(git -C "$here" rev-parse --absolute-git-dir)/backup-sync"
remember() { # remember <rel>
  mkdir -p "$state" && git -C "$here" hash-object "$here/$1" >"$state/${1//\//_}"
}
last_synced() { # last_synced <rel>
  local commit
  cat "$state/${1//\//_}" 2>/dev/null && return
  commit=$(git -C "$here" log -1 --format=%H --fixed-strings --grep="$SUBJECT" -- "$1")
  [ -n "$commit" ] && git -C "$here" rev-parse --verify -q "$commit:./$1"
}

# Runs each suite that reads <rel> from the repo root; prints each one that did
# not pass with why, and returns 1 for any. A suite starts without the variables
# the env block of claude/settings.json names (settings-env-names.sh, #3207); a
# block that cannot be read fails every file, never "nothing to clear".
red_suites() { # red_suites <rel>
  local suite run rc why bad="" name names unset_args=()
  if ! names=$(bash "$here/settings-env-names.sh" "$here/claude/settings.json" 2>&1); then
    echo " (${names#settings-env-names: })"
    return 1
  fi
  for name in $names; do unset_args+=(-u "$name"); done
  for suite in ${SUITES[$1]:-}; do
    case $suite in *.py) run=(uv run --locked pytest) ;; *) run=(bash) ;; esac
    why=missing
    if [ -f "$here/$suite" ]; then
      (cd "$here/.." && env "${unset_args[@]}" -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE \
        timeout 300 "${run[@]}" "$here/$suite") >/dev/null 2>&1
      rc=$?
      case $rc in 0) continue ;; 124) why="timed out" ;; *) why=failed ;; esac
    fi
    bad+=" ${suite##*/} ($why)"
  done
  [ -z "$bad" ] || { echo "$bad"; return 1; }
}
mode=${1:-}
declare -A held=()
# The background run (--commit-run, below) starts after the copy step.
copy_rels=("${!COPIES[@]}")
[ "$mode" != --commit-run ] || copy_rels=()
for rel in "${copy_rels[@]}"; do
  repo="$here/$rel"
  if [ "$mode" = --restore ] && [ -n "${SEED_ONLY[$rel]:-}" ]; then
    live=${COPIES[$rel]}
    # A dangling link is not "no live file": say so, and leave it.
    if [ -L "$live" ] && [ ! -e "$live" ]; then
      echo "skip $rel: $live is a dangling link, left alone" >&2
    elif [ ! -e "$live" ]; then
      # agy keeps the file private, so the seeded one is private too.
      mkdir -p "$(dirname "$live")" && (umask 077; cp "$repo" "$live") && remember "$rel" &&
        echo "restored $rel -> live" >&2
    fi
    continue
  fi
  # The value is a deliberate glob.
  # shellcheck disable=SC2086
  live=$(ls ${COPIES[$rel]} 2>/dev/null | head -1)
  [ -n "$live" ] || { echo "skip $rel: no live file" >&2; continue; }
  src=$(snapshot "$rel" "$live")
  if [ "$mode" = --restore ]; then
    mkdir -p "$(dirname "$live")"; cp "$repo" "$live" && remember "$rel" && echo "restored $rel -> live" >&2
  elif cmp -s "$src" "$repo"; then
    remember "$rel"
  elif [ -e "$repo" ] && { ! synced=$(last_synced "$rel") ||
    [ "$(git -C "$here" hash-object "$repo")" != "$synced" ]; }; then
    why="changed in the repo since the last backup"
    [ -n "$synced" ] || why="has no backup on record"
    echo "NOT backed up: $rel $why, and $live differs. Copy the right one over the other to resume."
    held[$rel]=1
  else
    mkdir -p "$(dirname "$repo")"
    cp "$src" "$repo" && remember "$rel" && echo "backed up $rel <- live" >&2
  fi
done

# claude/settings.json is symlinked, not copied: install.sh points
# ~/.claude/settings.json straight at this file, so a harness write (a
# plugin toggle, /config, "always allow") lands in it directly. Nothing
# copies it, but it still has to reach main automatically, so --commit
# stages it alongside the COPIES manifest even though only the manifest
# entries were just synced above.
commit_rels=("${!COPIES[@]}" claude/settings.json)
refused="$state/refused"
refusal_file() { echo "$refused/${1//\//_}"; }
refuse() { # refuse <rel> <line>...: save what the next --commit prints
  local rel=$1; shift
  mkdir -p "$refused" && printf '%s\n' "$@" >>"$(refusal_file "$rel")"
}
refuse_all() { # refuse_all <why> <rel>...: the same refusal for each path
  local why=$1 rel; shift
  for rel in "$@"; do refuse "$rel" "NOT committed: $rel, $why"; done
}
has_change() { # has_change <rel>: something to commit (a failed status counts)
  local changed
  ! changed=$(git -C "$here" status --porcelain -- "$1") || [ -n "$changed" ]
}

# The background run: for each file it was given, the checks and suites, then
# one commit and push. It never prints: a refusal goes to refuse().
commit_run() { # commit_run <rel>...
  local rel drops tested red rels=()
  for rel in "$@"; do
    rm -f "$(refusal_file "$rel")"
    # Refuse a settings.json that drops a hook (#2004); unreadable counts too.
    if [ "$rel" = claude/settings.json ] &&
      ! drops=$(bash "$here/settings-hook-drops.sh" "$here" 2>&1); then
      refuse "$rel" "NOT committed: claude/settings.json (restore it, or commit it by hand)" "$drops"
      continue
    fi
    # The suites run only for a file with something to commit.
    if has_change "$rel"; then
      tested=$(git -C "$here" hash-object "$here/$rel")
      if ! red=$(red_suites "$rel"); then
        refuse "$rel" "NOT committed: $rel, on its suites:$red"
        continue
      fi
      # The harness writes settings.json whenever it likes; what gets committed
      # must be what the suites read.
      if [ "$(git -C "$here" hash-object "$here/$rel")" != "$tested" ]; then
        refuse "$rel" "NOT committed: $rel changed while its suites ran; the next run takes it"
        continue
      fi
    fi
    rels+=("$rel")
  done
  # An empty list would hand git no pathspec, which commits everything staged.
  [ ${#rels[@]} -gt 0 ] || return 0
  local err
  if ! err=$(git -C "$here" add -- "${rels[@]}" 2>&1); then
    refuse_all "git add failed: ${err%%$'\n'*}" "${rels[@]}"
    return 0
  fi
  if ! git -C "$here" diff --cached --quiet -- "${rels[@]}" 2>/dev/null; then
    if ! err=$(git -C "$here" commit -q -m "$SUBJECT" -- "${rels[@]}" 2>&1); then
      refuse_all "git commit failed: ${err%%$'\n'*}" "${rels[@]}"
      return 0
    fi
    echo "committed backup snapshot" >&2
    # A commit that never leaves the machine is not a backup, and it leaves main
    # ahead of origin, which is what makes the next push refuse to
    # fast-forward. Push only from main: the commit above went onto whatever
    # HEAD is, so pushing main from another branch would push the wrong thing.
    # A rejected push only warns. Rebasing the user's main from a
    # SessionStart hook is worse than leaving the drift visible.
    if [ "$(git -C "$here" symbolic-ref --quiet --short HEAD)" = main ]; then
      timeout 20 git -C "$here" push -q origin main ||
        echo "backup commit not pushed: it is on this machine only" >&2
    else
      echo "backup commit not pushed: HEAD is not main" >&2
    fi
  fi
}

if [ "$mode" = --commit-run ]; then
  # Started by --commit below, which holds the lock on fd 9 for us and wrote
  # the marker; it goes only when this run ends, so one left behind says it died.
  shift
  commit_run "$@" >/dev/null
  rm -f "$state/running"
  exit 0
fi

if [ "$mode" = --commit ]; then
  mkdir -p "$state" || exit 0
  exec 9>"$state/lock"
  # Got the lock: no run is alive. A marker still there is a run that died.
  if flock -n 9; then
    locked=1
    if [ -s "$state/running" ]; then
      while read -r rel; do
        refuse "$rel" "NOT committed: $rel, the background run that tests it died before it finished; the next run retries"
      done <"$state/running"
      rm -f "$state/running"
    fi
  else
    locked=""
  fi
  # What an earlier run refused stays until the file commits or no longer differs.
  for rel in "${commit_rels[@]}"; do
    [ -f "$(refusal_file "$rel")" ] || continue
    if has_change "$rel"; then cat "$(refusal_file "$rel")"; else rm -f "$(refusal_file "$rel")"; fi
  done
  [ -n "$locked" ] || exit 0
  todo=()
  for rel in "${commit_rels[@]}"; do
    [ -n "${held[$rel]:-}" ] || ! has_change "$rel" || todo+=("$rel")
  done
  [ ${#todo[@]} -gt 0 ] || exit 0
  printf '%s\n' "${todo[@]}" >"$state/running"
  # Detached: its own session, no stdin, and its output in a log, so it holds
  # nothing of the hook's. It inherits fd 9: the lock lives as long as it does.
  setsid nohup bash "$here/backup-sync.sh" --commit-run "${todo[@]}" \
    </dev/null >"$state/last-run.log" 2>&1 &
fi
