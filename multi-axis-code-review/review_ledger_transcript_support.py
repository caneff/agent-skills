"""The layer under `review_ledger_support.py`: sidecar rows, subagent transcripts
and the cost fixture's edge cases."""
# test-only: the review_ledger suites'

import json
from pathlib import Path


def write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def finding(fid, severity, file, title, axis="standards"):
    return {"id": fid, "axis": axis, "severity": severity, "file": file, "title": title}


def usage(inp, out, cw, cr):
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": cw,
        "cache_read_input_tokens": cr,
    }


def transcript(
    root: Path,
    project: str,
    agent: str,
    description: str,
    first: str,
    lines: list,
    agent_type="diff-reviewer",
    session="s1",
):
    """One subagent transcript. `lines` are (timestamp, message id, usage or None) triples;
    a repeated message id is one streamed message written as several lines."""
    d = root / project / session / "subagents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"agent-{agent}.meta.json").write_text(
        json.dumps(
            {"agentType": agent_type, "description": description, "model": "opus"}
        )
    )
    out = [
        {
            "type": "user",
            "timestamp": lines[0][0],
            "message": {"role": "user", "content": first},
        }
    ]
    for ts, mid, u in lines:
        msg = {
            "role": "assistant",
            "id": mid,
            "model": "claude-opus-5-5",
            "content": [],
        }
        if u is not None:
            msg["usage"] = u
        out.append({"type": "assistant", "timestamp": ts, "message": msg})
    (d / f"agent-{agent}.jsonl").write_text("".join(json.dumps(o) + "\n" for o in out))


def wt(repo_path: str, n: int) -> str:
    """The project directory Claude Code names for a worktree."""
    return f"{repo_path}--claude-worktrees-implement-{n}"


SKILLS_PROJ = "-home-u--agents-skills"

OTHER_PROJ = "-home-u-src-otherrepo"


def add_edge_cases(cache: Path, tr: Path) -> None:
    """Transcripts the real tree holds that a plain fixture would not: a stated round, a torn or
    malformed transcript, a spec-level review run from a ticket worktree, two sidecar rows for one
    key, a repo spelled differently in the cache and the project directory, a worktree that is not
    `implement-N`, a verification pass whose round differs from its sidecar's, a conflicting axis."""
    skills = cache / "skills"

    def sidecar(repo_dir: Path, axis: str, n: int, name=None, fid="S1", prefix=""):
        write_jsonl(
            repo_dir / (name or f"findings-{axis}-{n}.jsonl"),
            [finding(f"{prefix}{fid}", "hard", "a.py", f"Thing {n}", axis=axis)],
        )
        write_jsonl(
            repo_dir / f"dispositions-{n}.jsonl",
            [{"id": f"{prefix}{fid}", "outcome": "fixed", "sha": "e"}],
        )

    def one(project, agent, desc, first, ts, u):
        transcript(
            tr,
            project,
            agent,
            desc,
            first,
            [(t, f"m{i}", u) for i, (t, u) in enumerate(zip(ts, u, strict=True))],
        )

    ok = usage(4, 4, 4, 4)
    sidecar(skills, "standards", 407, "findings-standards-407-r2.jsonl", prefix="r2-")
    one(
        wt(SKILLS_PROJ, 407),
        "prf",
        "Standards review #407",
        "Axis: standards. id prefix: r2-",
        ["2026-09-20T10:00:00Z"],
        [ok],
    )
    sidecar(skills, "standards", 408)
    one(
        wt(SKILLS_PROJ, 408),
        "bad",
        "Standards review #408",
        "Repo: x",
        ["2026-09-20T10:00:00Z", "2026-09-20T10:01:00Z"],
        [ok, {"input_tokens": 1, "output_tokens": None}],
    )
    sidecar(skills, "standards", 409)
    one(
        wt(SKILLS_PROJ, 409),
        "torn",
        "Standards review #409",
        "Repo: x",
        ["2026-09-20T10:00:00Z"],
        [ok],
    )
    with (tr / wt(SKILLS_PROJ, 409) / "s1" / "subagents" / "agent-torn.jsonl").open(
        "a"
    ) as f:
        f.write('{"type": "assistant", "timest')
    sidecar(skills, "standards", 410)
    one(
        wt(SKILLS_PROJ, 410),
        "tz",
        "Standards review #410",
        "Repo: x",
        ["2026-09-20T10:00:00", "2026-09-20T10:01:00Z"],
        [ok, ok],
    )
    sidecar(skills, "spec", 411, fid="P1")
    one(
        wt(SKILLS_PROJ, 411),
        "lvl",
        "Spec axis spec-9 review",
        "Axis: **Spec**. Worktree under review: /x/.claude/worktrees/review-spec-9 (detached)",
        ["2026-09-20T10:00:00Z"],
        [usage(77, 77, 77, 77)],
    )
    sidecar(skills, "correctness", 412, fid="C1")
    write_jsonl(
        skills / "findings-correctness-412-round1.jsonl",
        [finding("C1", "hard", "a.py", "Thing 412", axis="correctness")],
    )
    one(
        wt(SKILLS_PROJ, 412),
        "twin",
        "Correctness review #412",
        "Repo: x",
        ["2026-09-20T10:00:00Z"],
        [ok],
    )
    write_jsonl(
        cache / "foo_bar" / "findings-standards-413.jsonl",
        [finding("S1", "hard", "a.py", "Thing 413")],
    )
    write_jsonl(
        cache / "foo_bar" / "dispositions-413.jsonl",
        [{"id": "S1", "outcome": "fixed", "sha": "e"}],
    )
    one(
        wt("-home-u-src-foo-bar", 413),
        "und",
        "Standards review #413",
        "Repo: x",
        ["2026-09-20T10:00:00Z"],
        [ok],
    )
    write_jsonl(
        cache / "otherrepo" / "findings-standards-414.jsonl",
        [finding("S1", "hard", "a.py", "Thing 414")],
    )
    write_jsonl(
        cache / "otherrepo" / "dispositions-414.jsonl",
        [{"id": "S1", "outcome": "fixed", "sha": "e"}],
    )
    one(
        OTHER_PROJ + "--claude-worktrees-drills-qqrr",
        "drl",
        "Standards review #414",
        "Repo: x",
        ["2026-09-20T10:00:00Z"],
        [ok],
    )
    sidecar(skills, "verify", 415, "findings-verify-415.jsonl", fid="V1")
    one(
        wt(SKILLS_PROJ, 415),
        "vr2",
        "Verification pass round-2 #415",
        "Repo: x",
        ["2026-09-20T10:00:00Z"],
        [ok],
    )
    sidecar(skills, "standards", 416)
    one(
        wt(SKILLS_PROJ, 416),
        "cfl",
        "Standards review #416",
        "Axis: spec. Repo: x",
        ["2026-09-20T10:00:00Z"],
        [usage(66, 66, 66, 66)],
    )
    sidecar(skills, "standards", 418)
    one(
        wt(SKILLS_PROJ, 418),
        "bts",
        "Standards review #418",
        "Repo: x",
        ["2026-09-20T10:00:00Z", "yesterday"],
        [ok, ok],
    )
    sidecar(skills, "standards", 417)
    d = tr / wt(SKILLS_PROJ, 417) / "s1" / "subagents"
    d.mkdir(parents=True)
    (d / "agent-dir.meta.json").write_text(
        json.dumps(
            {"agentType": "diff-reviewer", "description": "Standards review #417"}
        )
    )
    (d / "agent-dir.jsonl").mkdir()
