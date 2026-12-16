# The include closure: what a change really touches

A **clump** — one worker, one workspace, one PR — is one candidate; nothing
groups candidates (§ Every candidate is its own clump). The hold in
`loop.py dispatch` is built on each candidate's **include closure**: the files
a change to the candidate's target files actually regenerates. Reading it is
`implement-spec/closure.py` — `python3 implement-spec/closure.py [--json]
<repo-root> <n>=<path>[,<path>]...`, or `clumps(root, candidates)` in process.

Not on declared seams. A ticket's `## Seams under test` is prose typed by
whoever filed it, and the shared snippet nobody mentioned is exactly what two
workers collide over. On #781, ticket `#451` ("Line-kind gates cache the
repeats answer in both directions") named each component's `update` and
`validate` and nothing about skyscraper; its diff touched **41 files across
six example families**, including the component and four link artifacts a
second worker had already committed to. The cause was one shared
`#include ../_shared/line-kind.js`. The ticket's author could not reasonably
have listed those files, so no amount of care reading the ticket would have
found them. The cost was a forced rebase on an in-flight branch, a harness
denial, and a worker parked for hours.

## The declaration, in `AGENTS.md`

The repo says what its include lines look like and what regenerates from
them. The resolver follows that declaration rather than hardcoding one
repo's convention.

    ## Include closure

    - **Directive**: `#include <path>`
    - **Paths**: relative to the including file
    - **Generator**: `make examples`

- **The heading** is an ATX heading whose text is exactly `Include closure`,
  any level, any case, optional trailing colon. The section runs to the next
  heading of any level.
- **The keys** may put the colon outside or inside the emphasis:
  `- **Directive**: ...` and `- **Directive:** ...` read the same.
- **Directive** is a *template*, not a regex: everything but `<path>` is
  matched literally, so a repo writes the line its own files contain —
  `#include <path>`, `{% include "<path>" %}`, `<!-- include <path> -->`.
  `<path>` reaches to the next literal the template names, or to whitespace
  when the template ends there.
