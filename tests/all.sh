#!/usr/bin/env bash
# Runs every test suite in the repo. Discovery rules over git-tracked
# files, no per-file special cases: `*.test.sh` runs under bash, `*_test.py`
# runs as `uv run --locked pytest <file>` (the tools pinned by pyproject.toml
# and uv.lock), `*.test.mjs` runs under `node --test` through
# `tests/lane-node.sh` (jsdom is a pinned dev dependency, #2870), each
# `Cargo.toml` runs `cargo test`, and each mod folder under
# `flow/mods/` runs `claude plugin test <folder>`. The lint gate is one such
# suite, `tests/ruff.test.sh` (#2067), and the shell gate is another,
# `tests/shellcheck.test.sh` (#2068); a narrowed run hands each its base as
# `TESTS_CHANGED_BASE`. One
# line per suite. A bare run (the full seam) exits non-zero on the first
# failure and prints that suite's output; a narrowed run (`--changed`) starts
# every selected suite, prints the output of each one that fails, closes with
# `failed suites: <labels>` and exits non-zero if any did (#1984), so an
# inherited red on `main` no longer hides the suites a change touched. A
# suite is failed on its exit status *or* on a failure
# signature at the start of a line in its output, because exit status alone
# read a suite that reported findings and exited 0 as green (#954; the
# signature set and its reason are below).
# `--list` prints the labels the rules select, without running anything.
# `--changed <base>` narrows the run to the suites under every top-level
# directory the diff `<base>...HEAD` touches plus everything under `tests/` (the
# repo-wide checks), plus the single suites elsewhere that reach a changed file
# by the file-to-file edges `tests/suite-edges.py` finds (a suite that loads or
# reads a file runs when that file changes); see `scope_changed` for when it
# widens to the full suite. A diff that touches no directory with suites runs only
# the repo-wide suites, the suites that reach a changed file and, when it holds
# Markdown (one at the repo root included), the suites marked
# `# all.sh: prose-check`: it does not keep everything under `tests/` (#1955,
# #3244). A file whose changed lines are all comments counts as unchanged, and
# the slowest suites run only for a change in their own folder or on their edges
# (`SLOW` in `tests/suite-edges.py`). `--list --files <listfile>` prints what a change to those
# paths would run, for replaying history. A suite with a line `# all.sh:
# repo-wide (<why>)` in its first twenty lines reads the whole tree and is
# always kept. A narrowed run's last line says so: `N of M suites passed
# (narrowed: ...)`. Suites run concurrently, `TESTS_JOBS` at a time (default
# `nproc`, capped in a linked worktree, #1808), and are
# reported in discovery order. A suite with a comment line
# `# all.sh: serial (<why>)` in its first twenty lines cannot share the box (a
# fixed port, a shared global path): it runs alone after the concurrent ones.
# Each suite's own user+sys CPU time, with every process it started, is
# measured and printed on its PASS line, and one that passes over its budget
# (see `cpu_budget`) says so there: `PASS <label> (<n>s cpu, over its <b>s
# budget)`. An overrun never fails the run (#1606): load on a shared box
# inflates CPU time too, so it was no steadier a verdict than wall-clock time.
# The nightly backstop reports every such line. `TESTS_CPU_BUDGET=<seconds>`
# can only lower every budget (a test uses it to make a fixture suite go
# over); raising one is an edit to `cpu_budget`, a visible diff line.
# Wall seconds (#1958): before the verdict line the run prints each suite's wall
# seconds, slowest first, and a total, and appends one record per run to
# `$TESTS_RUN_DIR/runs.jsonl` (default `~/.cache/test-runs`, `off` disables;
# fields, the reader and the retention: `tests/run_summary.py`). A run killed
# part-way leaves its record `incomplete`. One wall time can fail a run: a bare
# full run's total, judged against `tests/time-budget.json` (#2071), and only
# when the box's 1-minute load is under that file's threshold at the run's
# start and end. The load is read from `/proc/loadavg`, or from the file
# `TESTS_LOADAVG` names (a test pins a quiet or a loaded box with it).
# This is the merge gate (the command AGENTS.md's `## End-to-end seam` names),
# not a push hook — see #633.
# -f: suite commands are word-split out of the tab-separated list, so keep
# the shell from globbing a path that happens to contain a wildcard.
set -uf
# A caller's leaked GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE/GIT_COMMON_DIR/
# GIT_OBJECT_DIRECTORY/GIT_ALTERNATE_OBJECT_DIRECTORIES would redirect every
# git call below (and in every suite it spawns) at that caller's repo instead
# of this one (#620) — scrub before touching git at all.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
# A live session's BASH_ENV (#1625) would run in every bash a suite starts, and
# can start Windows processes and write a live record: a suite must not read it.
unset BASH_ENV
root=$(git rev-parse --show-toplevel) || exit 1
cd "$root" || exit 1
# Variables from the env block of flow/claude/settings.json (#3207): see
# flow/settings-env-names.sh. An unreadable block stops the run.
env_names=$(bash "$root/flow/settings-env-names.sh" "$root/flow/claude/settings.json") \
  || { echo "tests/all.sh: cannot read the env block of flow/claude/settings.json; stopping"; exit 1; }
