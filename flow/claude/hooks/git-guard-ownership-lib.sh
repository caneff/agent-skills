# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run: the owner lookup and its
# cache, and the merge and PR-create policy. It reads the hook's COMMAND, SCAN,
# command views, split_segments and git_target. Each check_* either returns or
# exits 2.

# GitHub owners are case-insensitive: `CANEFF/x` and `caneff/x` name the same
# account, so every owner-vs-login compare lowercases both sides first. `tr`
# over bash's `${,,}`: GitHub logins are ASCII, and `${,,}` folds by locale
# (a Turkish locale maps `I` to dotless `ı`, not `i`), which could turn a
# same-account match into a false block.
ieq() { [ "$(printf '%s' "$1" | tr 'A-Z' 'a-z')" = "$(printf '%s' "$2" | tr 'A-Z' 'a-z')" ]; }

# --- Ownership, cached. ---
# A verdict is keyed on the slug it judged (owner/name, read from the URL), so
# one earned once covers every worktree and URL form of that repo, and a fresh
# `implement-*` worktree never re-asks gh. Only the OWNED verdict is cached:
# it's the hot path (allow), so caching it keeps `gh` off every subsequent
# Bash call, while a not-owned/lookup-failed verdict is never written — a
# block is rare, so re-asking costs nothing and a stale "no" (or a cached
# network blip) can never harden into a permanent block. Delete $cache_dir if
# a repo changes hands.
# A verdict entry is trusted only when it holds its own slug. One written
# before 2026-11-09, under the rule that judged a fork by its parent, holds
# the parent: trusting it would let an owned parent clear a push to someone
# else's fork, so it is re-asked instead. A PR-base verdict lives apart, under
# base/, so a fork's own verdict never clears its parent as a base.
# The owned-or-not functions return 0 owned, 1 not owned (gh answered, a repo
# this login cannot see included), 2 ownership could not be read (gh failed,
# or no checkout); on 2, OWNERSHIP_ERR says why, gh's own error text included,
# so the block can say it was a blip. On a repo gh cannot see, OWNERSHIP_ERR
# holds gh's answer. OWNERSHIP_REPO names the repo judged last, for the block.
OWNERSHIP_ERR=""
OWNERSHIP_REPO=""
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/claude-git-guard"
# `/` becomes `@`, which GitHub names cannot hold, so `a-b/c` and `a/b-c`
# never share a key.
cache_key() { printf '%s' "$1" | tr 'A-Z' 'a-z' | tr '/' '@' | tr -c 'a-z0-9@._-' '_'; }
cached_owned() { # <slug>
  local f
  f="$cache_dir/$(cache_key "$1")"
  [ -f "$f" ] && ieq "$(head -n1 "$f")" "$1"
}
cache_owned() { # <slug>
  mkdir -p "$cache_dir" 2>/dev/null && printf '%s\n' "$1" > "$cache_dir/$(cache_key "$1")" 2>/dev/null
}
# https://github.com/o/n.git, git@github.com:o/n.git and ssh://git@github.com/o/n
# all name the same repo, o/n, printed; 1 for a URL off github. The block text
# names the slug, never the URL: a URL can carry a token.
github_slug() {
  local s
  case "$1" in *github.com*) ;; *) return 1 ;; esac
  s=${1#*github.com}; s=${s#[:/]}; s=${s%/}; s=${s%.git}
  printf '%s' "$s"
}
# gh's own error text from the file $1 into OWNERSHIP_ERR; the file is removed.
gh_failed() {
  local text
  text=$([ -n "$1" ] && tr '\n' ' ' < "$1" | sed 's/ *$//')
  OWNERSHIP_ERR="gh: ${text:-no error text}"
  [ -z "$1" ] || rm -f "$1"
}
# The owned-owners list (#2005): owners besides the login whose repos are the
# user's own, one per line, `#` starting a comment. common/owners.py reads the
# same file for the Python checks. Found beside this hook's real path, as the
# scan lib is.
owners_file="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../../common/owned-owners.txt"
# Is owner $1 the user's: 0 when it is the login (GH_LOGIN, read first) or on
# the list, 1 when on neither, 2 with OWNERSHIP_ERR set when the list cannot
# be read, the login's own repos included (#2005: an unreadable list means
# not owned). A line is read as common/owners.py reads it: `#` starts a
# comment, and surrounding whitespace, a CRLF's CR included, is dropped.
owner_is_owned() {
  local line listed=1
  [ -f "$owners_file" ] && [ -r "$owners_file" ] \
    || { OWNERSHIP_ERR="the owned-owners list $owners_file cannot be read"; return 2; }
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%%#*}
    line=$(printf '%s' "$line" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    [ -n "$line" ] && ieq "$line" "$1" && listed=0
  done < "$owners_file"
  [ -n "$1" ] || return 1
  ieq "$1" "$GH_LOGIN" && return 0
  return $listed
}
# The gh login into GH_LOGIN; 2, with OWNERSHIP_ERR set, when gh cannot say.
gh_login() {
  local errf
  errf=$(mktemp 2>/dev/null) || errf=""
  GH_LOGIN=$(gh api user -q .login 2>"${errf:-/dev/null}") || { gh_failed "$errf"; return 2; }
  [ -z "$errf" ] || rm -f "$errf"
  [ -n "$GH_LOGIN" ] || { OWNERSHIP_ERR="gh: empty answer"; return 2; }
}
# The repo at URL $1, read through the jq filter $2, into GH_ANSWER. 1 when gh
# reached GitHub and was told the repo does not exist for this login, 2 when
# gh could not answer. gh's error text goes to a temp file; with none the
# block says so.
gh_repo() {
  local errf
  errf=$(mktemp 2>/dev/null) || errf=""
  GH_ANSWER=$(gh repo view "$1" --json owner,name,isFork,parent -q "$2" 2>"${errf:-/dev/null}") || {
    gh_failed "$errf"
    case "$OWNERSHIP_ERR" in *"Could not resolve to a Repository"* | *"(HTTP 404)"*) return 1 ;; esac
    return 2
  }
  [ -z "$errf" ] || rm -f "$errf"
  [ -n "$GH_ANSWER" ] || { OWNERSHIP_ERR="gh: empty answer"; return 2; }
}
# Is the repo at URL $1 the user's (owner_is_owned), judged as itself: a
# fork is its own owner's, not its parent's. A URL off github — a local path,
# a private host — is the user's own experiment, with no outward gate.
url_is_owned() {
  local slug
  slug=$(github_slug "$1") || return 0
  OWNERSHIP_REPO=$slug
  cached_owned "$slug" && return 0
  gh_login || return 2
  gh_repo "$1" '.owner.login + "/" + .name' || return
  owner_is_owned "${GH_ANSWER%%/*}" || return
  cache_owned "$slug"
  return 0
}
# Is the PR base the repo at URL $1 resolves to the user's (owner_is_owned):
# its parent when it is a fork, else itself. The URL is named to gh
# explicitly (a bare `gh repo view` would resolve to an `upstream` remote
# instead). base/<key of $1> is written only once that base is verified
# owned, so its presence is the verdict.
base_is_owned() {
  local slug map
  slug=$(github_slug "$1") || return 0
  OWNERSHIP_REPO=$slug
  map="$cache_dir/base/$(cache_key "$slug")"
  [ -f "$map" ] && return 0
  gh_login || return 2
  gh_repo "$1" 'if .isFork then (.parent.owner.login + "/" + .parent.name) else (.owner.login + "/" + .name) end' || return
  OWNERSHIP_REPO=$GH_ANSWER
  owner_is_owned "${GH_ANSWER%%/*}" || return
  mkdir -p "$cache_dir/base" 2>/dev/null && printf '%s\n' "$GH_ANSWER" > "$map" 2>/dev/null
  return 0
}
# The origin of the checkout $1, as a merge judges it: 2 outside a checkout. A
# standalone fork (flow/claude/WORKFLOW.md § Gate 1) is judged as itself
# (#1716); its verdict is the push cache's, keyed on its own slug, so removing
# the marker sends the next merge back to the parent.
standalone_fork() { # <dir>
  [ "$(git -C "$1" config --get remote.origin.gh-resolved 2>/dev/null)" = base ]
}
origin_base_is_owned() { # <dir>
  git -C "$1" rev-parse --show-toplevel >/dev/null 2>&1 || { OWNERSHIP_ERR="not inside a git checkout"; return 2; }
  if standalone_fork "$1"; then
    url_is_owned "$(git -C "$1" remote get-url origin 2>/dev/null)"
    return
  fi
  base_is_owned "$(git -C "$1" remote get-url origin 2>/dev/null)"
}
# The base of a merge that names no repo, in the checkout $1: gh's default, as
# `default_bases_are_owned` reads it, but a standalone fork's own origin. With
# no origin and no resolved gh default nothing says where the merge goes, so
# 3 (#2855): an empty URL is not an owned one.
merge_base_is_owned() { # <dir>
  if git -C "$1" rev-parse --show-toplevel >/dev/null 2>&1; then
    if [ -z "$(git -C "$1" remote get-url origin 2>/dev/null)" ] \
       && [ -z "$(git -C "$1" config --get-regexp '^remote\..*\.gh-resolved$' 2>/dev/null)" ]; then
      PR_WHY="no origin remote and no gh default in the checkout"
      return 3
    fi
    standalone_fork "$1" && { url_is_owned "$(git -C "$1" remote get-url origin 2>/dev/null)"; return; }
  fi
  default_bases_are_owned "$1"
}

