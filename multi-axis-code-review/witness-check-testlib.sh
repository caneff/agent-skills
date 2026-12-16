# shellcheck shell=bash
# Sourced by the witness-check*.test.sh suites: the fixture repos, the stubbed box and the
# assertion helpers. Every suite runs the real script. The caller sets `set -euo pipefail`
# and ends with `finish <its path>`.
# BASH_SOURCE rather than `git rev-parse --show-toplevel`, and GIT_* scrubbed:
# a caller's leaked GIT_DIR/GIT_WORK_TREE would point git at the caller's repo
# (#620).
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$here/.." && pwd)"
fail=0

# Prose can claim isolation; only running the check witnesses it. Every run below calls the
# script the skill tells reviewers to call, never a copy.
checker="$here/witness-check.sh"
[ -f "$checker" ] || { echo "FAIL: missing $checker" >&2; exit 1; }

scratch="$(mktemp -d)" || { echo "FAIL: mktemp -d" >&2; exit 1; }
fake_pids=()
finished=0
cleanup() {
  local rc=$?
  kill "${fake_pids[@]}" 2>/dev/null
  git -C "$scratch/repo" worktree prune 2>/dev/null
  rm -rf "$scratch"
  # `check` only records a failure: a suite that ends without `finish` would exit 0 over it.
  [ "$finished" -eq 1 ] || [ "$rc" -ne 0 ] || { echo "FAIL: the suite ended without finish" >&2; exit 1; }
}
trap cleanup EXIT
. "$here/../tests/fixture-identity.sh"
make_repo() { # <name> <setup commands, run in the new repo> -> the reviewed worktree's path
  # The reviewed tree is a LINKED worktree, which is what every review in this lane runs on: its
  # `.git` is a file holding a gitdir pointer, so a byte copy of it would share this repo's index.
  (
    cd "$scratch" && git init -q -b main "$1" && cd "$1" &&
    fixture_identity "$scratch/$1" "$scratch" && eval "$2" &&
    git add -A && git commit -qm base &&
    git worktree add -q --detach "$scratch/$1-reviewed" HEAD
  ) >/dev/null 2>&1 || { echo "FAIL: could not build fixture repo $1" >&2; exit 1; }
  printf '%s\n' "$scratch/$1-reviewed"
}
base_setup='printf "assert 1 == 1\n" >m1.py
printf "assert 1 == 1\n" >m2.py
printf "x = 1\nx = 1\n" >dup.py
printf "aaa\n" >ov.txt
printf "start\nold line\nend\n" >lit.txt'
repo="$(make_repo repo "$base_setup")"
[ -f "$repo/.git" ] || { echo "FAIL: the fixture's reviewed tree is not a linked worktree" >&2; exit 1; }

# A scratch HOME so nothing a run writes reaches the real one, and a ledger path always
# substituted in, never the real one. The idle-box `ps` and `herdr` shims pin the box: the bound
# reads the live agents, so on a loaded box an overlap assertion would go red for the machine's state.
home="$scratch/home"; mkdir -p "$home/.agents" "$scratch/bin"
ln -s "$repo_root" "$home/.agents/skills"
# The stub box is 30 claude sessions, one of them working: the idle shape of #2233. Each is a
# real live process, because the counter checks a session record's `procStart` against /proc.
mkdir -p "$home/.claude/sessions"
for i in $(seq 1 30); do
  sleep 600 >/dev/null 2>&1 &
  pid=$!; fake_pids+=( "$pid" )
  start="$(sed 's/.*) //' "/proc/$pid/stat" | cut -d' ' -f20)"
  printf '{"pid": %s, "sessionId": "sid-%s", "procStart": "%s"}\n' "$pid" "$i" "$start" >"$home/.claude/sessions/$pid.json"
done
printf '%s\n' "${fake_pids[@]}" >"$scratch/claude.pids"
cat >"$scratch/bin/ps" <<STUB
#!/usr/bin/env bash
case "\$*" in
  *pid,comm*) sed 's/\$/ claude/' '$scratch/claude.pids' ;;
  *) sed 's/.*/claude/' '$scratch/claude.pids' ;;
esac
STUB
herdr_listing() { # <how many of the 30 panes are working; the rest are idle or done>
  python3 -c 'import json, sys
n = int(sys.argv[1])
print(json.dumps({"result": {"agents": [
    {"agent_status": "working" if i <= n else ("idle" if i % 2 else "done"),
     "agent_session": {"value": f"sid-{i}"}} for i in range(1, 31)]}}))' "$1"
}
herdr_listing 1 >"$scratch/herdr.idle"
printf '#!/usr/bin/env bash\ncat %q\n' "$scratch/herdr.idle" >"$scratch/bin/herdr"
chmod +x "$scratch/bin/ps" "$scratch/bin/herdr"
# job-run's admission reads free memory from /proc/meminfo, so every capped run would read
# `unknown (no memory)` on a loaded box; a roomy fake pins it, as job-run-testlib.sh does. A
# suite that tests the refusal sets its own.
printf 'MemTotal: 67108864 kB\nMemFree: 67108864 kB\nMemAvailable: 67108864 kB\n' >"$scratch/meminfo.roomy"
export JOB_RUN_MEMINFO="$scratch/meminfo.roomy"
real_git="$(command -v git)"
cache="$home/.cache/agent-reviews/skills"

run() { # <reviewed tree> <checker args...>: stdout+stderr of one call; exit status is the call's
  local tree="$1"; shift
  ( cd "$tree" && env -u PYTHONDONTWRITEBYTECODE HOME="$home" PATH="${shim:+$shim:}$scratch/bin:$PATH" \
      bash "$checker" --worktree "$tree" "$@" 2>&1 )
}
trees() { git -C "$repo" worktree list | wc -l; }
ledger="$scratch/ledger.jsonl"
LA=(--repo skills --ticket 1 --round 1 --ledger "$ledger")
break_m1=(--file m1.py --old 'assert 1 == 1' --new 'assert 1 == 2')
row_field() { # <ledger> <mutation id> <dotted field>... -> the values, space-joined, or MISSING
  python3 - "$@" <<'PY'
import json, os, sys
path, mid, *fields = sys.argv[1:]
rows = [json.loads(l) for l in open(path)] if os.path.exists(path) else []
hit = [r for r in rows if r.get("mutation_id") == mid]
def get(row, dotted):
    for key in dotted.split("."):
        row = row[key]
    return row
print(" ".join(str(get(hit[0], f)) for f in fields) if len(hit) == 1 else "MISSING")
PY
}
check() { # <description> <command...>: fails the suite with the description when the command is false
  local why="$1"; shift
  "$@" || { echo "FAIL: $why" >&2; fail=1; }
}
finish() { # <suite path>: the suite's verdict and exit status
  finished=1
  if [ "$fail" -eq 0 ]; then
    echo "PASS $1"
  else
    exit 1
  fi
}
