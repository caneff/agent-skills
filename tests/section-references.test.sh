#!/usr/bin/env bash
# Ensures prose section references remain valid when their target headings move.
# all.sh: prose-check (reads the tree's Markdown: a Markdown-only change in a directory with no suites runs it)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

bash tests/check-section-references.sh

run_fixture() {
  local name fixture
  name=$1
  fixture=$(mktemp -d)
  cp -R "tests/fixtures/section-references/$name/." "$fixture"
  git -C "$fixture" init -q
  git -C "$fixture" add -A
  SECTION_REFERENCES_ROOT="$fixture" bash tests/check-section-references.sh
}

run_fixture text-suffix-valid
run_fixture heading-trailing-punctuation-valid
run_fixture step-locator-valid
run_fixture step-variants-valid
run_fixture step-heading-prose-valid
run_fixture step-forms-valid
run_fixture step-sentence-valid
run_fixture step-colon-name-valid
run_fixture mention-escaped-valid
run_fixture code-span-name-valid
run_fixture step-prefix-exact-valid
run_fixture double-backtick-name-valid
run_fixture step-locator-inline-code-valid
run_fixture multiline-code-span-valid
run_fixture code-span-table-mismatch-valid
run_fixture friction-log-exempt-valid
run_fixture friction-log-target-valid
run_fixture comma-cut-valid
run_fixture comma-step-heading-valid
run_fixture source-comment-valid
run_fixture quoted-pointer-valid
run_fixture source-quoted-name-valid