for name in $env_names; do unset "$name"; done

suites() { # prints "<label>\t<command>" per discovered suite
  git ls-files -- '*.test.sh' |
    while IFS= read -r f; do printf '%s\tbash %s\n' "$f" "$f"; done
  git ls-files -- '*_test.py' |
    while IFS= read -r f; do printf '%s\tuv run --locked pytest %s\n' "$f" "$f"; done
  git ls-files -- '*.test.mjs' |
    while IFS= read -r f; do printf '%s\tbash tests/lane-node.sh %s\n' "$f" "$f"; done
  git ls-files -- '*Cargo.toml' |
    while IFS= read -r f; do printf '%s\tbash tests/lane-cargo.sh %s -- cargo test --manifest-path %s\n' "$f" "$f" "$f"; done
  # Every mod under flow/mods/ (#1368). A plugin elsewhere (`humanizer/`, a
  # skill plugin; `exa-search-hook/`, a mod outside flow/) runs only when it
  # holds a tracked `*.test.ts`, since `claude plugin test` fails a plugin that
  # has none. A mod under flow/mods/ with no test fails the same way, which is
  # the point.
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

# Which suites a `--changed <base>` run keeps. `tests/suite-edges.py --select`
# decides from the changed paths and answers with one line, `full`, `dirs <list>`,
# `prose <list>` or `wide <list>` (its docstring holds the rules and why each widens). This
# function only fails closed around it: a diff git cannot produce is exit 2, and
# an edge finder that fails, prints no verdict line or an unknown verdict word
# has given no answer, so the full suite runs and the reason says so (#1495,
# #1955). An empty list is a verdict (an empty diff keeps only the repo-wide
# checks), never the absence of one. Prints `*` for the full suite,
# `*prose <list>` for the prose checks and `*wide <list>` for the repo-wide ones
# alone (a `*` prefix no directory name can have), else the kept directories and
# suite labels, and `-<label>` for a suite its directory does not bring in, as a
# space-separated word list on stdout; the reason goes to stderr.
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
    *) verdict=none keep="" ;;  # no tab: not a verdict line
  esac
  case "$verdict" in
    full) echo '*' ;;
    dirs) echo "changed suites: $(shown "$keep") + tests" >&2; echo "$keep" ;;
    wide) echo "changed suites: nothing in a directory with suites: the repo-wide checks${keep:+ + $(shown "$keep")}" >&2; echo "*wide $keep" ;;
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

filter_kept() { # <dirs and labels> <repo-wide labels>: keeps suites under those dirs, of those labels, under tests/, at the root, or marked repo-wide, and drops each `-<label>`
  awk -F'\t' -v dirs=" $1 tests " -v wide=" $2 " 'index(dirs, " -" $1 " ") { next }
    { n = split($1, p, "/"); if (n == 1 || index(dirs, " " p[1] " ") || index(dirs wide, " " $1 " ")) print }'
}

# A suite marks itself with a line `# all.sh: <word> (<why>)` in its first
# twenty lines: `repo-wide` (it reads the whole tree rather than one directory,
# which no edge can pin, so every `--changed` run keeps it, #1495) or
# `prose-check` (it reads the tree's Markdown, #1955).
marked_labels() { # <marker word>: the labels whose first twenty lines carry `# all.sh: <word>`
  local label
  while IFS=$'\t' read -r label _; do
    [ -f "$label" ] && head -n 20 "$label" | grep -q "^# all\\.sh: $1" && printf '%s ' "$label"
  done < <(suites)
  return 0
}