# Does the command run a line matching the regex $1, as a command and not as
# text an argument carries? `pr_settle.py ... --merge` is a `gh pr merge` run
# in a process this hook does not see (#1526), so its command line is read as
# one. `gh pr new` is gh's own alias of `gh pr create`, and gh takes the
# repo flag before `pr` and between it and the verb (#2939). A quoted flag
# value is missing from the quote-dropped view, so the value is optional.
gh_opts='([[:space:]]+-[^[:space:];&|()]*([[:space:]]+[^-[:space:];&|()][^[:space:];&|()]*)?)*'
gh_pr="gh${gh_opts}[[:space:]]+pr${gh_opts}[[:space:]]+"
merge_re="(${gh_pr}merge"'|[^[:space:];&|]*pr_settle\.py[^;&|]*[[:space:]]--merge)([[:space:]]|$)'
create_re="${gh_pr}"'(create|new)([[:space:]]|$)'
runs_gh() {
  # Cheap gate on the raw command (heredoc bodies included) before the lexer.
  printf '%s\n' "$COMMAND" | grep -qE "$1" || return 1
  quote_views "$SCAN"
  printf '%s\n' "$BARE" | grep -qE "$cmd_start$1" && return 0
  printf '%s\n' "$EXPANDS" | grep -qE "(\\\$\\(|\`)[[:space:]]*$1" && return 0
  # A shell handed text: `sh -c`, `eval`, a pipe or a heredoc into a shell.
  printf '%s\n' "$BARE" | grep -qE "$shell_handed"
}
# Every spelling of the repo flag gh takes (pflag: `-Ro/r`, `-R=o/r`, any run
# of blanks), up to the value. `-R` only as its own word, so another flag
# ending in it is not one (#2856).
# A repo value: everything up to a space or a separator.
repo_value='[^[:space:];&|)]'
repo_flag='(--repo([[:space:]]+|=)|(^|[[:space:]])-R(=|[[:space:]]*)|GH_REPO=)'
# Owners the text $1 names: `--repo`/`-R` values ([HOST/]OWNER/REPO),
# GH_REPO=, and PR URLs, read with quotes dropped so a quoted value counts. A
# value led by `/`, `~` or `.`, or outside two-to-three segments, is not a
# repo name (e.g. `merge-cleanup --repo <path>`) and names no owner (#803).
# OWNER is the first segment, or the second when a HOST leads. A URL
# (`https://`, `ssh://git@`) loses its scheme, and its OWNER is the segment
# after the host (a `user@` rides along in the host); one with no OWNER prints
# `?`, which never matches the login, so it fails closed. The scp form
# `user@host:OWNER/REPO` (#805) carries no scheme, so it never hits the URL
# rule above and needs its own: only a clean host:OWNER/REPO reads OWNER out;
# anything else with that '@...:' shape prints '?' and fails closed, rather
# than being dropped as "not a repo name" the way a bare path is.
named_owners() {
  local text=${1//\\$'\n'/ }
  printf '%s\n' "$text" | tr -d "'\"" \
    | grep -oE "${repo_flag}${repo_value}+" \
    | sed -E "s#^[[:space:]]*${repo_flag}##" \
    | awk -F/ '
        sub(/^[A-Za-z][A-Za-z0-9+.-]*:\/\//, "") { print ($2 != "" ? $2 : "?"); next }
        $1 ~ /@[^\/]*:/ {
          owner = $1; sub(/^[^:]*:/, "", owner)
          print (owner != "" && NF == 2 ? owner : "?"); next
        }
        !/^[\/~.]/ && NF >= 2 && NF <= 3 { print (NF == 3 ? $2 : $1) }'
  printf '%s\n' "$1" | grep -oE 'github\.com/[^/[:space:]]+/[^/[:space:]]+/pull/' \
    | cut -d/ -f2
}
# The text $1, continued lines joined and without the `-R` of a command such as `ls` or `rg`, which is not a
# repo flag (#2939), into REPO_TEXT. The words are read by the tokenizer, so a
# quoted `;` starts no command. Text the tokenizer may misread
# (`tokenizer_unsure`) and a reader that fails keep every `-R`.
drop_other_dash_r() { # <text>
  local text=${1//\\$'\n'/ } out
  REPO_TEXT=$text
  [[ "$text" == *-R* ]] || return 0
  command_views
  ! tokenizer_unsure "$text" || return 0
  out=$(printf '%s' "$text" | python3 -I "$hooks_dir/git-guard-read.py" repo-flags 2>/dev/null) || return 0
  REPO_TEXT=$out
}
# Every owner in the list $1 is the user's (owner_is_owned); 2, naming them,
# when the login or the owned-owners list cannot be read.
owners_are_owned() {
  local owner
  OWNERSHIP_REPO="the repo the command names (owner $(printf '%s' "$1" | paste -sd, -))"
  gh_login || return 2
  while IFS= read -r owner; do
    owner_is_owned "$owner" || return
  done <<< "$1"
}
# A name found anywhere in the command is checked on top of what the command
# acts on, never instead of it, so a name on another command or inside a
# quoted subject can only block. Read from the whole command, heredoc bodies
# included when a shell is handed the text.
command_owners_are_owned() {
  local owners
  read_command_text
  drop_other_dash_r "$COMMAND_TEXT"
  owners=$(named_owners "$REPO_TEXT")
  [ -z "$owners" ] || owners_are_owned "$owners"
}
# Does every command the shell runs that matches $1 name its repo itself,
# unquoted? Then gh reads no default base from a checkout.
every_run_names_its_repo() { # <regex>
  local segment segments
  command_views
  segments=$(split_segments "$CMD_BARE" | grep -E "$1")
  [ -n "$segments" ] || return 1
  while IFS= read -r segment; do
    [ -n "$(named_owners "$segment")" ] || return 1
  done <<< "$segments"
}
# The checkout gh runs in, into GH_DIR: the session's, or that of one leading
# `cd <absolute path> &&`. 3, PR_WHY saying why, when it cannot be told.
gh_dir() {
  GH_DIR=.
  read_command_text
  runs_cd "$COMMAND_TEXT" || return 0
  # A shell handed text can cd again inside quotes, and a lone `&` runs the
  # leading cd in a background shell, leaving gh in the session directory.
  PR_WHY="a cd beside text handed to a shell"
  [ "$cmd_handed" = 1 ] && return 3
  PR_WHY="a cd beside a background '&'"
  printf '%s\n' "$CMD_BARE" | sed -E 's/&&|\|&|[<>]&|&>//g' | grep -q '&' && return 3
  git_target "" || { PR_WHY=$TARGET_WHY; return 3; }
  GH_DIR=$TARGET_TOP
}
# Returns as base_is_owned does: 0 owned, 1 not owned, 2 gh could not answer,
# and 3, PR_WHY saying why, when the base cannot be told. A merge that names
# its repo keeps the session checkout's origin as its second check.
merge_is_owned() {
  if every_run_names_its_repo "$merge_re"; then
    origin_base_is_owned . || return
  else
    gh_dir || return
    merge_base_is_owned "$GH_DIR" || return
  fi
  # The checkout is already verified; what is left unread is the named repo.
  command_owners_are_owned
}
# The command a repo name is read from, into COMMAND_TEXT: heredoc bodies
# stripped, unless a shell is handed the text.
read_command_text() {
  command_views
  COMMAND_TEXT=$SCAN
  [ "$cmd_handed" != 1 ] || COMMAND_TEXT=$COMMAND
}
# `read_command_text` for a checker that cuts the command into segments: the
# lexer runs only when the command, quotes dropped, matches the regex $1, else
# COMMAND_TEXT is the stripped text.
read_text_for() { # <regex>
  local plain
  plain=$(unquoted "$COMMAND")
  COMMAND_TEXT=$SCAN
  [[ ! "$plain" =~ $1 ]] || read_command_text
}
# Does a repo flag anywhere in the command hold a shell expansion (#2374)? Read
# from the whole command, quotes dropped and `drop_other_dash_r`'s text, never cut
# at a separator or a line: a quoted title or body holds both, and would carry
# the flag out of what was read. An expansion on another command's flag refuses
# too.
repo_is_expanded() {
  local text
  read_command_text
  drop_other_dash_r "$COMMAND_TEXT"
  text=$REPO_TEXT
  printf '%s\n' "$text" | tr -d "'\"" \
    | grep -qE "${repo_flag}${repo_value}*[\$\`]"
}
# Every repo gh could take as a PR's default base in the checkout $1: each
# github remote as itself and, when it is a fork, its parent, plus a repo
# `gh repo set-default` names outright. gh orders the remotes (`upstream`, `github`, `origin`) and
# honours set-default, so judging them all blocks whatever it picks. Outside a
# checkout gh has no default, so 2.
default_bases_are_owned() { # <dir>
  local url
  git -C "$1" rev-parse --git-dir >/dev/null 2>&1 || { OWNERSHIP_ERR="not inside a git checkout"; return 2; }
  while IFS= read -r url; do
    url_is_owned "$url" || return
    base_is_owned "$url" || return
  done < <(git -C "$1" remote -v | awk '$3 == "(fetch)" { print $2 }'
           git -C "$1" config --get-regexp '^remote\..*\.gh-resolved$' | awk '$2 ~ /\// { print "https://github.com/" $2 }')
}
# The base of a `gh pr create`: every repo the command names must be the
# user's (owner_is_owned), and unless each create the shell runs names its
# repo itself, unquoted, gh's default base must be too. 3, PR_WHY saying why,
# when a named repo is an expansion, or the default base is read from a
# checkout this guard cannot tell (`git_target`).
pr_create_is_owned() {
  PR_WHY="a shell expansion in the repo it names"
  repo_is_expanded && return 3
  command_owners_are_owned || return
  every_run_names_its_repo "$create_re" && return 0
  gh_dir || return
  default_bases_are_owned "$GH_DIR"
}
# The two block texts every policy shares: ownership unreadable (rc 2), and
# the gh answer behind a not-owned verdict on a repo gh cannot see.
lookup_blocked() { # <what the command does, as a lead-in, or empty>
  echo "BLOCKED: $1could not verify ownership of ${OWNERSHIP_REPO:-this checkout} (${OWNERSHIP_ERR:-no error text}) — retry once it can be verified. This is a lookup failure, not a foreign repo." >&2
}
unseen_note() {
  [ -z "$OWNERSHIP_ERR" ] || printf ' (%s — if it is yours, the gh token cannot see it.)' "$OWNERSHIP_ERR"
}

# --- PR merge policy: your repo = allowed, anyone else's = handed off. ---

check_merge() {
if runs_gh "$merge_re"; then
  OWNERSHIP_ERR="" OWNERSHIP_REPO=""
  merge_is_owned; rc=$?
  if [ "$rc" = 2 ]; then
    lookup_blocked "'$COMMAND' merges a PR; "
    exit 2
  elif [ "$rc" = 3 ]; then
    echo "BLOCKED: '$COMMAND' merges a PR, and this guard cannot tell its base ($PR_WHY). Run it from the checkout itself, or as 'cd <absolute path> && gh pr merge <n> --repo <owner>/<name>' with a literal path and no other cd, or hand the user the exact '! gh pr merge ...' line." >&2
    exit 2
  elif [ "$rc" != 0 ]; then
    echo "BLOCKED: '$COMMAND' merges a PR on a repo you don't own.$(unseen_note) That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact '! gh pr merge ...' line to run themselves. Do not attempt it yourself." >&2
    exit 2
  fi
fi
}

# A worker's workspace: a linked worktree of either harness, or any checkout on
# an `implement-<n>` branch. WORKER_AT names what matched.
worker_checkout() { # <dir>
  local top branch
  top=$(git -C "$1" rev-parse --show-toplevel 2>/dev/null) || return 1
  case "$top/" in
    */.claude/worktrees/* | */.gemini/antigravity-cli/worktrees/*) WORKER_AT=$top; return 0 ;;
  esac
  branch=$(git -C "$1" branch --show-current 2>/dev/null)
  [[ "$branch" =~ ^implement-[0-9]+$ ]] || return 1
  WORKER_AT="branch $branch"
}
# Is the create a worker's: judged in the session's checkout and in the one gh
# runs in, so neither clears the other. 1 no, and 3, PR_WHY saying why, when the
# second cannot be told.
create_is_a_workers() {
  worker_checkout . && return 0
  gh_dir || return 3
  [ "$GH_DIR" != . ] && worker_checkout "$GH_DIR"
}

# --- PR create policy: a PR whose base is yours = allowed, else handed off. ---
# A worker's own goes through implement/pr_tail.py (#3067), which refuses a body
# with no `Door:` line and runs its `gh` in a process this hook does not read.

check_pr_create() {
if runs_gh "$create_re"; then
  OWNERSHIP_ERR="" OWNERSHIP_REPO=""
  pr_create_is_owned; rc=$?
  if [ "$rc" = 2 ]; then
    lookup_blocked "'$COMMAND' opens a PR; "
    exit 2
  elif [ "$rc" = 3 ]; then
    echo "BLOCKED: '$COMMAND' opens a PR, and this guard cannot tell its base ($PR_WHY). Run it from the checkout itself, or as 'cd <absolute path> && gh pr create --repo <owner>/<name> ...' with a literal path, '--repo' unquoted on the 'gh pr create' and no other cd, or hand the user the exact '! gh pr create ...' line." >&2
    exit 2
  elif [ "$rc" != 0 ]; then
    echo "BLOCKED: '$COMMAND' opens a PR on $OWNERSHIP_REPO, a repo you don't own.$(unseen_note) That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact '! gh pr create --repo <base> --head <owner>:<branch> --title ... --body ...' line, title and body drafted, to run in their own shell. Do not attempt it yourself." >&2
    exit 2
  fi
  create_is_a_workers; rc=$?
  if [ "$rc" = 3 ]; then
    echo "BLOCKED: '$COMMAND' opens a PR, and this guard cannot tell where gh runs ($PR_WHY), so it could be a worker's. Run it from the checkout itself, or as 'cd <absolute path> && gh pr create ...' with a literal path and no other cd." >&2
    exit 2
  elif [ "$rc" = 0 ]; then
    echo "BLOCKED: '$COMMAND' opens a PR from a worker workspace ($WORKER_AT) without the Door check. Write the body file (implement/references/pr.md § The PR), then run: python3 ~/.agents/skills/implement/pr_tail.py --title \"<title>\" --ticket <n> [--ticket <m>...] [--body-file <path>]" >&2
    exit 2
  fi
fi
}
