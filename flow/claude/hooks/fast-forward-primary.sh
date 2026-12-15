#!/usr/bin/env bash
# PostToolUse(Bash) hook: after a `git push` to a repo's default branch,
# fast-forward that repo's primary checkout when it is clean and on that
# branch (#1657). `merge-cleanup` already does this for a PR landing; this
# covers a direct push from a linked worktree, which never runs it.
#
# Contract: read the PostToolUse JSON on stdin. A command with no push
# prints nothing. Every push prints one line as additionalContext: what it
# fast-forwarded, or why it skipped (could not run, could not parse, could
# not read the result, push did not land, not the default branch, no primary
# checkout, dirty, on another branch, not a fast-forward). A command with
# several pushes gets one note per push. It never stashes, resets or
# switches branches. Always exits 0: it never blocks the turn.

set -u
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
event="$(cat)"

emit() { # <text>: the one line the session reads
  printf '%s\n' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' |
    sed 's|^|{"hookSpecificOutput":{"hookEventName":"PostToolUse","additionalContext":"fast-forward-primary: |; s|$|"}}|'
}
die() { # <why>: a push is announced even when the hook cannot run
  case "$event" in *push*) emit "could not run ($1); nothing synced." ;; esac
  exit 0
}
command -v jq >/dev/null 2>&1 || die "jq is not on PATH"
command -v awk >/dev/null 2>&1 || die "awk is not on PATH"
# shellcheck source=command-scan-lib.sh
. "$here/command-scan-lib.sh" 2>/dev/null || die "command-scan-lib.sh is missing beside the hook"

cmd="$(jq -r '.tool_input.command // ""' <<<"$event" 2>/dev/null)" || die "the event is not JSON"
case "$cmd" in *push*) ;; *) exit 0 ;; esac

# Command segments, cut only at a separator outside quotes (`;` `&&` `||` `|`
# or a newline); a separator inside a quoted string, or a `#` comment, never
# splits or counts (#2639). Segments come back \001-terminated, so a quoted
# newline stays inside its segment; an unterminated quote ends the output with
# a \002 marker. `wstart` is the shared lexer's `word_start`: a `#` opens a
# comment only there; a backslash at a line's end joins the next line.
SEGMENT_AWK='
function flush() { if (seg ~ /[^ \t\n]/) printf "%s\001", seg; seg = "" }
BEGIN { q = ""; seg = ""; cont = 0; wstart = 1; sq = "\047" }
{
  n = length($0); i = 1
  while (i <= n) {
    c = substr($0, i, 1)
    if (q == sq) { seg = seg c; if (c == sq) q = ""; i++; continue }
    if (q == "\"") {
      if (c == "\\") { seg = seg c substr($0, i + 1, 1); i += 2; continue }
      seg = seg c; if (c == "\"") q = ""; i++; continue
    }
    if (c == "#" && wstart) break
    if (c == sq || c == "\"") { q = c; seg = seg c; i++; wstart = 0; continue }
    if (c == "\\") {
      if (i == n) { seg = seg " "; cont = 1; i++; continue }
      seg = seg c substr($0, i + 1, 1); i += 2; wstart = 0; continue
    }
    two = substr($0, i, 2)
    if (two == "&&" || two == "||") { flush(); i += 2; wstart = 1; continue }
    if (c == ";" || c == "|") { flush(); i++; wstart = 1; continue }
    seg = seg c; wstart = (c ~ /[ \t\v\f\r;&|(]/); i++
  }
  if (q != "") seg = seg "\n"
  else if (cont) cont = 0
  else { flush(); wstart = 1 }
}
END { flush(); if (q != "") printf "\002" }'
segments() { # stdin: a command -> one non-blank segment per \001
  sed -E 's/[0-9]*>&[0-9]+//g; s/[0-9]*>[[:space:]]*\/dev\/null//g' | LC_ALL=C awk "$SEGMENT_AWK"
}
stripped="$(strip_heredocs <<<"$cmd")"
segs_out="$(printf '%s\n' "$stripped" | segments)"
# a command with text always yields a segment; none means the split itself failed
[ -n "$segs_out" ] || die "the command could not be split"
raw_segs=(); bare_segs=(); unterminated=0
while IFS= read -r -d $'\001' s || [ -n "$s" ]; do
  case "$s" in *$'\002'*) unterminated=1; s="${s//$'\002'/}"; s="${s%$'\n'}" ;; esac
  [ -n "$s" ] || continue
  raw_segs+=("$s")
  quote_views "$s"
  bare_segs+=("${BARE//$'\n'/ }")
