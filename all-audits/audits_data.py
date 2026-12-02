"""The audit set: name, gated flag, short-set membership, ground-truth
override paths for the two gated (staleness-cached) audits, and the languages
the audit can judge: names from `auditlib.LANGUAGES`, empty for an audit that
reads any language (#1751: all-audits/SKILL.md § Not applicable). An entry may
also carry `repos`, the repo names (the `name` of the origin's `owner/name`) it
is planned for: anywhere else the driver reports "not applicable" (#2082);
`needs_dir`, a folder the repo root must hold, without which the driver reports
"not applicable" (#2053); and `sweep_scope`, one line the sweep's prompt adds,
naming the part of the skill that never runs in a sweep.
Adding an audit is one entry here — no other file needs to change.
"""

AUDITS = [
    {
        "name": "ponytail-audit",
        "gated": False,
        "short": True,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "test-audit",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "comment-audit",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "thermo-nuclear-code-quality-review",
        "gated": False,
        "short": True,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "improve-codebase-architecture",
        "gated": False,
        "short": True,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "audit-instructions",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "dead-code",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript"],
    },
    {
        "name": "duplication",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "error-handling",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript", "Shell"],
    },
    {
        "name": "docstring-coverage",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python"],
    },
    {
        "name": "domain-drift",
        "gated": True,
        "short": False,
        "ground_truth": ["GLOSSARY.md", "docs/adr/"],
        "languages": [],
    },
    {
        "name": "type-tightness",
        "gated": True,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript", "Shell"],
    },
    {
        "name": "crap-audit",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "mechanism-audit",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "dependencies",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript"],
    },
    {
        "name": "orphan-files",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "performance",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "ci-downloads",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
        "needs_dir": ".github",
    },
    {
        "name": "polish-audit",
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
        "repos": [
            "sudokupad-scripts",
            "penpa-edit",
            "twitch-rules-scroller",
            "sudokumaker-custom-constraints",
        ],
        "sweep_scope": "Run the read-only lenses only. The driven lens is opt-in by name and never runs in a sweep: do not run it.",
    },
]

AUDIT_NAMES = [a["name"] for a in AUDITS]
SHORT_SET = [a["name"] for a in AUDITS if a["short"]]
AUDIT_LANGUAGES = {a["name"]: a["languages"] for a in AUDITS if a["languages"]}
AUDIT_REPOS = {a["name"]: a["repos"] for a in AUDITS if a.get("repos")}
AUDIT_NEEDS_DIR = {a["name"]: a["needs_dir"] for a in AUDITS if a.get("needs_dir")}
SWEEP_SCOPE = {a["name"]: a["sweep_scope"] for a in AUDITS if a.get("sweep_scope")}
GATED = {a["name"]: a["ground_truth"] for a in AUDITS if a["gated"]}