- **`python imports`** is the one directive that is not a template (#1478): a
  Python import names a module, not a path, so no `<path>` template can match
  it. Written ``- **Directive**: `python imports` ``, it makes the scan read
  each
  tracked `.py` file's syntax tree and take `import a`, `import a.b`,
  `import a as x`, `import a, b` and `from a import x` (absolute only; a
  relative import is out of scope) as edges to `a.py` or `a/__init__.py`, and
  for a dotted name `a/b.py` or `a/b/__init__.py`. A `from a import x` is also
  an edge to `a/x.py` when that file is tracked, since `x` may be a submodule.
  A name that resolves to no tracked file drops out, which is what stdlib and
  third-party modules must do. Imports inside a string or comment are not
  edges, and a `.py` file that does not parse fails the resolve by name rather
  than reading as "imports nothing"; so does a `.py` file that does not read
  as text. `importlib.util.spec_from_file_location`
  loads are not read. A `sys.path.insert(i, X)` or `sys.path.append(X)` in the
  file adds `X`'s directory as a further base (#1981), so `import helper`
  reaches `<dir>/helper.py` after an insert of `<dir>/`. `X` is read
  statically: string constants, `__file__`, names bound once at module level
  (`HERE = ...`), `os.path.dirname/abspath/realpath/normpath/join`, `str`,
  `Path`, `.resolve()`, `.parent`, `.parents[n]` and `/`. Any other form
  adds nothing, and so does an insert that leaves the repo. `os.pardir` reads as `..`.
  In a test file (`*_test.py` or `conftest.py`) each folder of
  `pyproject.toml`'s `[tool.pytest.ini_options]` `pythonpath`, relative to the
  repo root, is a further base too (#2848), since pytest puts it on the path
  with no line in the file. A `pyproject.toml` that does not read fails the
  resolve. A `.py` under a directory named `fixtures` that does
  not parse is skipped, since it may be broken on purpose; one that parses is
  read like any other, and a file that does not parse anywhere else fails the
  resolve.
  **Paths** picks the base: `repo-root` for scripts that
  put the repo root on `sys.path`, the default (the including file's
  directory) otherwise; one **Paths** base, plus each `sys.path` directory the
  file inserts. One hop and never empirical,
  as for every directive.
- **Paths** says what the reference is relative to: `relative to the
  including file` (the default, and what `../_shared/line-kind.js` means) or
  `repo-root`.
- **Generator** is the command that regenerates. It is **reported, never
  run** — see § Never empirically.
- **`None`** is the stated way to say this repo has no include graph at all:
  the word, ending its clause — `None`, `None — nothing here is generated.`
  A sentence that merely *starts* with it, like `None of the docs are
  generated, but examples/ are`, states nothing this grammar can read, and is
  read as silence rather than as "no include graph". Reading it the other way
  clumps every candidate alone and puts two workers in the same files.
- **A fenced region or an indented quotation is quoted, never declared.**
  Anything between ``` or ~~~ fences is an example, closing CommonMark's way;
  this is #890's rule and #890's code, imported rather than reimplemented. A
  fence opens only at CommonMark's own bound — at most three spaces of
  indentation; four spaces or a tab is an indented code block, quotation on
  its own account, not a fence (#999). A doc that shows the
  grammar in a fence, or indented as a code block — this one does, and so
  does `AGENTS.md` — has declared nothing by showing it.

## Three answers, and the run's opening report says which it got

| The repo's `AGENTS.md` | Mode | What a closure is |
|---|---|---|
| declares a directive | `closure` | the candidate's files, plus every file that includes one of them |
| states `None` | `no-include-graph` | the candidate's own files, and nothing else |
| has no such section | `subtree` | not resolvable; the hold reads the named files, and the files under a directory a candidate names |

In `subtree` mode a clump carries **no closure at all** — only the files its
tickets named. Handing a consumer those files under the name `closure` would
hand back the declared seams this whole reader exists to stop trusting.

The opening report carries the announcement line for whichever it got, in
stated words:

- ``clumping: include closure, from AGENTS.md (directive `#include <path>`, generator `make examples`); each candidate is its own clump``
- `clumping: include closure, from AGENTS.md (declared None: this repo has no include graph, so each candidate closes over its own files); each candidate is its own clump`
- `clumping: no closure — AGENTS.md declares no include closure, so the hold reads only the files each candidate names, and the files under a directory a candidate names; each candidate is its own clump`

A stated `None` and silence clump the same way on a repo that really has no
include graph, and they are still two different answers. Silence is a gap
somebody should close; `None` is the truth about that repo. A controller
reading "no closure" has to know which one it is looking at, so the report
never collapses them — the same rule #890 set for a ticket that states no
blockers versus one that says nothing at all.

## Every candidate is its own clump

Spec #1634, ruling 1: nothing runs unrelated tickets side by side any more,
so `closure.py` no longer groups. The `components`, `split` and `MAX_CLUMP`
code and the `--one-each` flag are gone (the flag is refused, exit 2), and a
candidate is a clump in every mode, identical closures included. The
closure stays because `loop.py dispatch` holds a clump sharing a file with a
live workspace or an earlier pick
(`loop.md` § The overlap rule and what it costs), and it reads each
clump's `closure` for that. The invariant is "no two live workspaces share a
file", within what the hold can see: a closure and a workspace's diff. A shared
parent directory is no collision (#1695), so two candidates naming different
files in one directory run at once.

`--json` prints the clumps as one list, in the shape `loop.py
dispatch --candidates` reads, and the announcement on stderr. That way a
redirect into the candidates file leaves the report line on the terminal.

## What the scan reads

One scan of the repo answers for every candidate. In a Markdown file a fenced
or indented block is quotation by definition (#999: an indented block is
CommonMark's own <=3-space fence bound in reverse — 4+ spaces or a tab is a
code block, not a fence), so a doc that *shows* the repo's include
line — this one does — registers no edge, fenced or indented. Everywhere
else every line counts:
a ``` line in source code means nothing in particular, and reading it as a
fence would hide the real directives after it, which is the under-clumping
direction. A file that does not read as text, the directories in `SKIP_DIRS`
(`.git`, `node_modules`, `__pycache__`, `.claude`) and every gitignored file
hold no directives. The scan is `repo_scan.py`; its file list comes from `git
ls-files` (tracked plus untracked-not-ignored, #1178), so `repo_files` needs a
git repository and a `git` on `PATH`: without either, the resolve fails rather
than reading an empty list as an empty closure. Git's exit status decides
that, not its stderr (a config warning is stderr on a good run); the one
stderr line that refuses is git skipping an unreadable directory.

Everything else about the scan **fails closed**, because the direction it
would fail in is under-clumping — a missing edge, and two workers in the same
files. Every file is read whole, with no truncation: a repo's minified bundle
is a single enormous line megabytes long, so any cutoff lands somewhere
arbitrary with respect to content, and a directive past it would read as
absent. A file past the 32 MB memory ceiling, a file that cannot be opened,
and a directory that cannot be listed each **fail the resolve** and name
themselves, rather than dropping quietly out of it. A closure resolved from a
scan that partly failed is a precise-looking answer with a hole in it, and
the hole is where two workers meet.

A candidate's files get one spelling, whatever the ticket wrote: `./a/x.js`,
`a//x.js` and an absolute path inside the repo are all `a/x.js`. Two
spellings of one file collide with nobody, which is the same silent
under-clumping by another route. A path that leaves the repo is refused, not
guessed at.

## One hop

The closure is the target files plus every file that **includes** one of
them. One hop, and the second hop is not taken.

That is a stated cost ceiling, not an approximation of a transitive walk. A
second hop is where the graph flattens into most of the repo and stops
separating any two candidates, which is the same failure as clumping
everything together. A repo whose generator really does cascade states that
by naming the hub file as a target.

Forward edges are not followed either: changing a component that includes a
shared snippet does not regenerate the snippet, and does not reach the
snippet's other includers.

## The no-declaration fallback

With no declaration there is no graph, so the hold reads only the files each
candidate names, and the files under a directory a candidate names. A shared
parent directory is not a collision (#1695): the fallback no longer widens
to it.

## Never empirically

No code path regenerates to find a closure. Touching a candidate's files and
running the declared generator would answer exactly, and it would cost one
regeneration per candidate per wave — the whole queue, re-explored on every
refill. The declaration exists so that one scan of the repo answers for every
candidate at once. `repo_scan.py` does run one subprocess, `git ls-files`, to
list the tracked plus untracked-not-ignored files it scans (`repo_files`); it
never runs the generator. `test_no_code_path_runs_the_declared_generator` in
`closure_test.py` witnesses that: it declares a generator that touches a
marker file, runs `resolve_closure`, `clumps` and the CLI, and asserts the
marker is absent.

## What the overlap check cannot see

An accepted cost of reading closures and diffs: two slices can reach one file
through a path no closure and
no diff names yet, and two candidates naming different root-level files run at
once.
