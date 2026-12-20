"""The tracked files of each repo the section-reference checker must reject, and the message it prints for each."""
# test-only: the section-reference checker suite's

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
