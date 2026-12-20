"""`tests/check-section-references.py` over the tree and over one small git repo per case.

# all.sh: prose-check (reads the tree's Markdown: a Markdown-only change in a directory with no suites runs it)

Each case below is the tracked files of a throwaway repo (`tmp_path`), checked with
`SECTION_REFERENCES_ROOT` pointing at it. A valid case is accepted; an invalid one is rejected
for its own reason: the checker's message for it is asserted, so a case that fails on a crash
or a setup error does not count as "rejected".
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tests" / "check-section-references.py"


def run_checker(files, tmp_path):
    """(exit status, output) of the checker over a repo holding `files` ({path: text})."""
    repo = tmp_path / "repo"
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    done = subprocess.run(
        [sys.executable, str(CHECKER)],
        cwd=ROOT,
        env={**os.environ, "SECTION_REFERENCES_ROOT": str(repo)},
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stdout + done.stderr


def test_the_real_tree_has_no_dangling_section_reference():
    done = subprocess.run(
        [sys.executable, str(CHECKER)], cwd=ROOT, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout + done.stderr


VALID = {
    "text-suffix-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build.\n",
        "target.md": "# Build procedure\n",
    },
    "heading-trailing-punctuation-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build.\n",
        "target.md": "# Build:\n",
    },
    "step-locator-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 3 later writes its own files, which is prose.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n3. Test.\n",
    },
    "step-variants-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build steps 3-5 then prose.\n\nSee `target.md` § Build STEP 2 then prose.\n\nSee `target.md` § Build step three then prose.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n3. Test.\n4. Ship.\n5. Log.\n",
    },
    "step-heading-prose-valid": {
        "source.md": "# Source\n\nSee `target.md` § Step 3 and then some prose.\n",
        "target.md": "# Target\n\n## Step 3: Plan the notebook\n",
    },
    "step-forms-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build: steps 1—3 then prose.\n\nSee `target.md` § Build step 3, prose.\n",
        "target.md": "# Build\n\n```bash\n# not a heading\n```\n\n1) Read.\n2) Write.\n\n### Step 3: Test\n",
    },
    "step-sentence-valid": {
        "source.md": "# Source\n\nSee `target.md` § Alpha. Then step 2 matters.\n",
        "target.md": "# Alpha\n\nBody.\n",
    },
    "step-colon-name-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build: deployment step 2 then prose.\n",
        "target.md": "# Build: deployment\n\n1. Read.\n2. Write.\n",
    },
    "mention-escaped-valid": {
        "source.md": "# Notes\n\nThe skill's \\§ Liveness says in words that silence is not zero.\n\n## Build\n",
    },
    "code-span-name-valid": {
        "source.md": "# Notes\n\nSee `§ Build` for the recipe and more words after it.\n\n## Build\n",
    },
    "step-prefix-exact-valid": {
        "source.md": "# Source\n\nSee `target.md` § Merge step 6 then prose.\n",
        "target.md": "# Merge\n\n6. Six.\n\n# Merge notes\n\n9. Nine.\n",
    },
    "double-backtick-name-valid": {
        "source.md": "# Notes\n\nSee ``§ Build`` for the recipe and more words after it.\n\n## Build\n",
    },
    "step-locator-inline-code-valid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 3's notes go here `example`.\n",
        "target.md": "# Build\n\n1. One.\n2. Two.\n3. Three.\n",
    },
    "multiline-code-span-valid": {
        "source.md": "# Notes\n\nSee the `recipe\n§ Build` for more words after it.\n\nSee the ``recipe\n§ Build`` for more words after it.\n\n- See the `recipe\n  § Build` for more words after it.\n\nPipe it (`ps -eo comm=\n| § Build` counts).\n\nReleased in `v\n2. § Build` later.\n\n```text\nSee § Build `release` step.\n```\n\n## Build\n",
    },
    "code-span-table-mismatch-valid": {
        "source.md": "# Notes\n\nSplit it on `left | middle | right\n--- | --- |\n§ Build `release` step` then join.\n\n## Build\n\n## Build `release`\n",
    },
    "friction-log-exempt-valid": {
        "docs/agents/friction-log.md": "# Friction log\n\nSee `target.md` § Build typo.\n",
        "docs/agents/target.md": "# Build\n",
    },
    "friction-log-target-valid": {
        "docs/agents/friction-log.md": "# Friction log\n\n## Entries\n",
        "docs/agents/notes.md": "# Notes\n\nSee `docs/agents/friction-log.md` § Entries.\n",
    },
    "comma-cut-valid": {
        "source.md": "# Source\n\nSee `target.md` § Answer, then merge, then cleanup.\n\nSee `target.md` § Merge, which says why.\n",
        "target.md": "# Answer, then merge, then cleanup\n\n# Merge\n\n# Merge notes\n",
    },
    "comma-step-heading-valid": {
        "source.md": "# Source\n\nSee `target.md` § Step 3, then prose.\n",
        "target.md": "# Step 3: Plan\n",
    },
    "source-comment-valid": {
        "ok.py": '"""Module docstring naming `target.md` § Before the\nPR step 2, wrapped."""\n\n# The rule is target.md § Build. A bare § Gone names no file.\nPROMPT = "read target.md § Gone"\n\n\ndef f():\n    """Run § Build of target.md."""\n    x = 1  # trailing: target.md § Build\n\n\n# Read https://example.com/x/README.md § Gone for more.\n\n\n# The § Gone rule, unlike the top of target.md, is private.\n',
        "ok.rs": '//! The crate follows `target.md` § Build.\nconst P: &str = "target.md § Gone";\n',
        "ok.sh": '#!/usr/bin/env bash\n# See target.md § Before the\n# PR, then stop.\necho "target.md § Gone"\n',
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "quoted-pointer-valid": {
        "source.md": '# Source\n\nSee "TypeScript path" below, and see the "Python path" section\nabove. A prefix is enough: see "Output" below.\n\n> Quoted prose wraps too: see "TypeScript\n> path" below.\n\nA label is not a pointer: deltas marked "for a PR" below.\nWritten as code it is not one either: `see "Gone" below`.\n\n```\nsee "Gone" below\n```\n\n## Python path\n\n## TypeScript path\n\n## Output widget\n\n> The first quoted paragraph ends: see "Gone"\n>\n> below the fold starts the next one.\n',
    },
    "source-quoted-name-valid": {
        "ok.py": '"""Rules: target.md "Build" and `target.md` "Gate mode".\n\nThe list item is target.md, "Name collision", and the rest wraps at target.md\n"A wrapped lead-in"\n"""\n\n\ndef f():\n    """The quote block\'s is target.md "Quoted lead"\n    """\n    # A string is data: the pointer below is not in a comment.\n    return \'target.md "Gone"\', "target.md", "Gone"\n\n\nclass X: """See target.md § Build"""\n\n\ndef g(): """Reads target.md "Build"."""  # trailing: nothing\n\n\ndef h():\n    r"""Raw, target.md § Build"""\n',
        "ok.sh": '#!/bin/sh\n# See target.md, "Gate\n# mode", for why. See https://example.com/x/y.md "Gone" too.\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
}

