#!/usr/bin/env bash
# PostToolUse(Bash) hook: after a `git push` to a repo's default branch,
# fast-forward that repo's primary checkout when it is clean and on that
# branch (#1657). `merge-cleanup` already does this for a PR landing; this
# covers a direct push from a linked worktree, which never runs it.
#
# Contract: read the PostToolUse JSON on stdin. A command that is not a push
# prints nothing. Every push prints one line as additionalContext: what it
# fast-forwarded, or why it skipped (could not parse, could not read the
# result, push did not land, not the default branch, no primary checkout,
# dirty, on another branch, not a fast-forward). It never stashes, resets or
# switches branches. Always exits 0: it never blocks the turn.

set -u
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
# shellcheck source=command-scan-lib.sh
. "$here/command-scan-lib.sh" 2>/dev/null || exit 0

say() { # <line>: the one line the session reads
  jq -n --arg m "fast-forward-primary: $1" \
    '{hookSpecificOutput:{hookEventName:"PostToolUse",additionalContext:$m}}'
  exit 0
}

event="$(cat)"
cmd="$(jq -r '.tool_input.command // ""' <<<"$event" 2>/dev/null)"
case "$cmd" in *push*) ;; *) exit 0 ;; esac

# Only a push that is run counts: not one in a quoted string, comment or heredoc.
quote_views "$(strip_heredocs <<<"$cmd")"
# `git [-C dir | -c k=v ...] push` at the start of a command is a push; `git log
# --grep push` and `echo git push` are not.
re_push='(^|[;&|(])[[:space:]]*git([[:space:]]+(-C[[:space:]]+[^[:space:]]+|-c[[:space:]]+[^[:space:]]+|-[^[:space:]]+))*[[:space:]]+push([[:space:]]|$)'
[[ "$BARE" =~ $re_push ]] || exit 0

cwd="$(jq -r '.cwd // ""' <<<"$event" 2>/dev/null)"
[ -n "$cwd" ] && [ -d "$cwd" ] || say "skipped: could not read the push's working directory from the event; nothing synced."

# The last command segment that starts with `git` and names `push`, as written.
seg=""
while IFS= read -r piece; do
  [[ "$piece" =~ ^[[:space:]]*git[[:space:]] && "$piece" =~ [[:space:]]push([[:space:]]|$) ]] && seg="$piece"
done < <(printf '%s\n' "$cmd" | sed -E 's/(&&|\|\||;|\|)/\n/g')
unparsed() { say "skipped: could not parse the push command ($1); nothing synced."; }
[ -n "$seg" ] || unparsed "no segment starting with git"
case "$seg" in *'$'*|*'`'*|*'('*|*')'*|*'<'*|*'>'*) unparsed "it expands or redirects" ;; esac

read -ra words <<<"$seg"   # words[0]=git
[ "${words[1]:-}" = push ] || unparsed "options between git and push"
set -- "${words[@]:1}"; words=("$@")   # words[0]=push
remote="" ; specs=()
i=1
while [ "$i" -lt "${#words[@]}" ]; do
  w="${words[$i]}"; w="${w#[\"\']}"; w="${w%[\"\']}"
  case "$w" in
    --all|--mirror|--tags|--delete|-d|--prune) unparsed "$w" ;;
    -o|--push-option|--repo|--receive-pack|--exec) unparsed "$w takes a separate value" ;;
    -*) ;;
    *) if [ -z "$remote" ]; then remote="$w"; else specs+=("$w"); fi ;;
  esac
  i=$((i+1))
done

# The result: a PostToolUse event only fires for a command that ran, but its
# output must be readable to know the push landed.
resp_ok="$(jq -r '.tool_response | if type=="object" and ((.stdout|type)=="string" or (.stderr|type)=="string") then "yes" else "no" end' <<<"$event" 2>/dev/null)"
[ "$resp_ok" = yes ] || say "skipped: could not read the push's result from the event; nothing synced."
output="$(jq -r '.tool_response | (.stdout // "") + "\n" + (.stderr // "")' <<<"$event")"
if grep -qE '\[(remote )?rejected\]|error: failed to push|^fatal:' <<<"$output"; then
  say "skipped: the push did not land; nothing synced."
fi

git -C "$cwd" rev-parse --git-dir >/dev/null 2>&1 || say "skipped: $cwd is not a git checkout; nothing synced."
[ -n "$remote" ] || remote="$(git -C "$cwd" rev-parse --abbrev-ref '@{upstream}' 2>/dev/null | sed 's|/.*||')"
[ -n "$remote" ] || remote=origin
case "$remote" in */*|*:*) unparsed "remote $remote is a URL, not a name" ;; esac

# Branches the push updated.
current="$(git -C "$cwd" symbolic-ref --short -q HEAD 2>/dev/null || true)"
targets=()
if [ "${#specs[@]}" = 0 ]; then
  up="$(git -C "$cwd" rev-parse --abbrev-ref '@{upstream}' 2>/dev/null || true)"
  if [ -n "$up" ]; then targets+=("${up#*/}")
  elif [ -n "$current" ]; then targets+=("$current")
  else unparsed "no refspec, no upstream and a detached HEAD"; fi
else
  for s in "${specs[@]}"; do
    s="${s#[\"\']}"; s="${s%[\"\']}"; s="${s#+}"
    src="${s%%:*}"; dst="${s#*:}"; [ "$src" = "$s" ] && dst="$s"
    [ -n "$src" ] || unparsed "a delete refspec"
    if [ "$dst" = HEAD ]; then
      [ -n "$current" ] || unparsed "HEAD is detached"
      dst="$current"
    fi
    targets+=("${dst#refs/heads/}")
  done
fi

default="$(git -C "$cwd" symbolic-ref --short -q "refs/remotes/$remote/HEAD" 2>/dev/null || true)"
default="${default#"$remote"/}"
[ -n "$default" ] || say "skipped: could not resolve $remote's default branch (no refs/remotes/$remote/HEAD); nothing synced."
hit=0
for t in "${targets[@]}"; do [ "$t" = "$default" ] && hit=1; done
[ "$hit" = 1 ] || say "skipped: pushed ${targets[*]}, not the default branch $default; primary checkout untouched."

common="$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
case "$common" in
  */.git) primary="${common%/.git}" ;;
  *) say "skipped: no primary checkout (the repo is bare or its git dir is not .git); nothing synced." ;;
esac
[ -d "$primary" ] || say "skipped: primary checkout $primary is gone; nothing synced."

on="$(git -C "$primary" symbolic-ref --short -q HEAD 2>/dev/null || true)"
[ "$on" = "$default" ] || say "skipped: primary checkout $primary is on branch ${on:-(detached)}, not $default; left alone."
status="$(git -C "$primary" status --porcelain 2>/dev/null)" || say "skipped: could not read $primary's status; left alone."
[ -z "$status" ] || say "skipped: primary checkout $primary is dirty; left alone."

if err="$(git -C "$primary" pull --ff-only -q "$remote" "$default" 2>&1)"; then
  say "fast-forwarded $primary to $remote/$default ($(git -C "$primary" rev-parse --short HEAD))."
fi
say "skipped: not a fast-forward or the pull failed in $primary: $(head -1 <<<"$err"); left alone."
