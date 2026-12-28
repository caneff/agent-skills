#!/usr/bin/env bash
# Runs every test suite git tracks: the merge gate (the command AGENTS.md's
# `## End-to-end seam` names), not a push hook.
# Suites: `*.test.sh` (bash), `*_test.py` (`uv run --locked pytest <file>`),
# `*.test.mjs` (`node --test` through `tests/lane-node.sh`), each `Cargo.toml`
# (`cargo test`) and each mod folder under `flow/mods/` (`claude plugin test`).
# A bare run exits non-zero on the first failure; a bare full run over
# `tests/time-budget.json` fails too. `--changed <base>` runs the suites the diff
# reaches, prints each failure, closes with `failed suites: <labels>` and exits
# non-zero if any failed; it hands the suites its base as `TESTS_CHANGED_BASE`.
# `--list` prints the selected labels; `--list --files <listfile>` prints what a
# change to those paths would run.
# A suite with a line `# all.sh: serial (<why>)` in its first twenty lines cannot
# share the box (a fixed port, a shared global path): it runs alone after the
# concurrent ones.
# Env: `TESTS_JOBS` (suites at once), `TESTS_CPU_BUDGET`, `TESTS_RUN_DIR` (run
# records; `off` disables), `TESTS_RUN_KEEP`, `TESTS_LOADAVG` (a file read in
# place of `/proc/loadavg`).
# -f: suite commands are word-split out of the tab-separated list, so keep
# the shell from globbing a path that happens to contain a wildcard.
set -uf
# A caller's leaked GIT_* would point every git call here, and in every suite, at the caller's repo.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
# A live session's BASH_ENV would run in every bash a suite starts, and can start
# Windows processes and write a live record.
unset BASH_ENV
root=$(git rev-parse --show-toplevel) || exit 1
cd "$root" || exit 1
env_names=$(bash "$root/flow/settings-env-names.sh" "$root/flow/claude/settings.json") \
  || { echo "tests/all.sh: cannot read the env block of flow/claude/settings.json; stopping"; exit 1; }
for name in $env_names; do unset "$name"; done