# Each invalid case is rejected for its own reason: (case, the message the checker prints).
INVALID_MESSAGES = {
    "pointer-suffix-invalid": "§ Build typo not found in target.md",
    "renamed-heading-invalid": "§ Build not found in target.md",
    "bare-cross-file-collision": "bare § Build follows target.md",
    "step-heading-name-invalid": "§ Step 3 not found in target.md",
    "step-number-invalid": "§ Build steps [3] not all numbered items in target.md",
    "step-range-invalid": "§ Build steps [2, 3, 4] not all numbered items in target.md",
    "step-colon-invalid": "§ Build steps [9] not all numbered items in target.md",
    "step-descending-invalid": "§ Build steps [5, 3] run backwards",
    "step-emdash-invalid": "§ Build steps [2, 3, 4] not all numbered items in target.md",
    "step-fence-steps-invalid": "§ Build steps [1] not all numbered items in target.md",
    "step-fence-nested-invalid": "§ Build steps [1] not all numbered items in target.md",
    "step-fence-char-invalid": "§ Build steps [1] not all numbered items in target.md",
    "step-fence-length-invalid": "§ Build steps [1] not all numbered items in target.md",
    "step-fence-info-invalid": "§ Build steps [1] not all numbered items in target.md",
    "step-colon-name-invalid": "§ Build: deployment steps [3] not all numbered items in target.md",
    "mention-unescaped-invalid": "says in words that silence is not zero not found in source.md",
    "long-name-step-invalid": "steps [2] not all numbered items in source.md",
    "inline-code-name-invalid": "§ Build is cut at inline code",
    "step-prefix-collision-invalid": "§ Merge steps [6] not all numbered items in target.md",
    "possessive-inline-code-invalid": "§ Build's is cut at inline code",
    "conjunction-inline-code-invalid": "§ Build and is cut at inline code",
    "step-duplicate-exact-invalid": "§ Merge is ambiguous in target.md: matches Merge, Merge",
    "step-prefix-ambiguous-invalid": "§ Mer is ambiguous in target.md: matches Merge, Mermaid",
    "multiline-code-span-unterminated-invalid": "§ Build is cut at inline code",
    "comma-stale-invalid": "§ Answer not found in target.md",
    "comma-step-locator-invalid": "§ Answer not found in target.md",
    "comma-prefix-invalid": "§ Merge not found in target.md",
    "friction-log-elsewhere-invalid": "§ Build typo not found in notes/target.md",
    "source-py-comment-invalid": "bad.py:2: § Gone not found in target.md",
    "source-py-docstring-invalid": "bad.py:2: § Before the Merge not found in target.md",
    "source-py-trailing-invalid": "bad.py:1: § Gone not found in target.md",
    "source-sh-invalid": "bad.sh:2: § Gone not found in target.md",
    "source-rs-invalid": "bad.rs:2: § Gone not found in target.md",
    "source-sh-quoted-heredoc-invalid": "bad.sh:3: § Gone not found in target.md",
    "source-of-path-invalid": "bad.py:1: § Gone not found in target.md",
    "source-missing-path-invalid": "bad.py:1: § Build names moved.md, which is no tracked Markdown file",
    "source-step-invalid": "bad.py:1: § Before the PR steps [3] not all numbered items in target.md",
    "source-second-pointer-invalid": "bad.py:1: § Gone not found in target.md",
    "source-of-later-invalid": "bad.py:1: § Gone not found in target.md",
    "source-of-later-unpunctuated-invalid": "bad.py:1: § Gone and the end of other not found in target.md",
    "source-abbreviation-invalid": "bad.py:1: § Gone not found in target.md",
    "source-trailing-continued-invalid": "bad.py:1: § Before the PR steps [9] not all numbered items in target.md",
    "source-unparseable-invalid": "bad.py: does not parse",
    "source-mjs-invalid": "bad.mjs:1: § Gone not found in target.md",
    "source-shebang-invalid": "tool:2: § Gone not found in target.md",
    "quoted-wrapped-invalid": 'source.md:3: see "TypeScript path" below: no such heading in this file',
    "quoted-above-invalid": 'source.md:4: see "Gone" above: no such heading in this file',
    "quoted-other-file-invalid": 'source.md:3: see "Python path" below: no such heading in this file',
    "quoted-later-line-invalid": 'source.md:4: see "Gone" below: no such heading in this file',
    "quoted-empty-name-invalid": 'source.md:3: see "." below: no such heading in this file',
    "source-quoted-name-invalid": 'bad.mjs:2: target.md "Gone reach": no such heading or bold lead-in',
    "source-quoted-comma-invalid": 'bad.sh:2: target.md "Gone": no such heading or bold lead-in',
    "source-quoted-code-span-invalid": 'bad.sh:2: target.md "Gone": no such heading or bold lead-in',
    "source-quoted-midline-invalid": 'bad.sh:2: target.md "mid-line bold": no such heading or bold lead-in',
    "source-quoted-fenced-invalid": 'bad.sh:2: target.md "Fenced lead": no such heading or bold lead-in',
    "source-quoted-missing-path-invalid": 'bad.py:1: "Build" names moved.md, which is no tracked Markdown file',
    "source-quoted-docstring-end-invalid": 'bad.py:2: target.md "Gone": no such heading or bold lead-in',
    "source-quoted-docstring-start-invalid": 'bad.py:2: target.md "Gone": no such heading or bold lead-in',
    "source-quoted-docstring-close-invalid": 'bad.py:2: target.md "Gone": no such heading or bold lead-in',
    "friction-log-other-file-invalid": "§ Build typo not found in docs/agents/target.md",
    "code-span-list-boundary-invalid": "is cut at inline code",
    "code-span-heading-boundary-invalid": "is cut at inline code",
    "code-span-fence-boundary-invalid": "is cut at inline code",
    "code-span-table-boundary-invalid": "is cut at inline code",
    "code-span-ordered-list-boundary-invalid": "is cut at inline code",
    "code-span-pipe-continuation-invalid": "is cut at inline code",
    "code-span-list-paragraph-boundary-invalid": "is cut at inline code",
}