done <<<"$segs_out"

# `git [-C dir | -c k=v ...] push` leading a segment is a push.
re_push='^[[:space:]]*git([[:space:]]+(-C|-c)[[:space:]]+[^[:space:]]+|[[:space:]]+-[^[:space:]]+)*[[:space:]]+push([[:space:]]|$)'
found=0
for s in "${bare_segs[@]}"; do [[ "$s" =~ $re_push ]] && found=1; done
[ "$found" = 1 ] || exit 0

notes=()
note() { notes+=("$1"); }
unparsed() { note "skipped: could not parse the push command ($1); nothing synced."; }
finish() { # print the notes, one line
  local out="" n
  for n in "${notes[@]}"; do out="${out:+$out | }$n"; done
  emit "$out"
  exit 0
}

[ "$unterminated" = 0 ] || { unparsed "a quote is never closed"; finish; }

cwd="$(jq -r '.cwd // ""' <<<"$event" 2>/dev/null)"
[ -n "$cwd" ] && [ -d "$cwd" ] || { note "skipped: could not read the push's working directory from the event; nothing synced."; finish; }

# The result: the event fires for a command that ran, but its output must be
# readable to know the push landed.
resp_ok="$(jq -r '.tool_response | if type=="object" and ((.stdout|type)=="string" or (.stderr|type)=="string") then "yes" else "no" end' <<<"$event" 2>/dev/null)"
[ "$resp_ok" = yes ] || { note "skipped: could not read the push's result from the event; nothing synced."; finish; }
output="$(jq -r '.tool_response | (.stdout // "") + "\n" + (.stderr // "")' <<<"$event")"
if grep -qE '\[(remote )?rejected\]|error: failed to push|^fatal:' <<<"$output"; then
  note "skipped: the push did not land; nothing synced."; finish
fi