suites() {
  git ls-files -- '*.test.sh' |
    while IFS= read -r f; do printf '%s\tbash %s\n' "$f" "$f"; done
  git ls-files -- '*_test.py' |
    while IFS= read -r f; do printf '%s\tuv run --locked pytest %s\n' "$f" "$f"; done
  git ls-files -- '*.test.mjs' |
    while IFS= read -r f; do printf '%s\tbash tests/lane-node.sh %s\n' "$f" "$f"; done
  git ls-files -- '*Cargo.toml' |
    while IFS= read -r f; do printf '%s\tbash tests/lane-cargo.sh %s -- cargo test --manifest-path %s\n' "$f" "$f" "$f"; done
  # `claude plugin test` fails a plugin with no test: wanted for a mod under
  # flow/mods/, so a plugin elsewhere runs only when it tracks a `*.test.ts`.
  git ls-files -- '*/.claude-plugin/plugin.json' |
    while IFS= read -r f; do
      dir=$(dirname "$(dirname "$f")")
      case "$dir" in
        flow/mods/*) ;;
        *) git ls-files -- "$dir/*.test.ts" "$dir/*.test.tsx" | grep -q . || continue ;;
      esac
      printf '%s\tclaude plugin test %s\n' "$dir" "$dir"
    done
}

# Which suites a `--changed <base>` run keeps, decided by `tests/suite-edges.py
# --select`. Fails closed: a diff git cannot produce is exit 2; an edge finder
# that fails or gives no known verdict runs the full suite; an empty list is a
# verdict, not the absence of one.
# Prints `*` (full), `*prose <list>`, `*wide <list>`, or the kept directories
# and labels, with `-<label>` for a suite its directory does not bring in; the
# reason goes to stderr.
scope_changed() {
  local list err answer labels verdict keep base=()
  list=$(mktemp) && err=$(mktemp) || { echo "tests/all.sh: mktemp failed" >&2; exit 2; }
  if [ -n "$changed_files" ]; then
    tr '\n' '\0' <"$changed_files" >"$list" || { echo "tests/all.sh: cannot read $changed_files" >&2; rm -f "$list" "$err"; exit 2; }
  else
    base=(--base "$changed_base")
    git diff --name-only -z --no-renames "$changed_base...HEAD" >"$list" || {
      echo "tests/all.sh: cannot diff $changed_base...HEAD" >&2; rm -f "$list" "$err"; exit 2; }
  fi
  labels=$(suites | cut -f1 | tr '\n' ' ')
  if ! answer=$(python3 "$(dirname "${BASH_SOURCE[0]}")/suite-edges.py" --select --suites "$labels" "${base[@]}" <"$list" 2>"$err"); then
    echo "full suite: the edge finder gave no answer ($(head -c 200 "$err" | tr '\n' ' '))" >&2
    rm -f "$list" "$err"; echo '*'; return
  fi
  cat "$err" >&2
  rm -f "$list" "$err"
  case "$answer" in
    *$'\n'*) verdict=none keep="" ;;  # more than one line: not a verdict line
    *$'\t'*) verdict=${answer%%$'\t'*}; keep=${answer#*$'\t'} ;;
    *) verdict=none keep="" ;;
  esac
  case "$verdict" in
    full) echo '*' ;;
    dirs) echo "changed suites: $(shown "$keep") + tests" >&2; echo "$keep" ;;
    wide) echo "changed suites: no directory's: the repo-wide checks${keep:+ + $(shown "$keep")}" >&2; echo "*wide $keep" ;;
    prose) echo "changed suites: Markdown, and nothing in a directory with suites: the prose checks${keep:+ + $(shown "$keep")}" >&2; echo "*prose $keep" ;;
    *) echo "full suite: the edge finder gave no verdict (got: $(head -c 200 <<<"$answer" | tr '\n' ' '))" >&2; echo '*' ;;
  esac
}

shown() { # <dirs and labels>: the directories, then how many single suites
  awk '{ for (i = 1; i <= NF; i++) if ($i ~ "^-") held++; else if ($i ~ "/") n++; else d = d (d ? " " : "") $i
         if (n) d = d (d ? " + " : "") n " suite" (n > 1 ? "s" : "") " elsewhere"
         if (held) d = d " - " held " slow"
         print d ? d : "none" }' <<<"$1"
}

# Keeps suites under those dirs, of those labels, under tests/, at the root, or
# marked repo-wide, and drops each `-<label>`.
filter_kept() { # <dirs and labels> <repo-wide labels>
  awk -F'\t' -v dirs=" $1 tests " -v wide=" $2 " 'index(dirs, " -" $1 " ") { next }
    { n = split($1, p, "/"); if (n == 1 || index(dirs, " " p[1] " ") || index(dirs wide, " " $1 " ")) print }'
}

# A suite marks itself with `# all.sh: <word> (<why>)` in its first twenty
# lines: `repo-wide` (it reads the whole tree, which no edge can pin, so every
# `--changed` run keeps it) or `prose-check` (it reads the tree's Markdown).
marked_labels() {
  local label
  while IFS=$'\t' read -r label _; do
    [ -f "$label" ] && head -n 20 "$label" | grep -q "^# all\\.sh: $1" && printf '%s ' "$label"
  done < <(suites)
  return 0
}

filter_labels() { # <labels>: keeps those suites alone
  awk -F'\t' -v kept=" $1 " 'index(kept, " " $1 " ")'
}

list_only=0 changed_base="" changed_files=""
while [ $# -gt 0 ]; do
  case "$1" in
    --list) list_only=1; shift ;;
    --changed) [ $# -ge 2 ] || { echo "usage: tests/all.sh [--list] [--changed <base> | --files <listfile>]" >&2; exit 2; }
               changed_base=$2; shift 2 ;;
    --files) [ $# -ge 2 ] && [ "$list_only" = 1 ] || { echo "usage: tests/all.sh --list --files <listfile> (what a change to those paths would run)" >&2; exit 2; }
             # changed_base only says "this is a narrowed selection" from here on; scope_changed reads the list file
             changed_files=$2; changed_base="files"; shift 2 ;;
    *) echo "usage: tests/all.sh [--list] [--changed <base> | --files <listfile>]" >&2; exit 2 ;;
  esac
done

selected() {
  if [ -z "$changed_base" ]; then suites; return; fi
  local keep
  keep=$(scope_changed) || exit $?
  case "$keep" in
    '*') suites ;;
    "*prose "*|"*wide "*)
      # Only the marked suites and those that reach the changed file run. No suite
      # carrying the mark runs the full suite, never a green that checked nothing.
      local marker=repo-wide marked
      [[ $keep = "*prose "* ]] && marker=prose-check
      marked=$(marked_labels "$marker")
      if [ -z "$marked" ]; then echo "full suite: no suite is marked '# all.sh: $marker'" >&2; suites
      else suites | filter_labels "${keep#* } $marked $(marked_labels repo-wide)"; fi ;;
    *) suites | filter_kept "$keep" "$(marked_labels repo-wide)" ;;
  esac
}

if [ "$list_only" = 1 ]; then selected | cut -f1; exit "${PIPESTATUS[0]}"; fi

tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
# Run records, one JSON object per run in `$TESTS_RUN_DIR/runs.jsonl`, the last
# `TESTS_RUN_KEEP` (default 50) kept. Fields: id "<pid>-<epoch>"; mode "full" |
# "narrowed"; selected (suites selected); load1 (1-minute load at the start, null
# when unreadable); wall_total (seconds); status "pass" | "fail" | "incomplete";
# suites [{label, verdict "pass"|"fail", wall, cpu}], wall and cpu null when
# unmeasured. A run killed part-way stays `incomplete`; a damaged line is skipped.
# The writer is inline because a gate fixture copies this file alone.
# `begin_record` appends an `incomplete` record and `finish_run` rewrites it from
# the EXIT trap, so a kill leaves `incomplete`. The default directory needs
# `flow/install.sh` under the repo root, so a fixture repo never writes to the real
# cache.
elapsed() { awk -v a="$1" -v b="$EPOCHREALTIME" 'BEGIN { printf "%.1f", b - a }'; }
run_dir=${TESTS_RUN_DIR:-}
if [ -z "$run_dir" ]; then
  if [ -f "$root/flow/install.sh" ]; then run_dir=$HOME/.cache/test-runs; else run_dir=off; fi
fi
run_keep=${TESTS_RUN_KEEP:-50}
case $run_keep in ''|*[!0-9]*|0) echo "tests/all.sh: TESTS_RUN_KEEP must be a positive integer, got '$run_keep'" >&2; exit 2 ;; esac
run_id="$$-$(date +%s)"
# `-` when the load cannot be read: the time budget treats that as unreadable, never as a quiet box.
load1() { local l; l=$(cut -d' ' -f1 "${TESTS_LOADAVG:-/proc/loadavg}" 2>/dev/null); echo "${l:--}"; }
run_start=$EPOCHREALTIME
load_start=$(load1)
outcome=fail   # until the run reaches its dispatch; every gate exit before that is a failure
record_started=0 selected_count=0
export TESTS_RUN_DIR="$tmp/nested-runs"  # suites this run starts never write to the real cache
: >"$tmp/results.tsv"
record_result() { # <label> <pass|fail>: wall and cpu of the suite at $idx, `-` when unmeasured
  local wall=- cpu=-
  [ -s "$tmp/$idx.wall" ] && wall=$(cat "$tmp/$idx.wall")
  [ -s "$tmp/$idx.cpu" ] && cpu=$(cat "$tmp/$idx.cpu")
  printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$wall" "$cpu" >>"$tmp/results.tsv"
}
run_writer=$(cat <<'PY'
import fcntl, json, os, sys
mode, d, keep, rid, status, tsv, selected, narrowed, load1, wall = sys.argv[1:11]
os.makedirs(d, exist_ok=True)
path = os.path.join(d, "runs.jsonl")
num = lambda x: None if x == "-" else float(x)
suites = []
for line in open(tsv):
    label, verdict, w, c = line.rstrip("\n").split("\t")
    suites.append({"label": label, "verdict": verdict, "wall": num(w), "cpu": num(c)})
rec = {"id": rid, "mode": "narrowed" if narrowed == "1" else "full", "selected": int(selected),
       "load1": num(load1), "wall_total": float(wall), "status": status, "suites": suites}
def rows_of(f):
    rows = []
    for line in f:
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass  # a damaged line is dropped, never a reason to stop recording
    return rows
with open(path + ".lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        rows = rows_of(open(path))
    except FileNotFoundError:
        rows = []
    for i, r in enumerate(rows):
        if r.get("id") == rid:
            rows[i] = rec
            break
    else:
        rows.append(rec)
    with open(path + ".tmp", "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows[-int(keep):])
    os.replace(path + ".tmp", path)
PY
)
write_record() {
  [ "$run_dir" = off ] && return 0
  python3 -c "$run_writer" x "$run_dir" "$run_keep" "$run_id" "$1" "$tmp/results.tsv" "$selected_count" \
    "$([ -n "$changed_base" ] && echo 1 || echo 0)" "$(load1)" "$(elapsed "$run_start")" \
    || echo "tests/all.sh: could not write the run record under $run_dir" >&2
}
begin_record() { record_started=1; write_record incomplete; }
finish_run() { [ "$record_started" = 1 ] && write_record "$outcome"; return 0; }
# Printed before the verdict line: callers read a run's last line.
print_wall() {
  if [ -s "$tmp/results.tsv" ]; then
    echo "wall seconds per suite, slowest first:"
    sort -t$'\t' -k3,3 -rn "$tmp/results.tsv" | awk -F'\t' '{ printf "  %8s wall  %s (%ss cpu)\n", ($3 == "-" ? "?" : sprintf("%.1fs", $3)), $1, $4 }'
  fi
  echo "total wall: $(elapsed "$run_start")s"
}
trap 'finish_run; rm -rf "$tmp"' EXIT
selection=$(selected 2>"$tmp/scope") || { cat "$tmp/scope" >&2; begin_record; exit 2; }
selected_count=$(printf '%s\n' "$selection" | grep -c .)
begin_record
[ -s "$tmp/scope" ] && cat "$tmp/scope"
# The always-on word count is reported, never gated: it counts files outside
# this repo, so an overrun can arrive with no commit here.
if [ -f "$root/tests/check-always-on.py" ]; then
  python3 "$root/tests/check-always-on.py" --root "$root" --summary 2>&1 || echo "always-on: not counted (the checker failed to run)"
fi
need_tool() {
  if printf '%s\n' "$selection" | cut -f2 | grep -q "$2" && ! command -v "$1" >/dev/null 2>&1; then
    echo "tests/all.sh: $1 is not on PATH, and $3 needs it" >&2
    exit 1
  fi
}
need_tool cargo '^bash tests/lane-cargo.sh .* -- cargo test ' "a tracked Cargo.toml"

if printf '%s\n' "$selection" | cut -f2 | grep -q '^uv run ' && ! command -v uv >/dev/null 2>&1; then
  echo "tests/all.sh: uv is not on PATH, and a *_test.py suite runs under it (install uv or put it on PATH, then rerun)" >&2
  exit 1
fi

# Every `*_test.py` is a pytest suite: an import of `unittest` fails the run.
# pytest would collect and pass a unittest suite, so nothing else keeps the old
# idiom out. Every tracked suite is parsed, not the `--changed` selection, and a
# file that cannot be read stops the run (exit 2): unread is not clean.
unittest_imports=$(python3 - 2>"$tmp/unittest" <<'PY'
import ast, subprocess, sys

def is_unittest(name):
    return name == "unittest" or name.startswith("unittest.")

def lines(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(is_unittest(a.name) for a in node.names):
                yield node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module and is_unittest(node.module):
                yield node.lineno
        elif isinstance(node, ast.Call) and node.args:
            f, arg = node.func, node.args[0]
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if (name in ("import_module", "__import__") and isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str) and is_unittest(arg.value)):
                yield node.lineno

try:
    listed = subprocess.run(["git", "ls-files", "-z", "--", "*_test.py"],
                            capture_output=True, check=True).stdout.decode()
except (OSError, subprocess.CalledProcessError) as exc:
    print(f"git ls-files failed: {exc}", file=sys.stderr)
    sys.exit(2)
found = False
for path in filter(None, listed.split("\0")):
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        print(f"could not read {path}: {exc}", file=sys.stderr)
        sys.exit(2)
    for line in sorted(set(lines(tree))):
        print(f"{path}:{line}")
        found = True
sys.exit(1 if found else 0)
PY
)
case $? in
  0|1) ;;
  *) echo "tests/all.sh: the unittest import check could not run: $(cat "$tmp/unittest")" >&2; exit 2 ;;
esac
if [ -n "$unittest_imports" ]; then
  while IFS= read -r hit; do
    f=${hit%:*}
    echo "FAIL $f"
    echo "tests/all.sh: $f imports unittest (line ${hit##*:}); write it as a pytest suite"
  done <<<"$unittest_imports"
  exit 1
fi

need_tool claude '^claude plugin test ' "a tracked mod"

# Exit status alone is not a verdict: a suite can print real findings and exit 0
# (defect class 1, `docs/agents/defect-classes.md`).
#
# Three words, anchored to the start of a line: the loose set (`not found`,
# `missing`, `does not exist`) matched 14 suites that were green at the time of
# writing, the anchored set none.
#
# The anchor is also the escape hatch: a suite that must reprint a child's
# `FAIL` line while passing indents it. `print_failure` indents a failing
# suite's output by two more spaces, and `drain/main_red.py` reads that one
# level as the suite's own cases.
#
# Known limit: Python's `logging.error()` writes `ERROR:root:<msg>` at column 0
# and `2>&1` folds stderr in, so a green suite that exercises a logging path
# fails here. `logging_remedy` below prints the ways out.
failure_signature='^(FAIL|Traceback|ERROR)'

# A failing suite's output is indented so that only the label opens a `FAIL`
# line (`implement/seam_listing.py` reads those as the failed suites).
# `report_failure` ends the run; `print_failure` alone lets a narrowed run go on.
print_failure() {
  local label=$1 output=$2 note line
  shift 2
  outcome=fail
  record_result "$label" fail
  echo "FAIL $label"
  for note in "$@"; do
    [ -n "$note" ] && printf '%s\n' "$note"
  done
  # Builtins only, since a suite can fail on a bare PATH. A loop, since `${//}`
  # is quadratic. A pipe, since a here-string needs room in the temp dir.
  while IFS= read -r line; do printf '  %s\n' "$line"; done < <(printf '%s\n' "$output")
}
report_failure() {
  print_wall
  print_failure "$@"
  [ -z "${failed_labels:-}" ] || echo "failed suites: $failed_labels $1"
  exit 1
}

status_note() {
  local status=$1 sig name
  if [ "$status" -gt 128 ]; then
    sig=$((status - 128))
    if name=$(kill -l "$sig" 2>/dev/null) && [ -n "$name" ]; then
      echo "tests/all.sh: exited with status $status, which reads as signal $sig ($name), a kill and not an assertion (a suite can also exit with this number itself)"
      return
    fi
  fi
  echo "tests/all.sh: exited with status $status"
}

# Printed only for a line shaped like a logging record (`LEVEL:logger:`): on a
# genuine `FAIL` this advice would point away from a real failure.
logging_remedy() {
  printf '%s\n' "$1" | grep -qE '^[A-Z]+:[A-Za-z0-9_.]*:' || return 0
  printf '%s\n' \
    "  That line looks like a logging record rather than this suite's own verdict." \
    "  If the suite is meant to exercise a logging path, either assert on the log" \
    "  in the test (unittest assertLogs, pytest caplog) so it never reaches stderr," \
    "  or give the logger a format that does not start the line at column 0."
}

# A suite that writes a fixture identity into the real checkout's config leaves
# every later commit authored by it. Snapshot the two keys and fail the suite
# after which they differ; an unset key reads as a marker, so an unset counts as
# a change. The config is shared by every worktree, so a concurrent legitimate
# change looks the same and the message names both causes.
identity_snapshot() {
  local key
  for key in user.email user.name; do
    printf '%s=%s\n' "$key" "$(git config --local --get "$key" 2>/dev/null || echo '<unset>')"
  done
}
identity_before=$(identity_snapshot)

# Suites run `jobs` at a time and are reported in discovery order. In the full
# seam a failure stops new suites but lets those in flight finish: an orphan
# would keep writing into a directory this script is about to remove. A narrowed
# run starts every suite, but an identity leak still ends it at once. Suites
# overlap, so one that finishes after an identity leak is flagged with the leaker.
# In a linked worktree (a worker's run, or one made at the merge) an nproc-wide
# run is a parallel job nobody declared, so the default caps at `linked_cap`;
# the primary checkout and the nightly backstop (which sets `TESTS_JOBS`) keep nproc.
linked_cap=4
in_linked_worktree() { # fails closed: a probe that cannot answer counts as linked
  local gitdir common
  gitdir=$(git rev-parse --path-format=absolute --git-dir 2>/dev/null) || return 0
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 0
  [ -n "$gitdir" ] && [ -n "$common" ] && [ "$gitdir" != "$common" ]
}
jobs=${TESTS_JOBS:-}
if [ -z "$jobs" ]; then
  jobs=$(nproc 2>/dev/null || echo 4)
  if [ "$jobs" -gt "$linked_cap" ] && in_linked_worktree; then
    jobs=$linked_cap
    echo "tests/all.sh: TESTS_JOBS unset in a linked worktree: capped at $linked_cap. Set TESTS_JOBS=<k> yourself and declare the job (implement/SKILL.md § Control) before launching a run." >&2
  fi
fi
case $jobs in ''|*[!0-9]*|0) echo "tests/all.sh: TESTS_JOBS must be a positive integer, got '$jobs'" >&2; exit 2 ;; esac

is_serial() {
  local file=${1%% *}
  [ -f "$file" ] && head -n 20 "$file" | grep -q '^# all\.sh: serial'
}
: >"$tmp/parallel"; : >"$tmp/serial"
while IFS=$'\t' read -r label cmd; do
  [ -n "$label" ] || continue
  if is_serial "$label"; then dest=serial; else dest=parallel; fi
  printf '%s\t%s\n' "$label" "$cmd" >>"$tmp/$dest"
done <<<"$selection"
cat "$tmp/parallel" "$tmp/serial" >"$tmp/ordered"

# Per-suite CPU budget in seconds: a suite over it is named on its PASS line and
# in the nightly backstop's report, never failed (load on a shared box inflates
# CPU time too). A suite that needs more gets its own line and reason below.
# 25, not 15: pytest suites that cost ~10.5s CPU alone measured 15.1-15.7s in a
# full parallel run on a loaded box (2026-11-04).
default_cpu_budget=25
cpu_budget() {
  case $1 in
    flow/lane/Cargo.toml) echo 150 ;; # compiles the lane crate and runs 140+ process-spawning tests: 74s on a quiet box with a warm target dir, 129-157s at load 38 (sys time from the tests)
    flow/install.test.sh) echo 120 ;; # runs install.sh, which cargo-builds the lane binaries into a scratch HOME; the lane crate rebuilds per scratch repo (89-102s warm at load 38, 110s cold)
    drain/drain*_test.py) echo 40 ;; # git repo, bare origin and stubs per case; per file 0.2-20.7s CPU in a 4-job full run (393 cases)
    *) echo "$default_cpu_budget" ;;
  esac
}
# `TESTS_CPU_BUDGET` can only lower a budget (a test uses it to push a fixture
# suite over); raising one is a visible edit to `cpu_budget`.
effective_cpu_budget() {
  local b; b=$(cpu_budget "$1")
  case ${TESTS_CPU_BUDGET:-} in ''|*[!0-9]*) echo "$b" ;; *) [ "$TESTS_CPU_BUDGET" -lt "$b" ] && echo "$TESTS_CPU_BUDGET" || echo "$b" ;; esac
}

# `times` line 1 is this shell, line 2 its children; both are summed. The builtin
# must run in this shell, so it writes to a file: a pipe or `$(...)` would run it
# in a fresh subshell that reports zero. A subshell starts at zero, so each suite
# runs in one.
cpu_seconds() {
  times >"$1.times"
  awk '{ for (i = 1; i <= NF; i++) { split($i, p, "m"); t += p[1] * 60 + p[2] } } END { printf "%.1f", t }' "$1.times" >"$1"
}

run_suite() {
  local out status after t0=$EPOCHREALTIME
  out=$($2 2>&1 </dev/null); status=$?
  elapsed "$t0" >"$tmp/$1.wall"
  cpu_seconds "$tmp/$1.cpu"
  after=$(identity_snapshot)
  printf '%s' "$out" >"$tmp/$1.out"
  [ "$after" = "$identity_before" ] || printf '%s' "$after" >"$tmp/$1.ident"
  # Stop new suites now, not when the reporter reaches this one; a narrowed run keeps
  # starting them.
  [ "$status" -eq 0 ] || [ -n "$changed_base" ] || touch "$tmp/stop"
  echo "$status" >"$tmp/$1.rc.tmp" && mv "$tmp/$1.rc.tmp" "$tmp/$1.rc"
}

dispatch() {
  local idx=0 label cmd
  while IFS=$'\t' read -r label cmd; do
    while [ "$(jobs -pr | wc -l)" -ge "$jobs" ]; do wait -n; done
    [ -e "$tmp/stop" ] && break
    run_suite "$idx" "$cmd" &
    idx=$((idx + 1))
  done <"$tmp/parallel"
  wait
  while IFS=$'\t' read -r label cmd; do
    [ -e "$tmp/stop" ] && break
    (run_suite "$idx" "$cmd")
    idx=$((idx + 1))
  done <"$tmp/serial"
}

stop_and_wait() { touch "$tmp/stop"; wait "${dispatcher:-}" 2>/dev/null; }

# A suite that narrows itself reads the base here. A full run unsets it, so a
# value inherited from an outer narrowed run never narrows a full one.
if [ -n "$changed_base" ]; then export TESTS_CHANGED_BASE=$changed_base; else unset TESTS_CHANGED_BASE; fi

trap 'stop_and_wait; finish_run; rm -rf "$tmp"' EXIT
trap 'outcome=incomplete; exit 130' INT TERM
outcome=incomplete
dispatch &
dispatcher=$!

count=0 idx=0 failed_labels=""
suite_failed() {
  if [ -n "$changed_base" ]; then
    print_failure "$@"; failed_labels="$failed_labels${failed_labels:+ }$1"
  else
    stop_and_wait; report_failure "$@"
  fi
}
while IFS=$'\t' read -r label cmd; do
  until [ -e "$tmp/$idx.rc" ]; do
    if ! kill -0 "$dispatcher" 2>/dev/null && [ ! -e "$tmp/$idx.rc" ]; then
      report_failure "$label" "" "tests/all.sh: the runner ended before this suite reported a result"
    fi
    sleep 0.05
  done
  out=$(cat "$tmp/$idx.out"); suite_status=$(cat "$tmp/$idx.rc")
  if [ -e "$tmp/$idx.ident" ]; then
    stop_and_wait
    identity_after=$(cat "$tmp/$idx.ident")
    report_failure "$label" "$out" \
      "tests/all.sh: the checkout's git identity changed while this suite ran (a fixture identity written without naming its repo, #1144):" \
      "  before: $(printf '%s' "$identity_before" | tr '\n' ' ')" \
      "  after:  $(printf '%s' "$identity_after" | tr '\n' ' ')" \
      "  Suites run concurrently, so any suite that finished after the change is flagged" \
      "  as well: the leaker is the earliest of those, or none of them, because this config is" \
      "  shared by every worktree of the repo and a session in another worktree that changed" \
      "  the identity during this run reads the same way (#1173). Re-run with TESTS_JOBS=1" \
      "  to name the suite."
  fi
  if [ "$suite_status" -eq 0 ]; then
    if hit=$(printf '%s\n' "$out" | grep -m1 -E "$failure_signature"); then
      suite_failed "$label" "$out" \
        "tests/all.sh: exited 0, but its output carries a failure line:" \
        "  $hit" \
        "$(logging_remedy "$hit")"
      idx=$((idx + 1)); continue
    fi
    cpu=$(cat "$tmp/$idx.cpu"); budget=$(effective_cpu_budget "$label"); over=""
    if awk -v c="$cpu" -v b="$budget" 'BEGIN { exit !(c > b) }'; then over=", over its ${budget}s budget"; fi
    echo "PASS $label (${cpu}s cpu${over})"
    record_result "$label" pass
    count=$((count + 1))
  else
    suite_failed "$label" "$out" \
      "$(status_note "$suite_status")" \
      "$([ -z "$out" ] && echo "tests/all.sh: the suite printed no output")"
  fi
  idx=$((idx + 1))
done <"$tmp/ordered"
wait "$dispatcher"
if [ -n "$failed_labels" ]; then
  print_wall
  echo "failed suites: $failed_labels"
  exit 1
fi
# The time budget judges a bare full run only (rules: tests/check-time-budget.py).
# A checkout without the checker says NOT JUDGED: a silent skip would read as a
# judged green.
budget_line=""
if [ -n "$changed_base" ]; then
  :
elif [ ! -f "$root/tests/check-time-budget.py" ]; then
  budget_line="NOT JUDGED: this checkout has no tests/check-time-budget.py"
else
  budget_line=$(python3 "$root/tests/check-time-budget.py" --jobs "$jobs" --wall "$(elapsed "$run_start")" \
    --load-start "$load_start" --load-end "$(load1)" 2>&1) || {
    outcome=fail
    print_wall
    echo "tests/all.sh: time budget: $budget_line"
    exit 1
  }
fi
outcome=pass
print_wall
[ -n "$budget_line" ] && echo "time budget: $budget_line"

# A narrowed run says so (defect class 1): `N suites passed` alone reads the
# same as a full green.
narrowed=$(grep -m1 '^changed suites: ' "$tmp/scope" || true)
if [ -n "$narrowed" ]; then
  echo "$count of $(suites | wc -l | tr -d ' ') suites passed (narrowed: ${narrowed#changed suites: })"
else
  echo "$count suites passed"
fi