# A diff in no directory with suites that holds Markdown runs only the prose
# checks (#1955): the suites marked `prose-check`, the repo-wide ones, and the
# suites that reach the changed file.
filter_labels() { # <labels> <prose labels> <repo-wide labels>
  awk -F'\t' -v kept=" $1 $2 $3 " 'index(kept, " " $1 " ")'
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

selected() { # prints the "<label>\t<command>" lines this run covers
  if [ -z "$changed_base" ]; then suites; return; fi
  local keep
  keep=$(scope_changed) || exit $?
  case "$keep" in
    '*') suites ;;
    "*prose"|"*prose "*)
      local prose_labels
      prose_labels=$(marked_labels prose-check)
      # No suite marked prose-check is no prose checks, never "nothing to run":
      # the repo-wide suites alone would be a green that checked no Markdown.
      if [ -z "$prose_labels" ]; then echo "full suite: no suite is marked '# all.sh: prose-check'" >&2; suites
      else suites | filter_labels "${keep#\*prose}" "$prose_labels" "$(marked_labels repo-wide)"; fi ;;
    "*wide"*)
      local wide_labels
      wide_labels=$(marked_labels repo-wide)
      # Likewise a repo with no repo-wide suite: never 0 suites and a green.
      if [ -z "$wide_labels" ]; then echo "full suite: no suite is marked '# all.sh: repo-wide'" >&2; suites
      else suites | filter_labels "${keep#\*wide}" "" "$wide_labels"; fi ;;
    *) suites | filter_kept "$keep" "$(marked_labels repo-wide)" ;;
  esac
}

# The scope line (what narrowed it, or why it widened) goes to stderr beside the labels on stdout.
if [ "$list_only" = 1 ]; then selected | cut -f1; exit "${PIPESTATUS[0]}"; fi

tmp=$(mktemp -d) || exit 1
# Every exit from here to the run's own trap (below) leaves no temp directory.
trap 'rm -rf "$tmp"' EXIT
# Run records (#1958; the record's fields: tests/run_summary.py). The writer is
# inline because a gate fixture copies this file alone. `begin_record` appends
# an `incomplete` record; `finish_run`, from the EXIT trap, rewrites it by id
# with the final status and the suites reported, so a gate failure before any
# suite ran is a `fail` record and a kill leaves `incomplete`. The default
# directory is used only by a checkout that holds the reader beside this file,
# so a fixture repo that copies this script alone never writes to the real
# cache; an explicit `TESTS_RUN_DIR` is always honoured. A writer that fails
# says so on stderr and never changes the run's verdict.
elapsed() { awk -v a="$1" -v b="$EPOCHREALTIME" 'BEGIN { printf "%.1f", b - a }'; }
run_dir=${TESTS_RUN_DIR:-}
if [ -z "$run_dir" ]; then
  if [ -f "$root/tests/run_summary.py" ]; then run_dir=$HOME/.cache/test-runs; else run_dir=off; fi
fi
run_keep=${TESTS_RUN_KEEP:-50}
case $run_keep in ''|*[!0-9]*|0) echo "tests/all.sh: TESTS_RUN_KEEP must be a positive integer, got '$run_keep'" >&2; exit 2 ;; esac
run_id="$$-$(date +%s)"
# The box's 1-minute load, `-` when it cannot be read; the time budget treats
# `-` as unreadable, never as a quiet box.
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
write_record() { # <status>
  [ "$run_dir" = off ] && return 0
  python3 -c "$run_writer" x "$run_dir" "$run_keep" "$run_id" "$1" "$tmp/results.tsv" "$selected_count" \
    "$([ -n "$changed_base" ] && echo 1 || echo 0)" "$(load1)" "$(elapsed "$run_start")" \
    || echo "tests/all.sh: could not write the run record under $run_dir" >&2
}
begin_record() { record_started=1; write_record incomplete; }
finish_run() { [ "$record_started" = 1 ] && write_record "$outcome"; return 0; }
# Wall seconds per suite, slowest first, and a total. Printed before the verdict
# line, so the last line of a run stays the one callers read.
print_wall() {
  if [ -s "$tmp/results.tsv" ]; then
    echo "wall seconds per suite, slowest first:"
    sort -t$'\t' -k3,3 -rn "$tmp/results.tsv" | awk -F'\t' '{ printf "  %8s wall  %s (%ss cpu)\n", ($3 == "-" ? "?" : sprintf("%.1fs", $3)), $1, $4 }'
  fi
  echo "total wall: $(elapsed "$run_start")s"
}
trap 'finish_run; rm -rf "$tmp"' EXIT
# The selection is read once: its scope line goes to the report and a diff that
# cannot be read (exit 2) stops the run rather than selecting nothing.
selection=$(selected 2>"$tmp/scope") || { cat "$tmp/scope" >&2; begin_record; exit 2; }
selected_count=$(printf '%s\n' "$selection" | grep -c .)
begin_record
[ -s "$tmp/scope" ] && cat "$tmp/scope"
# The always-on word count is a number to read, never a gate (#2016): it counts
# files outside this repo, so an overrun can arrive with no commit here. The
# nightly backstop reports an overrun from this line. A checkout without the
# checker (a fixture repo) prints nothing.
if [ -f "$root/tests/check-always-on.py" ]; then
  python3 "$root/tests/check-always-on.py" --root "$root" --summary 2>&1 || echo "always-on: not counted (the checker failed to run)"
