"""The audit set: name, short-set membership, and the languages
the audit can judge: names from `auditlib.LANGUAGES`, empty for an audit that
reads any language (#1751: all-audits/SKILL.md § Not applicable).
`kept_buckets` names the buckets of its findings log that its `SKILL.md` keeps
as non-actionable, which no ignore-file `match` line drops (#2213); empty when
every row it logs calls for action or an open decision. An entry may
also carry `repos`, the repo names (the `name` of the origin's `owner/name`) it
is planned for: anywhere else the driver reports "not applicable" (#2082);
and `sweep_scope`, one line the sweep's prompt adds,
naming the part of the skill that never runs in a sweep.
Adding an audit is one entry here — no other file needs to change.
"""

AUDITS = [
    {
        "name": "ponytail-audit",
        "kept_buckets": [],
        "short": True,
        "languages": [],
    },
    {
        "name": "test-audit",
        "kept_buckets": ["keep"],
        "short": False,
        "languages": [],
    },
    {
        "name": "comment-audit",
        "kept_buckets": ["keep", "load-bearing"],
        "short": False,
        "languages": [],
    },
    {
        "name": "thermo-nuclear-code-quality-review",
        "kept_buckets": [],
        "short": True,
        "languages": [],
    },
    {
        "name": "improve-codebase-architecture",
        "kept_buckets": [],
        "short": True,
        "languages": [],
    },
    {
        "name": "audit-instructions",
        "kept_buckets": ["keep"],
        "short": False,
        "languages": [],
    },
    {
        "name": "dead-code",
        "kept_buckets": ["dynamic"],
        "short": False,
        "languages": ["Python", "JavaScript"],
    },
    {
        "name": "duplication",
        "kept_buckets": ["keep"],
        "short": False,
        "languages": [],
    },
    {
        "name": "error-handling",
        "kept_buckets": ["justified"],
        "short": False,
        "languages": ["Python", "JavaScript", "Shell"],
    },
    {
        "name": "docstring-coverage",
        "kept_buckets": ["skip"],
        "short": False,
        "languages": ["Python"],
    },
    {
        "name": "domain-drift",
        "kept_buckets": [],
        "short": False,
        "languages": [],
    },
    {
        "name": "type-tightness",
        "kept_buckets": ["keep"],
        "short": False,
        "languages": ["Python", "JavaScript", "Shell"],
    },
    {
        "name": "crap-audit",
        "kept_buckets": [],
        "short": False,
        "languages": [],
    },
    {
        "name": "mechanism-audit",
        "kept_buckets": ["carried"],
        "short": False,
        "languages": [],
    },
    {
        "name": "dependencies",
        "kept_buckets": ["keep"],
        "short": False,
        "languages": ["Python", "JavaScript"],
    },
    {
        "name": "orphan-files",
        "kept_buckets": ["reached"],
        "short": False,
        "languages": [],
    },
    {
        "name": "performance",
        "kept_buckets": ["keep"],
        "short": False,
        "languages": [],
    },
    {
        "name": "ci-downloads",
        "kept_buckets": [],
        "short": False,
        "languages": [],
    },
    {
        "name": "polish-audit",
        "kept_buckets": [],
        "short": False,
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
SWEEP_SCOPE = {a["name"]: a["sweep_scope"] for a in AUDITS if a.get("sweep_scope")}
