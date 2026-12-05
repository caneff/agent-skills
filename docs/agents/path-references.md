# Path references

A backticked repo-relative path and a relative Markdown link name files that
must exist. `tests/check-path-references.py` checks every tracked Markdown
file and fails the suite on a reference that resolves to nothing. It is the
sibling of the section-reference check (`docs/agents/section-references.md`)
and reuses its reading of fences and code spans.

## What is checked

- **A backticked path**: a code span with a `/`, no whitespace, and a last
  segment with a file extension (`docs/agents/path-references.md`) or a
  trailing slash (`docs/agents/`). A trailing `:<line>`, `:<a>-<b>` or
  `#<anchor>` is dropped before the lookup. It resolves against the source
  file's directory, then the repo root, to a tracked file or a directory
  holding one.
- **A relative link**: `[text](target)` outside a code span. The `#fragment`
  is dropped; the target resolves against the source file's directory.
- **Rooted only.** A backticked path is read only when its first segment
  names a tracked entry beside the source file or at the root, or a
  top-level entry the history ever held: the first segment of any path a
  commit reachable from `HEAD` added (`git log --diff-filter=A`, about 0.07 s
  a run over 1,800 commits). A path whose first segment names nothing here
  and never did (`logs/`, `base/base.css`) is another repo's, a runtime
  directory or an example, and is not read. A dead file inside a real
  directory (a missing file in a real `docs/`) fails, and so does a path into
  a deleted top-level directory, such as a retired skill's
  `<gone-skill>/SKILL.md`. A shallow clone holds less history, so there a
  path into a directory deleted before its cut-off reads as not rooted.

## What is not checked

Each exclusion has a test in `tests/path-references.test.sh`, paired with a
twin the exclusion does not cover, which fails on the check's message.

- **Paths under `~`** and absolute paths (`/home/...`): they name a machine,
  not the repo. A leading `/` is never read; `~` is no entry here and never
  was, so rooted only drops a `~/` path.
- **Paths in other repos**: write them with the repo's name first
  (`sudokupad-art/docs/x.md`); the first segment then names nothing here,
  now or in the history.
  `owner/name` and `origin/main` have no extension and no trailing slash, so
  they are not read either.
- **Glob patterns** (`*`, `?`, `[`, `{`) and **shell expansions** (`$`).
- **Placeholders in angle brackets** (`<repo>/docs/x.md`).
- **Paths starting `./` or `../`** in a code span: relative to a working
  directory the file does not know, as `/teach`'s workspace paths are. A
  Markdown link starting `./` is still checked, since it is relative to the
  file.
- **A link inside a code span or a fence**: an example, not a link. Links
  with a scheme (`https:`, `mailto:`), a bare `#anchor`, a leading `/` or `~`
  are not read.
- **Dated records as sources**: `docs/research/`, `docs/adr/`,
  `docs/agents/friction-log.md`, `docs/agents/ablations.md` and
  `tests/fixtures/` are never read for references, as they describe files at
  the time and in the repos they were written about. A reference from another
  file into them still resolves.
- **Vendored and generated trees**: only tracked files are known, so an
  untracked or ignored tree (`node_modules/`, a build output) never resolves
  a path and a path into one is read as not rooted. This repo tracks none.

A path that must stay and cannot resolve is written so one of the above
applies: qualify it with its repo, or wrap it in an angle-bracket placeholder.