fi
# A missing tool must fail the gate, not silently skip the suites that need it.
need_tool() { # <tool> <pattern of the selected suites' commands> <why>
  if printf '%s\n' "$selection" | cut -f2 | grep -q "$2" && ! command -v "$1" >/dev/null 2>&1; then
    echo "tests/all.sh: $1 is not on PATH, and $3 needs it" >&2
    exit 1
  fi
}
need_tool cargo '^bash tests/lane-cargo.sh .* -- cargo test ' "a tracked Cargo.toml"

# Likewise a missing uv must fail the gate, not fail every pytest suite with a
# bare "command not found".
if printf '%s\n' "$selection" | cut -f2 | grep -q '^uv run ' && ! command -v uv >/dev/null 2>&1; then
  echo "tests/all.sh: uv is not on PATH, and a *_test.py suite runs under it (install uv or put it on PATH, then rerun)" >&2
  exit 1
fi

# Every `*_test.py` is a pytest suite (#1494, ruling 4a): one that imports
# `unittest`, `unittest.mock` included, fails the run, naming the file and the
# line. pytest would collect and pass a unittest suite, so nothing else here
# keeps the old idiom from coming back. The check below parses every tracked
# suite, not the `--changed` selection, so no spelling of the import gets
# past it; it exits 2 when it could not read a file, which stops the run:
# a check that could not read the files has not found them clean. A file from
# which pytest collects no tests needs no check of its own: pytest exits 5,
# and any non-zero exit is a failed suite below.
unittest_imports=$(python3 - 2>"$tmp/unittest" <<'PY'
# Prints `<path>:<line>` per import of unittest or a submodule in a tracked
# `*_test.py`, read as Python so `import os, unittest`, an import inside a
# block, and `importlib.import_module("unittest")` or `__import__` with a
# literal name are caught. Exits 1 when it found any, 2 when `git ls-files`
# failed or a file could not be read or parsed.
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

# A suite that exits 0 while its output opens a line with a failure word is
# defect class 1 (`docs/agents/defect-classes.md`) sitting in the harness whose
# whole job is to answer "is this tree good": `out` was captured and discarded
# on success, so a suite could print real findings, say `ok`, and be counted
# PASS (#954).
#
# Three words, anchored to the start of a line. The loose form is unusable.
# The old shell suite for section references was the worked counter-example: it
# printed `not found` four times as legitimate narration while its own
# mutation check went red by design, so a set containing `not found` would
# have fired on it the day it was written. Running every suite and grepping
# its output for the loose set (`not found`, `missing`, `does not exist`) matched 14 suites that
# were green at the time of writing; the anchored set matched none of them.
# Re-derive rather than trust that count: run each label from `--list` and
# grep its output.
#
# The anchor doubles as the escape hatch, so no opt-out mechanism is needed: a
# suite that must reprint a child's `FAIL` line while passing indents it,
# which is also how a reader tells a quoted failure from this suite's own
# verdict.
#
# Known limit: Python's `logging.error()` writes `ERROR:root:<msg>` at column
# 0, and `2>&1` folds stderr into what is scanned here, so a green `*_test.py`
# suite that exercises a logging path is failed by this scan and cannot reach
# the indent hatch. Testing an error path is ordinary work, so this is a real
# false positive rather than a hypothetical one — recoverable, but not
# discoverable from the failure alone. `logging_remedy` below prints the two
# ways out at the moment the gate rejects such a line, because a reader whose
# green suite just went red is not reading this comment.
failure_signature='^(FAIL|Traceback|ERROR)'

# A failure reports the same way in every branch: the label, an optional note,
# the suite's whole output. `report_failure` ends the run with exit 1; a suite
# failure in a narrowed run uses `print_failure` alone and the run goes on.
print_failure() { # <label> <output> [<note>...]: the failure's report, no exit
  local label=$1 output=$2 note
  shift 2
  outcome=fail
  record_result "$label" fail
  echo "FAIL $label"
  # Skip empty notes: a caller passing a conditional note it decided not to
  # produce would otherwise print a blank line into the failure report.
  for note in "$@"; do
    [ -n "$note" ] && printf '%s\n' "$note"
  done
  printf '%s\n' "$output"
}
report_failure() { # <label> <output> [<note>...]: the run's last word
  print_wall
  print_failure "$@"
  # A narrowed run that ends here still names the suites that failed before it.
  [ -z "${failed_labels:-}" ] || echo "failed suites: $failed_labels $1"
  exit 1
}

# What a non-zero exit status says about the suite (#1524). A shell reports a
# signal death as 128 + the signal number, so a status in that range is said to
# read as a kill. It is an inference: a suite can exit with such a number
# itself, or pass on the status of a child that was killed. A number no signal
# bears (255) is named as a bare status.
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

# The known limit above is recoverable but undiscoverable: both ways out of a
# logging false positive sit in a comment nobody is reading at the moment a
# green suite goes red. Say them where that person is looking instead. Printed
# only when the matched line has the shape of a logging record
# (`LEVEL:logger:`), because on a genuine `FAIL:` catch this advice is noise
# pointing away from a real failure.
logging_remedy() { # <matched line>
  printf '%s\n' "$1" | grep -qE '^[A-Z]+:[A-Za-z0-9_.]*:' || return 0
  printf '%s\n' \
    "  That line looks like a logging record rather than this suite's own verdict." \
    "  If the suite is meant to exercise a logging path, either assert on the log" \
    "  in the test (unittest assertLogs, pytest caplog) so it never reaches stderr," \
    "  or give the logger a format that does not start the line at column 0."
}

# A suite that writes a fixture identity into the real checkout's config
# leaves every later commit authored by it (#1144: `t@example.com` sat in the
# primary checkout's config for two weeks). Snapshot the two keys before any
# suite runs and fail the suite after which they differ. `--local` reads the
# repo's own config, which is where the leak lands; an unset key reads as a
# distinct marker so an unset counts as a change. That config is shared by
# every worktree, and a concurrent legitimate change is indistinguishable from
# a leak here, so the check stays and the message names both causes (#1173).
identity_snapshot() {
  local key
  for key in user.email user.name; do
    printf '%s=%s\n' "$key" "$(git config --local --get "$key" 2>/dev/null || echo '<unset>')"
  done
}
identity_before=$(identity_snapshot)

# Concurrency (#1415): the suites run `jobs` at a time, each writing its output
# and exit status under "$tmp"; this shell reports them in discovery order, so
# the transcript reads the same as a serial run. In the full seam a failure
# stops new suites from starting, lets those in flight finish (an orphaned
# suite would keep writing into a directory this script is about to remove)
# and exits 1; a narrowed run starts every suite and exits 1 at the end
# (#1984), but an identity leak still ends it at once. The
# identity check runs after each suite against the baseline above: suites
# overlap, so one that finishes after a leak is flagged along with the leaker,
# and the failure says so rather than naming a suite that may be innocent.
# A linked worktree is where a worker's run, or a run made at the merge,
# happens (#1808): an nproc-wide run there is a parallel job nobody
# declared, charged at zero while every core runs a suite. With `TESTS_JOBS`
# unset the default caps at `linked_cap` and says what the run then owes; the
# primary checkout and the nightly backstop (which sets `TESTS_JOBS`) keep nproc.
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

is_serial() { # <label>: a suite file with a `# all.sh: serial` comment line in its head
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

# The CPU budget of every suite, in seconds (#1415): a suite that costs more is
# named on its PASS line and in the nightly backstop's report, so a suite that
# re-runs the whole repo inside itself (the old tests/all.test.sh was 251 of the
# suite's 494 serial seconds) is seen and not a quiet tax on every merge. It is
# a figure to read, not a gate (#1606). A suite that needs more is named below
# with its own budget and a one-line reason; adding a line is the visible diff.
# 25, not 15: pytest suites that cost ~10.5s CPU alone measured 15.1-15.7s in a
# full parallel run (backstop_test, fix_check_test, retire_landing_test (since removed, #1649) failed
# the 15s line on a loaded box, 2026-11-04, #1615). Still far under a suite that
# re-runs the repo.
default_cpu_budget=25
cpu_budget() { # <label>: prints the suite's budget in seconds
  case $1 in
    flow/lane/Cargo.toml) echo 150 ;; # compiles the lane crate and runs 140+ process-spawning tests (74s on a quiet box with a warm target dir; 129-157s at load 38, #1950, which is sys time from the tests, so it stays 150: an overrun is only a warning, #1606)
    flow/install.test.sh) echo 120 ;; # runs install.sh, which cargo-builds the lane binaries into a scratch HOME; the dependencies sit in the shared target dir (#1950), the lane crate itself still rebuilds per scratch repo (measured 89-102s warm at load 38, 110s cold)
    drain/drain*_test.py) echo 40 ;; # git repo, bare origin and stubs per case; per file 0.2-20.7s CPU, 0.2-26s wall in a 4-job full run (393 cases, #2484)
    *) echo "$default_cpu_budget" ;;
  esac
}
# The budget actually applied: the named one, lowered (never raised) by the
# environment's `TESTS_CPU_BUDGET`.
effective_cpu_budget() {
  local b; b=$(cpu_budget "$1")
  case ${TESTS_CPU_BUDGET:-} in ''|*[!0-9]*) echo "$b" ;; *) [ "$TESTS_CPU_BUDGET" -lt "$b" ] && echo "$TESTS_CPU_BUDGET" || echo "$b" ;; esac
}

