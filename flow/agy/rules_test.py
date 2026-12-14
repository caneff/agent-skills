"""What the agy plugin's manifest, rules file and agent definition hold."""

from __future__ import annotations

import json
import re
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AGY_DIR = Path(__file__).resolve().parent
QUILL_SOURCE = AGY_DIR.parent / "claude" / "output-styles" / "quill.md"
RULES_FILE = AGY_DIR / "rules" / "AGENTS.md"
CLAUDE_RULES = AGY_DIR.parent / "claude" / "CLAUDE.md"
SHARED_RULES = AGY_DIR.parent / "RULES.md"
DIFF_REVIEWER_AGENT = AGY_DIR / "agents" / "diff-reviewer.md"
PLUGIN_JSON = AGY_DIR / "plugin.json"


def test_plugin_manifest_rules_and_agent_definition() -> None:
    manifest = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    assert manifest["name"] == "chris-flow"
    own = RULES_FILE.stat().st_size
    included = _included(RULES_FILE.read_text(encoding="utf-8"))
    size = own + sum(path.stat().st_size for path in included)
    assert own > 1000, f"AGENTS.md is only {own} bytes"
    assert size < 24_000, f"AGENTS.md and its includes, {size} bytes, exceed 24,000"

    rules_text = RULES_FILE.read_text(encoding="utf-8")
    assert "implement/SKILL.md" in rules_text
    assert "/multi-axis-code-review" in rules_text
    assert "implement/fix-check.sh" in rules_text

    agent_text = DIFF_REVIEWER_AGENT.read_text(encoding="utf-8")
    assert "name: diff-reviewer" in agent_text
    assert "subagent: true" in agent_text
    assert "mainAgent: false" in agent_text
    assert "edit_file" not in agent_text.split("---", 2)[1]


# The rules both harnesses share live once, in SHARED_RULES, and the Quill voice
# once, in QUILL_SOURCE; the agy file imports both and restates neither.
REPO_PREFIX = "/home/caneff/.agents/skills/"
CLAUDE_IMPORT = "@/home/caneff/.agents/skills/flow/RULES.md"
AGY_INCLUDE = re.compile(r"^@\[[^\]]+\]\(([^)]+)\)$", re.MULTILINE)
# Names of a tool or guard one harness has and the other does not.
HARNESS_ONLY_WORDS = (
    "Agent call",
    "agent-model guard",
    "background-job guard",
    "invoke_subagent",
)
VOICE_MARKER = "These rules govern conversational prose only"


def _in_tree(target: str) -> Path:
    """An include target as a path: under this repo's prefix, the same file in
    this tree; anywhere else (the vault), as written."""
    if target.startswith(REPO_PREFIX):
        return REPO_ROOT / target[len(REPO_PREFIX) :]
    return Path(target)


def _included(agy: str) -> list[Path]:
    """The files of this repo the agy rules text includes, as paths in this tree."""
    return [_in_tree(t) for t in AGY_INCLUDE.findall(agy) if t.startswith(REPO_PREFIX)]


def _flat(text: str) -> str:
    """The whole text on one line, bullet markers and bold dropped, whitespace
    collapsed, so a re-wrapped or re-bolded copy still matches."""
    lines = (re.sub(r"^- ", "", line.strip()) for line in text.splitlines())
    return " ".join(" ".join(lines).replace("**", "").split())


def _sentences(text: str) -> list[str]:
    """Each sentence of five words or more outside headings and comments."""
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    body = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    return [s for s in re.split(r"(?<=[.!?])\s+", _flat(body)) if len(s.split()) >= 5]


def test_both_harnesses_import_the_shared_rules_and_restate_none() -> None:
    shared = SHARED_RULES.read_text(encoding="utf-8")
    assert "# Hard rules" in shared and len(_sentences(shared)) > 30, (
        "flow/RULES.md no longer carries the shared rules"
    )
    for word in HARNESS_ONLY_WORDS:
        assert word not in shared, f"flow/RULES.md names a one-harness tool: {word!r}"

    claude = CLAUDE_RULES.read_text(encoding="utf-8")
    assert claude.splitlines().count(CLAUDE_IMPORT) == 1, (
        f"CLAUDE.md does not import the shared rules as a bare {CLAUDE_IMPORT!r} line"
    )
    agy = RULES_FILE.read_text(encoding="utf-8")
    included = _included(agy)
    assert included.count(SHARED_RULES) == 1, (
        f"agy rules do not include flow/RULES.md exactly once: {included}"
    )

    for name, text in (("CLAUDE.md", claude), ("agy AGENTS.md", agy)):
        flat = _flat(text)
        restated = [s for s in _sentences(shared) if s in flat]
        assert not restated, f"{name} restates shared rules: {restated}"


def test_agy_rules_import_the_quill_voice_and_restate_none() -> None:
    quill = QUILL_SOURCE.read_text(encoding="utf-8")
    assert VOICE_MARKER in quill, "quill.md no longer carries the voice"
    voice = quill[quill.index(VOICE_MARKER) :]
    assert len(_sentences(voice)) > 30, "quill.md no longer carries the voice"

    agy = RULES_FILE.read_text(encoding="utf-8")
    included = _included(agy)
    assert included.count(QUILL_SOURCE) == 1, (
        f"agy rules do not include quill.md exactly once: {included}"
    )

    flat = _flat(agy)
    restated = [s for s in _sentences(voice) if s in flat]
    assert not restated, f"agy AGENTS.md restates Quill rules: {restated}"


# Phrases the Antigravity backend is known to refuse in a prompt; it answers every
# model with HTTP 429 "model unavailable" while quota is left (reference note, § 8).
REFUSED_PHRASES = ("You are Claude Code",)


def _loaded_rules() -> tuple[dict[str, str], list[str]]:
    """Every file of the text `agy` loads as rules, keyed by name: AGENTS.md and
    each file it includes, followed through the @[NAME](path) lines. A file under
    this repo's prefix is read from this tree; one outside it (the vault) is read
    when it exists and is named in the second result when it does not."""
    texts: dict[str, str] = {}
    skipped: list[str] = []
    pending = [RULES_FILE]
    while pending:
        path = pending.pop()
        if str(path) in texts:
            continue
        if not path.exists():
            skipped.append(str(path))
            continue
        text = path.read_text(encoding="utf-8")
        texts[str(path)] = text
        pending.extend(_in_tree(t) for t in AGY_INCLUDE.findall(text))
    return texts, skipped


def test_agy_rules_hold_no_phrase_the_backend_refuses() -> None:
    texts, skipped = _loaded_rules()
    assert str(RULES_FILE) in texts and str(QUILL_SOURCE) in texts, (
        f"the guard did not reach AGENTS.md and quill.md: {sorted(texts)}"
    )
    for name in skipped:
        warnings.warn(
            f"agy rules guard skipped a missing include: {name}", stacklevel=2
        )
    hits = [
        (name, phrase)
        for name, text in texts.items()
        for phrase in REFUSED_PHRASES
        if phrase.lower() in re.sub(r"[`*_>]", "", _flat(text)).lower()
    ]
    assert not hits, (
        f"agy rules hold a phrase the backend rejects as 'model unavailable': {hits}; "
        "see docs/research/agy-headless-cli-reference.md, section 8"
    )
