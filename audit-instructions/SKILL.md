---
name: audit-instructions
description: Audit instruction text against Anthropic's current published guidance and report what to delete.
disable-model-invocation: true
argument-hint: "[path ...]"
---

Audit instruction text — a `CLAUDE.md`, a skill's `SKILL.md`, a hook prompt, a system
prompt — against what Anthropic publishes **today**, and report what to cut.

Targets: the paths in `$ARGUMENTS`, else every instruction file in the repo
(`CLAUDE.md`, `AGENTS.md`, `CODING_STANDARDS.md`, `SKILL.md` files, hook prompts) plus
the `CLAUDE.md` chain in scope. Whole-repo is the rule of
`~/.agents/skills/all-audits/harness/AUDIT-RUN.md` § Scope.

Read-only on the tree. Report the verdicts; the user applies them. The one write outside
the report is the ticket each CHECK files (section 5).

## 1. Fetch the receipts

Read every URL in `SOURCES.md`, plus the page for the exact model running this session.
Use what is published today, never what you remember — recalled guidance is not a receipt.

A fetch that fails is **NOT RUN**: report it and stop.

Done when every source is fetched or named NOT RUN.

## 2. One verdict per instruction

Go line by line. Every instruction gets one **verdict** — DELETE, KEEP, REWRITE, ASK, or
CHECK — with the reason in plain English.

**CHECK moves a rule out of prose.** It fits a rule that a program could pass or fail
without judgement, and that no program enforces yet. A CHECK names two things:

- the **replacement**: the hook, lint or test that would enforce the rule, and where it
  would live;
- the **violation count** in the tree today, with the command that produced it. A count you
  could not take reads `not counted: <why>`, never 0.

The rule stays in the file until its check lands. A rule an existing check already enforces
is no CHECK: judge the line as DELETE, KEEP or REWRITE, naming that check.

**No receipt and no reason of its own to go, no delete.** A DELETE quotes either the
sentence from the fetched guidance that justifies it, or the evidence that the line's own
reason no longer holds. Never invent either.

**No receipt is not a KEEP.** A KEEP names the reason the line is there and why it still
holds, found as `~/.agents/skills/all-audits/harness/AUDIT-RUN.md` § Whether it should
exist says. No reason found: the verdict is ASK, saying what deleting the line would
break.

Done when every instruction line in every target file carries a verdict.

## 3. Flags

Where to look. A flag points; the quoted guidance decides.

- **Verify-twice** — "always verify your work", "double-check before answering". The model
  already self-corrects. These make it do the work twice, and the user pays for both.
- **"Only flag the big issues"** — taken literally, so the user gets told less than they
  wanted. Rewrite as: report everything, I do the filtering.
- **"Don't overthink"** — rules against thinking make internal tags leak into the answer.
- **Role padding** — "you are an expert with 20 years of experience" was once good advice,
  now optional. Keep a role only where it genuinely changes the output.
- **Stale examples** — examples written for an old model teach old habits. One current
  example beats ten stale ones.

**Truth rules are protected.** "Only claim what you verified" is not a severity filter, it
stops made-up facts. Rules like that stay, whatever else goes.

Fetched guidance outranks any flag here. When it does, say so in the report.

## 4. What is missing

Current models often want steering older files lack — keep answers short, say what
length the reader needs, say how to update me while you work, hold the task scope, limit the helpers you
spawn. Treat these as candidates, not a checklist to fill.

Before surfacing any addition, classify it:

- **Repo-specific gap** — a fact about *this* repo, its code, or its workflow that the file
  omits. Worth adding. Give exact paste-ready wording.
- **Generic steering** — advice that fits any repo and belongs in the reader's global
  `CLAUDE.md`, persona, or harness config, not a repo file. Drop it, or name it once as
  "your global, not this repo file" — never emit it as a repo edit. On a lean chain the
  reader already sets these globally, so proposing them is bloat-by-addition.

Check each candidate against the fetched guidance and against what the target file (and its
`CLAUDE.md` chain in scope) already says — an existing line covering the ground means no gap.

Never emit steering pinned to one model page as a durable repo line: if the only receipt is a
model-version page, it is that model's advice, not a fact about the repo, and it rots on the
next model change.

On a lean, owner-written chain, the honest result here is often **0 additions**. Report zero
when zero is true; do not manufacture five.

Done when every candidate is either classified (repo-specific gap or generic steering) or
dropped as already covered.

## 5. Report

The default deliverable is a self-contained HTML report, styled with the
**visual-teach** design system. Render it per
`~/.agents/skills/all-audits/harness/HTML-REPORT.md` — asset delivery,
scaffold, the report folder, and the open-and-hand-off step all live there;
this skill only differs in what the report holds. Write to
`<report-dir>/report.html`, and print only the number of lines judged, the
honest count and the report's absolute path.

- **Header** — a one-line verdict naming how many lines were judged, then a
  `vt-metabar` with the **honest count**: "4 delete · 4 rewrite · 2 ask · 3 check · 0
  additions." `keep` is not actionable (`findings-schema.md`,
  *Actionable only*).
- **Verdict rows** — one per instruction, in a `vt-table`: my line | verdict | why |
  Anthropic's line. Color the verdict `vt-pill bad` for DELETE, `vt-pill warn` for
  REWRITE, ASK and CHECK, `vt-pill good` for KEEP. A CHECK row's "why" holds the
  replacement, the violation count and its ticket.
- **Missing** — a section giving the **exact paste-ready wording** for each repo-specific
  gap section 4 surfaced. Often there are none; say so plainly rather than padding to five.
- **NOT RUN** — a `vt-callout warn` naming everything you could not check. Never a
  clean bill you did not earn.

**One ticket per CHECK.** Search the repo's open issues for the rule or the check first,
and cite an open one that already covers it. Otherwise file it with `/file-ticket`, one
ticket per check, its body holding the rule's text, the replacement and the violation
count. In an `/all-audits` sweep (the prompt names a manifest path) file nothing: the sweep
writes to the tracker only after its one approval, so each CHECK row reads `ticket: not
filed` and stays one ticket of its own when the sweep lands it.

Done when every CHECK row names its ticket, the command handed back for a repo the user
does not own, or `not filed` in a sweep.

If most of the file should go, say so plainly in the verdict. The scaffolding the
user is proudest of is the likeliest casualty.