plain() { # <word>: no quote, expansion, redirect or tilde in it
  case "$1" in ''|*[\"\'\$\`\(\)\<\>~]*) return 1 ;; esac
}
resolve() { # <dir> <base>: the absolute directory, or fail; a relative one is refused
  case "$1" in /*) ;; *) return 1 ;; esac
  plain "$1" && (cd "$1" 2>/dev/null && pwd -P)
}

# One push: sync its repo's primary checkout, or note why not. $1 is the
# directory the command ran it from ("" when a `cd` made that unknown).
handle_push() {
  local dir=$1; shift
  local words=("$@") i=1 w raw remote="" specs=() targets=() s src dst
  [ -n "$dir" ] || { unparsed "an earlier cd target is not an absolute plain path"; return; }
  while [ "${words[$i]:-push}" != push ]; do
    case "${words[$i]}" in
      -C) plain "${words[$((i+1))]:-}" || { unparsed "-C target"; return; }
          dir="$(resolve "${words[$((i+1))]}")" || { unparsed "-C target is not an absolute directory"; return; }
          i=$((i+2)) ;;
      -c) i=$((i+2)) ;;
      *) unparsed "git option ${words[$i]}"; return ;;
    esac
  done
  [ "${words[$i]:-}" = push ] || { unparsed "no push word"; return; }
  for ((i=i+1; i<${#words[@]}; i++)); do
    w="${words[$i]}"
    raw=$w
    w="${w#[\"\']}"; w="${w%[\"\']}"
    plain "$w" || { unparsed "an argument expands or redirects"; return; }
    # a quote opened and not closed in this word: a quoted argument holding a space
    case "$raw" in [\"\']*[!\"\'] | [!\"\']*[\"\']) unparsed "a quoted argument holds a space"; return ;; esac
    case "$w" in
      --all|--mirror|--tags|--delete|-d|--prune) unparsed "$w"; return ;;
      -o|--push-option|--repo|--receive-pack|--exec) unparsed "$w takes a separate value"; return ;;
      -*) ;;
      *) if [ -z "$remote" ]; then remote="$w"; else specs+=("$w"); fi ;;
    esac
  done
  git -C "$dir" rev-parse --git-dir >/dev/null 2>&1 || { note "skipped: $dir is not a git checkout; nothing synced."; return; }

  local up current
  up="$(git -C "$dir" rev-parse --abbrev-ref '@{upstream}' 2>/dev/null || true)"
  [ -n "$remote" ] || remote="${up%%/*}"
  [ -n "$remote" ] || remote=origin
  case "$remote" in */*|*:*) unparsed "remote $remote is a URL, not a name"; return ;; esac

  current="$(git -C "$dir" symbolic-ref --short -q HEAD 2>/dev/null || true)"
  if [ "${#specs[@]}" = 0 ]; then
    if [ -n "$up" ]; then targets+=("${up#*/}")
    elif [ -n "$current" ]; then targets+=("$current")
    else unparsed "no refspec, no upstream and a detached HEAD"; return; fi
  else
    for s in "${specs[@]}"; do
      s="${s#[\"\']}"; s="${s%[\"\']}"; s="${s#+}"
      src="${s%%:*}"; dst="${s#*:}"; [ "$src" = "$s" ] && dst="$s"
      [ -n "$src" ] || { unparsed "a delete refspec"; return; }
      if [ "$dst" = HEAD ]; then
        [ -n "$current" ] || { unparsed "HEAD is detached"; return; }
        dst="$current"
      fi
      targets+=("${dst#refs/heads/}")
    done
  fi

  local default hit=0 t common primary on status err
  default="$(git -C "$dir" symbolic-ref --short -q "refs/remotes/$remote/HEAD" 2>/dev/null || true)"
  default="${default#"$remote"/}"
  [ -n "$default" ] || { note "skipped: could not resolve $remote's default branch (no refs/remotes/$remote/HEAD); nothing synced."; return; }
  for t in "${targets[@]}"; do [ "$t" = "$default" ] && hit=1; done
  [ "$hit" = 1 ] || { note "skipped: pushed ${targets[*]}, not the default branch $default; primary checkout untouched."; return; }

  common="$(git -C "$dir" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
  case "$common" in
    */.git) primary="${common%/.git}" ;;
    *) note "skipped: no primary checkout (the repo is bare or its git dir is not .git); nothing synced."; return ;;
  esac
  [ -d "$primary" ] || { note "skipped: primary checkout $primary is gone; nothing synced."; return; }

  on="$(git -C "$primary" symbolic-ref --short -q HEAD 2>/dev/null || true)"
  [ "$on" = "$default" ] || { note "skipped: primary checkout $primary is on branch ${on:-(detached)}, not $default; left alone."; return; }
  status="$(git -C "$primary" status --porcelain 2>/dev/null)" || { note "skipped: could not read $primary's status; left alone."; return; }
  [ -z "$status" ] || { note "skipped: primary checkout $primary is dirty; left alone."; return; }

  if err="$(git -C "$primary" pull --ff-only -q "$remote" "$default" 2>&1)"; then
    note "fast-forwarded $primary to $remote/$default ($(git -C "$primary" rev-parse --short HEAD))."
  else
    note "skipped: not a fast-forward or the pull failed in $primary: $(head -1 <<<"$err"); left alone."
  fi
}

# Walk the segments in order. An absolute `cd` moves the directory later
# pushes run from; any other `cd` makes it unknown.
curdir="$cwd"
for i in "${!raw_segs[@]}"; do
  read -ra w <<<"${raw_segs[$i]//$'\n'/ }"
  case "${w[0]:-}" in
    cd) curdir="$(resolve "${w[1]:-}")" || curdir="" ;;
    git) [[ "${bare_segs[$i]}" =~ $re_push ]] && handle_push "$curdir" "${w[@]}" ;;
  esac
done
finish