# User+sys seconds of this subshell and everything it waited for, from the
# `times` builtin: line 1 is the shell itself, line 2 its children, descendants
# included, and both are summed. The builtin must run in this shell itself, so
# it writes to a file (a pipe or `$(...)` would run it in a fresh subshell that
# reports zero). A subshell starts at zero, so each suite runs in one
# (backgrounded, or parenthesised).
cpu_seconds() { # <file>
  times >"$1.times"
  awk '{ for (i = 1; i <= NF; i++) { split($i, p, "m"); t += p[1] * 60 + p[2] } } END { printf "%.1f", t }' "$1.times" >"$1"
}

run_suite() { # <index> <command>
  local out status after t0=$EPOCHREALTIME
  out=$($2 2>&1 </dev/null); status=$?
  elapsed "$t0" >"$tmp/$1.wall"
  cpu_seconds "$tmp/$1.cpu"
  after=$(identity_snapshot)
  printf '%s' "$out" >"$tmp/$1.out"
  [ "$after" = "$identity_before" ] || printf '%s' "$after" >"$tmp/$1.ident"
  # A failed suite stops new ones from starting at once, not when the reporter
  # reaches it in discovery order.
  # A narrowed run keeps starting suites (#1984).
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

# A suite that narrows itself reads the run's base here (#2067: the lint gate,
# tests/ruff.test.sh, lints only the changed files). A full run unsets it, so a
# value inherited from an outer narrowed run never narrows a full one.
if [ -n "$changed_base" ]; then export TESTS_CHANGED_BASE=$changed_base; else unset TESTS_CHANGED_BASE; fi

trap 'stop_and_wait; finish_run; rm -rf "$tmp"' EXIT
trap 'outcome=incomplete; exit 130' INT TERM
outcome=incomplete
dispatch &
dispatcher=$!

count=0 idx=0 failed_labels=""
# A suite failure in a narrowed run is reported and the loop goes on; any other
# failure (identity leak, a vanished runner) still ends the run.
suite_failed() { # <label> <output> [<note>...]
  if [ -n "$changed_base" ]; then
    print_failure "$@"; failed_labels="$failed_labels${failed_labels:+ }$1"
  else
    stop_and_wait; report_failure "$@"
  fi
}
while IFS=$'\t' read -r label cmd; do
  until [ -e "$tmp/$idx.rc" ]; do
    # A dispatcher that is gone with no result for this suite never ran it:
    # that is a failure, not a pass nobody has seen (defect class 1).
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
    # The exit status is the one fact a silent failure leaves (#1524), so it
    # is always named, and an empty output says so.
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
# The time budget (#2071): a bare full run is judged against
# tests/time-budget.json at the run's own job count, measured wall time and the
# box's load at its start and end. A narrowed run is never judged. A run at
# another job count, or on a box loaded at or over the file's threshold,
# prints the check's NOT JUDGED line and keeps its verdict; an over-budget run,
# or a check that could not read its inputs (the load included), fails the run. A checkout without the checker (a
# fixture repo copying this script alone) is not judged, and its line says so:
# a silent skip would read as a judged green (defect class 1).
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