INVALID = {
    "pointer-suffix-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build typo.\n",
        "target.md": "# Build\n",
    },
    "renamed-heading-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build.\n",
        "target.md": "# Compile for test\n",
    },
    "bare-cross-file-collision": {
        "source.md": "# Source\n\n`target.md` describes the build.\nSee § Build.\n\n## Build\n",
        "target.md": "# Target\n\n## Different section\n",
    },
    "step-heading-name-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Step 3 for the plan.\n",
        "target.md": "# Target\n\n## Step 4: Build the notebook\n",
    },
    "step-number-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 3 later writes its own files.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n",
    },
    "step-range-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build steps 2-4 then prose.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n3. Test.\n",
    },
    "step-colon-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build: step 9, rerun because.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n",
    },
    "step-descending-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build steps 5-3 then prose.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n3. Test.\n4. Ship.\n5. Log.\n",
    },
    "step-emdash-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build steps 2—4 then prose.\n",
        "target.md": "# Build\n\n1. Read.\n2. Write.\n3. Test.\n",
    },
    "step-fence-steps-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 1 then prose.\n",
        "target.md": "# Build\n\n```text\n1. Read.\n2. Write.\n```\n",
    },
    "step-fence-nested-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 1 then prose.\n",
        "target.md": "# Build\n\n````text\n~~~\n1. Read.\n````\n",
    },
    "step-fence-char-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 1 then prose.\n",
        "target.md": "# Build\n\n```text\n~~~\n1. Read.\n```\n",
    },
    "step-fence-length-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 1 then prose.\n",
        "target.md": "# Build\n\n````text\n```\n1. Read.\n````\n",
    },
    "step-fence-info-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build step 1 then prose.\n",
        "target.md": "# Build\n\n```text\n```text\n1. Read.\n```\n",
    },
    "step-colon-name-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Build: deployment step 3 then prose.\n",
        "target.md": "# Build: deployment\n\n1. Read.\n2. Write.\n",
    },
    "mention-unescaped-invalid": {
        "source.md": "# Notes\n\nThe skill's § Liveness says in words that silence is not zero.\n\n## Build\n",
    },
    "long-name-step-invalid": {
        "source.md": "# Notes\n\nSee § Build word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word step 2\n\n## Build word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word\n\nNo numbered items here.\n",
    },
    "inline-code-name-invalid": {
        "source.md": "# Notes\n\nSee § Build `release` instructions for the recipe.\n\n## Build `release` instructions\n",
    },
    "step-prefix-collision-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Merge step 6 then prose.\n",
        "target.md": "# Merge\n\n1. Check.\n\n# Merge notes\n\n6. Six.\n",
    },
    "possessive-inline-code-invalid": {
        "source.md": "# Notes\n\nSee § Build's `release` for the recipe.\n\n## Build\n",
    },
    "conjunction-inline-code-invalid": {
        "source.md": "# Notes\n\nSee § Build and `release` for the recipe.\n\n## Build\n",
    },
    "step-duplicate-exact-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Merge step 6 then prose.\n",
        "target.md": "# Merge\n\n1. Check.\n\n# Merge\n\n6. Six.\n",
    },
    "step-prefix-ambiguous-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Mer. Then prose.\n",
        "target.md": "# Merge\n\n1. One.\n\n# Mermaid\n\n1. One.\n",
    },
    "multiline-code-span-unterminated-invalid": {
        "source.md": "# Notes\n\nSee the `recipe\n\n§ Build` for more words after it.\n\n## Build\n",
    },
    "comma-stale-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Answer, then merge, then cleanup.\n",
        "target.md": "# Answer before cleanup\n",
    },
    "comma-step-locator-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Answer, step 2 matters.\n",
        "target.md": "# Answer before cleanup\n\n1. One.\n\n2. Two.\n",
    },
    "comma-prefix-invalid": {
        "source.md": "# Source\n\nSee `target.md` § Merge, which says why.\n",
        "target.md": "# Merge notes\n",
    },
    "friction-log-elsewhere-invalid": {
        "notes/friction-log.md": "# Friction log\n\nSee `target.md` § Build typo.\n",
        "notes/target.md": "# Build\n",
    },
    "source-py-comment-invalid": {
        "bad.py": "# Follows target.md\n# § Gone.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-py-docstring-invalid": {
        "bad.py": 'def f():\n    """Follows `target.md` § Before the\n    Merge."""\n',
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-py-trailing-invalid": {
        "bad.py": "x = 1  # target.md § Gone\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-sh-invalid": {
        "bad.sh": "#!/bin/sh\n# (target.md §\n# Gone).\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-rs-invalid": {
        "bad.rs": "    /// Follows target.md\n    /// § Gone.\n    fn f() {}\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-sh-quoted-heredoc-invalid": {
        "bad.sh": "#!/bin/sh\necho 'sh <<EOF'\n# target.md § Gone.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-of-path-invalid": {
        "bad.py": "# See § Gone of target.md.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-missing-path-invalid": {
        "bad.py": "# See moved.md § Build.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-step-invalid": {
        "bad.py": "# See target.md § Before the PR\n# step 3.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-second-pointer-invalid": {
        "bad.py": "# See target.md § Build and § Gone.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-of-later-invalid": {
        "bad.py": "# See target.md § Gone, unlike the end of other.md.\n",
        "other.md": "# Other\n\n## Gone\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-of-later-unpunctuated-invalid": {
        "bad.py": "# See target.md § Gone and the end of other.md.\n",
        "other.md": "# Other\n\n## Gone\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-abbreviation-invalid": {
        "bad.py": "# See target.md (e.g. `x`) § Gone.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-trailing-continued-invalid": {
        "bad.py": "x = 1  # see target.md § Before the\n# PR step 9.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-unparseable-invalid": {
        "bad.py": "def f(:\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-mjs-invalid": {
        "bad.mjs": "// target.md § Gone.\n",
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
    },
    "source-shebang-invalid": {
        "target.md": "# Target\n\n## Build\n\nText.\n\n## Before the PR\n\n1. One.\n2. Two.\n",
        "tool": "#!/usr/bin/env bash\n# target.md § Gone.\n",
    },
    "quoted-wrapped-invalid": {
        "source.md": '# Source\n\nThe JavaScript half moved out; see "TypeScript path"\nbelow for it.\n',
    },
    "quoted-above-invalid": {
        "source.md": "# Source\n\n- a list item\n- See the “Gone” section, above.\n",
    },
    "quoted-other-file-invalid": {
        "source.md": '# Source\n\nFor that, see "Python path" below.\n',
        "target.md": "# Target\n\n## Python path\n",
    },
    "quoted-later-line-invalid": {
        "source.md": '# Source\n\nThe sweep runs first and the report follows it.\nFor the rest, see "Gone" below.\n',
    },
    "quoted-empty-name-invalid": {
        "source.md": '# Source\n\nFor that, see "." below.\n',
    },
    "source-quoted-name-invalid": {
        "bad.mjs": '// A first line of the block.\n// the rule: target.md "Gone reach";\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-comma-invalid": {
        "bad.sh": '#!/bin/sh\n# target.md, "Gone"\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-code-span-invalid": {
        "bad.sh": '#!/bin/sh\n# `target.md` "Gone"\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-midline-invalid": {
        "bad.sh": '#!/bin/sh\n# target.md "mid-line bold"\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-fenced-invalid": {
        "bad.sh": '#!/bin/sh\n# target.md "Fenced lead"\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-missing-path-invalid": {
        "bad.py": '# moved.md "Build"\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-docstring-end-invalid": {
        "bad.py": 'def f():\n    """Read target.md "Gone"\n    """\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-docstring-start-invalid": {
        "bad.py": 'def f():\n    """Read target.md\n    "Gone" first."""\n',
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "source-quoted-docstring-close-invalid": {
        "bad.py": "def f():\n    '''Read target.md \"Gone\"'''\n",
        "target.md": "# Target\n\n## Build\n\n**Gate mode.** Text.\n\n- **Name collision.** An item's lead-in.\n\n> **Quoted lead.** In a quote.\n\n**A wrapped\nlead-in.** Text.\n\nSome text with **mid-line bold** in it.\n\n```\n\n**Fenced lead.**\n```\n",
    },
    "friction-log-other-file-invalid": {
        "docs/agents/notes.md": "# Notes\n\nSee `target.md` § Build typo.\n",
        "docs/agents/target.md": "# Build\n",
    },
    "code-span-list-boundary-invalid": {
        "source.md": "# Notes\n\n- run `make then\n- § Build `release` step\n\n## Build\n\n## Build `release`\n",
    },
    "code-span-heading-boundary-invalid": {
        "source.md": "# Notes\n\n## Setup `make\nSee § Build `release` step.\n\n## Build\n\n## Build `release`\n",
    },
    "code-span-fence-boundary-invalid": {
        "source.md": "# Notes\n\nRun `make then\n```\nmake release\n```\nSee § Build `release` step.\n\n## Build\n\n## Build `release`\n",
    },
    "code-span-table-boundary-invalid": {
        "source.md": "# Notes\n\n| Step | Where |\n| --- | --- |\n| run `make | first |\n| § Build `release` step | second |\n\n## Build\n\n## Build `release`\n",
    },
    "code-span-ordered-list-boundary-invalid": {
        "source.md": "# Notes\n\n1. run `make then\n2. § Build `release` step\n\n## Build\n\n## Build `release`\n",
    },
    "code-span-pipe-continuation-invalid": {
        "source.md": "# Notes\n\nPipe it (`ps -eo comm=\n| grep` then § Build `release` step).\n\n## Build\n\n## Build `release`\n",
    },
    "code-span-list-paragraph-boundary-invalid": {
        "source.md": "# Notes\n\n1. first\n\n   more `make then\n2. § Build `release` step\n\n## Build\n\n## Build `release`\n",
    },
}


@pytest.mark.parametrize("name", sorted(VALID))
def test_a_valid_case_is_accepted(name, tmp_path):
    status, output = run_checker(VALID[name], tmp_path)
    assert status == 0, output


@pytest.mark.parametrize("name", sorted(INVALID))
def test_an_invalid_case_is_rejected_for_its_own_reason(name, tmp_path):
    status, output = run_checker(INVALID[name], tmp_path)
    assert status != 0, f"checker accepted {name}"
    assert INVALID_MESSAGES[name] in output, output
