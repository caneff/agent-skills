"""The audit set: name, gated flag, short-set membership, ground-truth
override paths for the two gated (staleness-cached) audits, and the languages
the audit can judge: names from `auditlib.LANGUAGES`, empty for an audit that
reads any language (#1751: all-audits/SKILL.md § Not applicable).
`kept_buckets` names the buckets of its findings log that its `SKILL.md` keeps
as non-actionable, which no ignore-file `match` line drops (#2213); empty when
every row it logs calls for action or an open decision. An entry may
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
        "kept_buckets": [],
        "gated": False,
        "short": True,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "test-audit",
        "kept_buckets": ["keep"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "comment-audit",
        "kept_buckets": ["keep", "load-bearing"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "thermo-nuclear-code-quality-review",
        "kept_buckets": [],
        "gated": False,
        "short": True,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "improve-codebase-architecture",
        "kept_buckets": [],
        "gated": False,
        "short": True,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "audit-instructions",
        "kept_buckets": ["keep"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "dead-code",
        "kept_buckets": ["dynamic"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript"],
    },
    {
        "name": "duplication",
        "kept_buckets": ["keep"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "error-handling",
        "kept_buckets": ["justified"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript", "Shell"],
    },
    {
        "name": "docstring-coverage",
        "kept_buckets": ["skip"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python"],
    },
    {
        "name": "domain-drift",
        "kept_buckets": [],
        "gated": True,
        "short": False,
        "ground_truth": ["GLOSSARY.md", "docs/adr/"],
        "languages": [],
    },
    {
        "name": "type-tightness",
        "kept_buckets": ["keep"],
        "gated": True,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript", "Shell"],
    },
    {
        "name": "crap-audit",
        "kept_buckets": [],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "mechanism-audit",
        "kept_buckets": ["carried"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "dependencies",
        "kept_buckets": ["keep"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": ["Python", "JavaScript"],
    },
    {
        "name": "orphan-files",
        "kept_buckets": ["reached"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "performance",
        "kept_buckets": ["keep"],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
    },
    {
        "name": "ci-downloads",
        "kept_buckets": [],
        "gated": False,
        "short": False,
        "ground_truth": [],
        "languages": [],
        "needs_dir": ".github",
    },
    {
        "name": "polish-audit",
        "kept_buckets": [],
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
        "sweep_scope": "Run the read-only lenses only. The driven and designer lenses are opt-in by name and neither ever runs in a sweep: do not run them.",
    },
]

AUDIT_NAMES = [a["name"] for a in AUDITS]
SHORT_SET = [a["name"] for a in AUDITS if a["short"]]
KEPT_BUCKETS = {a["name"]: a["kept_buckets"] for a in AUDITS}
AUDIT_LANGUAGES = {a["name"]: a["languages"] for a in AUDITS if a["languages"]}
AUDIT_REPOS = {a["name"]: a["repos"] for a in AUDITS if a.get("repos")}
AUDIT_NEEDS_DIR = {a["name"]: a["needs_dir"] for a in AUDITS if a.get("needs_dir")}
SWEEP_SCOPE = {a["name"]: a["sweep_scope"] for a in AUDITS if a.get("sweep_scope")}
GATED = {a["name"]: a["ground_truth"] for a in AUDITS if a["gated"]}
