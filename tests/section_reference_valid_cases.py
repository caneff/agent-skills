"""The tracked files of each repo the section-reference checker must accept."""
# test-only: the section-reference checker suite's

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