# Each invalid fixture is rejected for its own reason: a fixture that fails on
# a crash or a setup error would otherwise count as "rejected". Pairs of
# `fixture|message the checker prints for it`.
for pair in \
  'pointer-suffix-invalid|§ Build typo not found in target.md' \
  'renamed-heading-invalid|§ Build not found in target.md' \
  'bare-cross-file-collision|bare § Build follows target.md' \
  'step-heading-name-invalid|§ Step 3 not found in target.md' \
  'step-number-invalid|§ Build steps [3] not all numbered items in target.md' \
  'step-range-invalid|§ Build steps [2, 3, 4] not all numbered items in target.md' \
  'step-colon-invalid|§ Build steps [9] not all numbered items in target.md' \
  'step-descending-invalid|§ Build steps [5, 3] run backwards' \
  'step-emdash-invalid|§ Build steps [2, 3, 4] not all numbered items in target.md' \
  'step-fence-steps-invalid|§ Build steps [1] not all numbered items in target.md' \
  'step-fence-nested-invalid|§ Build steps [1] not all numbered items in target.md' \
  'step-fence-char-invalid|§ Build steps [1] not all numbered items in target.md' \
  'step-fence-length-invalid|§ Build steps [1] not all numbered items in target.md' \
  'step-fence-info-invalid|§ Build steps [1] not all numbered items in target.md' \
  'step-colon-name-invalid|§ Build: deployment steps [3] not all numbered items in target.md' \
  'mention-unescaped-invalid|says in words that silence is not zero not found in source.md' \
  'long-name-step-invalid|steps [2] not all numbered items in source.md' \
  'inline-code-name-invalid|§ Build is cut at inline code' \
  'step-prefix-collision-invalid|§ Merge steps [6] not all numbered items in target.md' \
  'possessive-inline-code-invalid|§ Build'"'"'s is cut at inline code' \
  'conjunction-inline-code-invalid|§ Build and is cut at inline code' \
  'step-duplicate-exact-invalid|§ Merge is ambiguous in target.md: matches Merge, Merge' \
  'step-prefix-ambiguous-invalid|§ Mer is ambiguous in target.md: matches Merge, Mermaid' \
  'multiline-code-span-unterminated-invalid|§ Build is cut at inline code' \
  'comma-stale-invalid|§ Answer not found in target.md' \
  'comma-step-locator-invalid|§ Answer not found in target.md' \
  'comma-prefix-invalid|§ Merge not found in target.md' \
  'friction-log-elsewhere-invalid|§ Build typo not found in notes/target.md' \
  'source-py-comment-invalid|bad.py:2: § Gone not found in target.md' \
  'source-py-docstring-invalid|bad.py:2: § Before the Merge not found in target.md' \
  'source-py-trailing-invalid|bad.py:1: § Gone not found in target.md' \
  'source-sh-invalid|bad.sh:2: § Gone not found in target.md' \
  'source-rs-invalid|bad.rs:2: § Gone not found in target.md' \
  'source-sh-quoted-heredoc-invalid|bad.sh:3: § Gone not found in target.md' \
  'source-of-path-invalid|bad.py:1: § Gone not found in target.md' \
  'source-missing-path-invalid|bad.py:1: § Build names moved.md, which is no tracked Markdown file' \
  'source-step-invalid|bad.py:1: § Before the PR steps [3] not all numbered items in target.md' \
  'source-second-pointer-invalid|bad.py:1: § Gone not found in target.md' \
  'source-of-later-invalid|bad.py:1: § Gone not found in target.md' \
  'source-of-later-unpunctuated-invalid|bad.py:1: § Gone and the end of other not found in target.md' \
  'source-abbreviation-invalid|bad.py:1: § Gone not found in target.md' \
  'source-trailing-continued-invalid|bad.py:1: § Before the PR steps [9] not all numbered items in target.md' \
  'source-unparseable-invalid|bad.py: does not parse' \
  'source-mjs-invalid|bad.mjs:1: § Gone not found in target.md' \
  'source-shebang-invalid|tool:2: § Gone not found in target.md' \
  'quoted-wrapped-invalid|source.md:3: see "TypeScript path" below: no such heading in this file' \
  'quoted-above-invalid|source.md:4: see "Gone" above: no such heading in this file' \
  'quoted-other-file-invalid|source.md:3: see "Python path" below: no such heading in this file' \
  'quoted-later-line-invalid|source.md:4: see "Gone" below: no such heading in this file' \
  'quoted-empty-name-invalid|source.md:3: see "." below: no such heading in this file' \
  'source-quoted-name-invalid|bad.mjs:2: target.md "Gone reach": no such heading or bold lead-in' \
  'source-quoted-comma-invalid|bad.sh:2: target.md "Gone": no such heading or bold lead-in' \
  'source-quoted-code-span-invalid|bad.sh:2: target.md "Gone": no such heading or bold lead-in' \
  'source-quoted-midline-invalid|bad.sh:2: target.md "mid-line bold": no such heading or bold lead-in' \
  'source-quoted-fenced-invalid|bad.sh:2: target.md "Fenced lead": no such heading or bold lead-in' \
  'source-quoted-missing-path-invalid|bad.py:1: "Build" names moved.md, which is no tracked Markdown file' \
  'source-quoted-docstring-end-invalid|bad.py:2: target.md "Gone": no such heading or bold lead-in' \
  'source-quoted-docstring-start-invalid|bad.py:2: target.md "Gone": no such heading or bold lead-in' \
  'source-quoted-docstring-close-invalid|bad.py:2: target.md "Gone": no such heading or bold lead-in' \
  'friction-log-other-file-invalid|§ Build typo not found in docs/agents/target.md'; do
  fixture=${pair%%|*}
  want=${pair#*|}
  if output=$(run_fixture "$fixture" 2>&1); then
    echo "FAIL: checker accepted fixture $fixture"
    exit 1
  fi
  if ! grep -qF -- "$want" <<<"$output"; then
    echo "FAIL: fixture $fixture failed for another reason: $output"
    exit 1
  fi
done

# A backtick before a list item, heading, fence or table row must not pair
# with one after it, and one before a "|" line that is not a table row must;
# otherwise the pointer reads as inside a code span and skips the inline-code
# guard. Each must fail on that guard, not another.
for fixture in code-span-list-boundary-invalid code-span-heading-boundary-invalid \
  code-span-fence-boundary-invalid code-span-table-boundary-invalid \
  code-span-ordered-list-boundary-invalid code-span-pipe-continuation-invalid \
  code-span-list-paragraph-boundary-invalid; do
  if output=$(run_fixture "$fixture" 2>&1); then
    echo "FAIL: checker accepted fixture $fixture"
    exit 1
  fi
  if ! grep -q "is cut at inline code" <<<"$output"; then
    echo "FAIL: fixture $fixture failed for another reason: $output"
    exit 1
  fi
done

echo "ok"
