# Contradiction audit, verified (2026-12-05)

Claude (Opus) checked each of the 35 claims in `2026-12-05-fresh-eyes-contradiction-audit.md` against the files they cite, at abd5595b: quotes, surrounding context, and any rule that settles the conflict. Totals: 18 confirmed, 16 partial, 1 rejected (#35, a misquote). The fixes below say which file and what intent, not the edit.


Source: docs/research/2026-12-05-fresh-eyes-contradiction-audit.md (## Answer). Repo read at abd5595b. No file in items 1-12 is a parked skill (none of the cited SKILL.md descriptions starts "Parked:").

## 1. Issue relationships as body prose vs never as body prose — PARTIAL
Quotes exact: docs/agents/issue-tracker.md:12 ("not as body prose"), setup-matt-pocock-skills/issue-tracker-github.md:15 ("never as body prose"), to-tickets/SKILL.md:64,66 and file-ticket/SKILL.md:53 (section "in addition to" native edges, never omitted). The intent reconciles: issue-tracker.md:66 itself names the `## Blocked by` section as what /to-tickets emits, and implement-spec/references/frontier.md:129-140 says native edges win and the section is the fallback, so writing both does not break the "record as fields" goal. But "not as body prose" read literally forbids the extra section.
Fix: issue-tracker.md:12 (and the setup template issue-tracker-github.md:15) say native fields are the record, plus the `## Blocked by` / `## Parent` body section /to-tickets and /file-ticket always add as the fallback the frontier reader reads.

## 2. Answer before merge vs merge before answer — PARTIAL
Quotes exact: implement-spec/references/merge-tail.md:122-123, implement/SKILL.md:1095-1098. Both files settle it: merge-tail.md:127-130 says the rule is "not merely before the merge" and "an answer sent between the merge and cleanup arrives", and implement/SKILL.md:1097-1099 says answering after step 3 satisfies it. The only problem is merge-tail's "The order is exactly that: answer, then merge, then cleanup", which on its face says the opposite of implement's step order.
Fix: merge-tail.md § Answer, then merge, then cleanup: change the headline sentence to "every answer lands before cleanup; the merge may come before or after it."

## 3. Avoid file paths in tickets vs tickets must name their target files — CONFIRMED
Quotes exact: to-tickets/SKILL.md:122, triage/AGENT-BRIEF.md:15, implement/SKILL.md:602-604, implement-spec/references/merge-tail.md:109-114. The fix merge-tail prescribes after a collision ("The ticket names the file the body missed") requires writing a path into a ticket, which to-tickets and AGENT-BRIEF forbid. The no-declaration closure fallback (implement-spec/references/closure.md, § The no-declaration fallback) also reads only the files a candidate names, so a ticket written to to-tickets' rule gives an empty closure. implement's scope check has its own escape (list extras under Decisions made), so that half is weaker than the audit says.
Fix: to-tickets/SKILL.md:122 (and AGENT-BRIEF.md:15): keep "no code snippets or line numbers", but require naming the target files/hub files the slice touches, since spec-run closures read them.

## 4. flow/claude/settings.json alone: auto-ship vs code lane — CONFIRMED
Quotes exact, same file: flow/claude/WORKFLOW.md:76-80 (Gate 2: `settings.json` is not code, "never the code lane on its own", Chris 2026-10-03) and :171-176 (§ Auto mode and harness work: harness work, explicitly including `flow/claude/settings.json`, goes "in the code lane", ruled 2026-11-23). Neither text names the other as its exception, so a settings.json-only edit gets two lanes. The global CLAUDE.md Gate 2 ("wired into the harness") does not settle it.
Fix: WORKFLOW.md: Chris decides which ruling holds, then the other section names it as the exception (for example § Auto mode: "settings.json on its own still auto-ships per § Gate 2").

## 5. /landed opens with wslview vs wslview forbidden for HTML pages — CONFIRMED
Quotes exact: flow/claude/VISUAL-INSPECTION.md:54-57, landed/SKILL.md:30. landed is live, not parked; the page is a rendered HTML page for Chris, which is the exact case VISUAL-INSPECTION covers. (solve-guide/SKILL.md:311 and computer-use/SKILL.md:12 also name wslview; I did not check their scope.)
Fix: landed/SKILL.md step 2: open with the personal-Chrome command from VISUAL-INSPECTION.md, or point at it.

## 6. Slices built one by one with /implement vs never as ordinary tickets — PARTIAL
Quotes exact: to-tickets/SKILL.md:126, docs/agents/issue-tracker.md:67, implement-spec/references/frontier.md:14. Mostly resolved: to-tickets/SKILL.md:72 labels the parent `spec` "for /implement-spec", and /implement itself carries the `implement-dispatch --spec <n>` mode (implement/SKILL.md:18, 37-40), which refuses plain dispatch of a spec parent. Still, the closing line "one ticket at a time with /implement" is unqualified and, for a spec-sourced slicing, points at the forbidden path.
Fix: to-tickets/SKILL.md:126: add "unless the source was a spec issue: then dispatch the parent with `implement-dispatch --spec <n>`."

## 7. Interleaved *_test.py vs tests/ dirs with test_*.py — PARTIAL
Quotes exact: setup-python-repo/templates/AGENTS.md:27 (and :21), python-testing-patterns/references/test-organization.md:285 (with :211-212, :232-233 testpaths/python_files, and best-practices.md:327-328). The reference is a generic layout guide loaded only for "test structure" (python-testing-patterns/SKILL.md:60); the repo's own AGENTS.md is the more specific instruction, and nothing in the skill claims to override a repo's layout. But no text says which wins, and the sample pytest config would stop collecting `*_test.py` if copied.
Fix: test-organization.md: open with "a repo's declared layout wins; Chris's Python repos interleave `src/<pkg>/*_test.py` (setup-python-repo)" and mark the tree and config as the generic alternative.

## 8. Closure re-resolution against origin/spec-<n> vs main — CONFIRMED
Quotes exact: implement-spec/SKILL.md:162-164 ("against current `origin/spec-<n>`"), implement-spec/references/loop.md:59 ("against current `main`"). The two refs differ once a slice lands on spec-<n>, and nothing says which wins. Per git, loop.md's line dates from a85c2df6 (2026-09-20, the burndown era before spec branches); SKILL.md's from 630cd360 (2026-11-04). That points to loop.md being stale.
Fix: implement-spec/references/loop.md:59: say `origin/spec-<n>` (or `origin/<default>` for a one-slice spec, matching SKILL.md:176).

## 9. Non-actionable buckets in audit metabars/totals — CONFIRMED
Quotes exact: all-audits/harness/findings-schema.md:68-72; duplication/SKILL.md:110-111 (`N flagged · C consolidate · K keep · U unsure`); similar metabars in dead-code/SKILL.md:117, docstring-coverage/SKILL.md:105, error-handling/SKILL.md:125, mutation-audit/SKILL.md:187, type-tightness/SKILL.md:221 ("`kept` from the count only"), crap-audit/SKILL.md:230. I did not open the dependencies, orphan-files and performance metabars. findings-schema says "Each skill's SKILL.md names its actionable buckets", but those skills spell out metabars that include the non-actionable tiles. Per git, the schema rule came from 00cccc74 (#1671, 2026-11-06, which updated only test-audit and comment-audit), so the sibling skills were never brought into line.
Fix: each sibling audit SKILL.md: drop the non-actionable tile and the "N flagged" total from its metabar (or, if Chris prefers, narrow the findings-schema rule to the audits it was written for).

## 10. Audit reports opened with xdg-open/start vs personal Chrome — CONFIRMED
Quotes exact: all-audits/harness/HTML-REPORT.md:48-50, crap-audit/SKILL.md:263, flow/claude/VISUAL-INSPECTION.md:54-57. On Chris's WSL setup, HTML-REPORT's Linux branch runs `xdg-open` (a Linux GUI opener, which global CLAUDE.md forbids) and its Windows branch is the bare `start` that VISUAL-INSPECTION forbids. Neither file defers to the other.
Fix: HTML-REPORT.md open step (and crap-audit/SKILL.md:263): on WSL, open with the personal-Chrome command in VISUAL-INSPECTION.md.

## 11. Audit reports under /tmp vs a durable in-workspace dir — CONFIRMED
Quotes exact: flow/claude/VISUAL-INSPECTION.md:211-214 (audit findings named explicitly, "never under /tmp"); all-audits/harness/AUDIT-RUN.md:61-62 and HTML-REPORT.md:46-47 (`${TMPDIR:-/tmp}`); improve-codebase-architecture/SKILL.md:61 ("so nothing lands in the repo"), ponytail-audit/SKILL.md:57, audit-instructions/SKILL.md:94. TMPDIR was empty in this shell, so the fallback is /tmp. Even a harness-set TMPDIR (/tmp/claude-<uid>) is still under /tmp and gets wiped.
Fix: AUDIT-RUN.md/HTML-REPORT.md: write the report to a git-ignored dir in the workspace (for example `.scratch/<skill>-<timestamp>/`) and drop "nothing lands in the repo" from the three skills. Or Chris narrows VISUAL-INSPECTION to exclude audit reports.

## 12. Handoff/scratch files under /tmp vs only /tmp/claude-<uid>/ — CONFIRMED
Quotes exact: flow/claude/OPERATIONS.md:334-342; handoff/SKILL.md:19 (`/tmp/handoff-<slug>.md`), and pickup/SKILL.md:10-16 reads `/tmp/*handoff*.md`. crap-audit/SKILL.md:139,158,172,300 redirect Bash output to `<tmpdir>/...` with a `/tmp` fallback, and the tmp-redirect mod denies exactly that (flow/mods/tmp-redirect/hooks/register.ts:77, test :65). Handoff writes with the Write tool, so the mod does not block it, but the OPERATIONS rule forbids it all the same.
Fix: handoff/SKILL.md and pickup/SKILL.md: move to `.scratch/` or `~/.cache/handoff/` (both skills together). crap-audit/SKILL.md step 4: resolve `<tmpdir>` to `.scratch/` or the session scratchpad.

## Count
CONFIRMED 8 (3, 4, 5, 8, 9, 10, 11, 12); PARTIAL 4 (1, 2, 6, 7); REJECTED 0


Source: docs/research/2026-12-05-fresh-eyes-contradiction-audit.md. No file cited below is a parked skill (none carries a `Parked:` description or banner).

## 13. Post-sweep grilling order omits 4 sweep audits — PARTIAL
Quotes verbatim. all-audits/SKILL.md:35-53 lists 19 sweep audits; GRILLING.md:88 says "Grill every report the sweep produced" and its fixed order (GRILLING.md:95-113) names 15, leaving out dependencies, orphan-files, performance and polish-audit. Nothing forbids grilling an unlisted report, so an agent can satisfy both. The gap is that the "fixed" order gives no place for those four, so they may be grilled in an arbitrary position or dropped.
Fix: GRILLING.md — add the four to the ordered list, or add a line saying where unlisted audits go (e.g. after #15).

## 14. Top recommendation at end vs top of report — CONFIRMED
Quotes verbatim. improve-codebase-architecture/SKILL.md:74 says "End the report with a **Top recommendation** section", while HTML-REPORT.md:28 ("straight into the top recommendation") and :40-42 ("One prominent block at the top") put it first. SKILL.md:80 defers to HTML-REPORT.md only for "scaffold, diagram patterns, and styling", so neither file overrides the other.
Fix: improve-codebase-architecture/SKILL.md:74 — say it opens the report, as HTML-REPORT.md lays out.

## 15. keep rows in findings.jsonl (type-tightness) — PARTIAL
Quotes verbatim (findings-schema.md:68-71; type-tightness/SKILL.md:115-118, also :203 "`keep` rows are counted, not logged"). The schema line is about rendering: non-actionable rows get no tile or total, and any that are logged stay in the log. Read that way, it doesn't require logging every keep, and type-tightness's narrower rule wins. But "its rows stay in findings.jsonl" (and :32, which makes `failure` required "for a `keep`") reads as if keep rows always get logged.
Fix: findings-schema.md:68-71 — say a skill may choose not to log a non-actionable bucket at all (type-tightness doesn't log keep), or reword it to "if logged, its rows stay".

## 16. Standalone default scope: whole-repo vs CLAUDE.md chain / hot spots — PARTIAL
Quotes verbatim (AUDIT-RUN.md:10-15; audit-instructions/SKILL.md:11; improve-codebase-architecture/SKILL.md:23). In a sweep this is settled: driver.py:336-337 tells each audit to "Override any branch-diff or hot-spot default", and AUDIT-RUN.md explicitly wins over "any audit's own hot-spot default". The hot-spot rule only sets reading priority ("pull your attention first"), so ICA is mostly fine. When audit-instructions runs on its own with no arguments, though, its default really is narrower than the stated whole-repo rule. It also cites AUDIT-RUN.md only for § Whether it should exist (:34), never for § Scope, so a standalone run never reaches the whole-repo rule.
Fix: audit-instructions/SKILL.md:11 — make the no-argument default every instruction file in the repo (the CLAUDE.md chain, SKILL.md files, hook prompts), or state the exception to AUDIT-RUN.md § Scope.

## 17. computer-use on the agent's own intent — CONFIRMED (audit's situation is misframed)
Quotes verbatim (computer-use/SKILL.md:10-15; flow/claude/VISUAL-INSPECTION.md:158-163). The audit frames this as "Chris needs to view something", and in that case the two files agree (wslview/zed). The real clash is the opening clause. computer-use says "Never fires on your own intent: load it only when Chris names a window". VISUAL-INSPECTION § A visible window on my monitor says "Load `computer-use` on my own intent, with you having named nothing", meaning when the agent itself needs to inspect a visible window. Those two can't both be followed. VISUAL-INSPECTION also says not to fix computer-use's own file because "it is installer output, gitignored". That is stale: computer-use/SKILL.md is tracked here (git ls-files; commits da1fd5f1, f79a4b7d).
Fix: computer-use/SKILL.md:10-11 — allow loading it on the agent's own intent when the agent must inspect or drive a visible window; drop the stale "installer output" line in VISUAL-INSPECTION.md:161-163.

## 18. mocker for every mock vs monkeypatch for simple mocking — PARTIAL
Quotes verbatim (references/mocking.md:3; references/monkeypatch.md:174). The python-testing-patterns ruling (SKILL.md:14) and ADR 0007 say "mock with the `mocker` fixture". monkeypatch.md's Best Practices item 1 compares against `mock.patch`, which is banned anyway, so it's leftover boilerplate. Its env-var, attribute and constant uses don't conflict. Swapping a function for a hand-written stand-in (monkeypatch.md module-function example) does fall under "every mock".
Fix: monkeypatch.md:174 — limit monkeypatch to env vars, attributes and constants, and say a replaced callable whose calls are asserted comes from `mocker`.

## 19. witness-check.sh foreground vs "backgrounded in its own shell" — PARTIAL
Quotes verbatim (flow/claude/agents/diff-reviewer.md:96; multi-axis-code-review/SKILL.md:511). diff-reviewer bans the tool's `run_in_background`. The SKILL.md allows `&` jobs inside a single foreground call, bounded by the 600 s ceiling (:512-513), so the two can be reconciled, but "backgrounded" reads like an invitation to the banned mode. The OPERATIONS.md:305 refusal of a trailing `&` applies to `job-run` scripts and doesn't settle the case either way.
Fix: multi-axis-code-review/SKILL.md:511 — say "run concurrently with `&` and `wait` inside one foreground Bash call, never `run_in_background`".

## 20. wayfinder research subagent vs nested-subagent ban — CONFIRMED
Quotes verbatim (wayfinder/SKILL.md:114; flow/claude/OPERATIONS.md:174-175). The wayfinder subagent loads research/SKILL.md, whose first line (:7) is "Spin up a **background agent** to do the research", which makes a nested agent. OPERATIONS forbids that, and so does research's own item 3 (:13). Nothing in wayfinder tells the subagent to skip the research skill's spawn step.
Fix: wayfinder/SKILL.md:114 — tell the subagent to act as research's background agent itself (follow items 1-7 directly, spawn nothing), or have research/SKILL.md:7 say "if you are already a subagent, do the job yourself".

## 21. Research notes: default branch vs throwaway research/<name> branch — PARTIAL
Quotes verbatim (flow/claude/rules/research-notes.md:7-8; wayfinder/SKILL.md:114). The rules file is a Gate 2 lane rule ("is not code: it auto-ships"), and wayfinder is a narrower, deliberate procedure (pushed, never merged). Reading the specific rule as overriding the general one settles it, but neither file says so. A wayfinder subagent writing under docs/research/ loads a path rule telling it to commit on the default branch.
Fix: wayfinder/SKILL.md:114 (or research-notes.md) — name the wayfinder research branch as the exception to auto-shipping, or say where on that branch the note goes.

## 22. to-spec "Do NOT interview" vs "Check with the user" on seams — PARTIAL
Both quotes are in to-spec/SKILL.md (:8 and :18; the description's "no interview" is at :3). A single confirmation of the seam sketch isn't open-ended interviewing, so both can be followed. But "no interview, just synthesis" alongside a mid-process stop for user input will mislead an agent that runs it in one pass.
Fix: to-spec/SKILL.md:8 — say the single seam check at step 2 is the one exception, or make step 2 list the seams in the spec for the user to review after publishing.

## 23. Leave spec untriaged vs never label-less / needs-triage — CONFIRMED
Quotes verbatim (to-spec/SKILL.md:20; docs/agents/issue-tracker.md:36). The global flow/claude/WORKFLOW.md:110-116 repeats the rule: every open issue carries a routing label, and an agent never uses `needs-triage`. In a repo with no `spec` label, "leave it untriaged" can only mean label-less or `needs-triage`, and both are banned. This repo has a `spec` label (gh label list), so it bites only in other repos.
Fix: to-spec/SKILL.md:20 — when `spec` is missing, create the label, or apply a permitted routing label (e.g. `needs-info`/`backlog`) instead of "untriaged".

## 24. setup-python-repo invokes a user-invoked skill — CONFIRMED
Quotes verbatim (setup-python-repo/SKILL.md:163; writing-for-agents/SKILL-MECHANICS.md:10). setup-matt-pocock-skills/SKILL.md:4 carries `disable-model-invocation: true`, so no other skill can invoke it. Step 10 tells the agent to invoke it non-interactively (:167-170). Reading its file and following it by hand would be reaching a refused step another way, which the hard rules forbid. to-spec/SKILL.md:10 also says "run `/setup-matt-pocock-skills`", the same pattern, though phrased so the user can run it.
Fix: setup-python-repo/SKILL.md:163 — either tell the user to type `/setup-matt-pocock-skills`, or point at a plain reference file both skills share (SKILL-MECHANICS.md:14 recommends that).

## Count
CONFIRMED 5 (14, 17, 20, 23, 24) · PARTIAL 7 (13, 15, 16, 18, 19, 21, 22) · REJECTED 0


Source: docs/research/2026-12-05-fresh-eyes-contradiction-audit.md (## Answer). No file in this range is a parked skill. `setup-matt-pocock-skills` is an upstream (mattpocock/skills) skill merged with local edits (commit 7fd0fd0f), so it is in force.

## 25. setup-python-repo convert folds CLAUDE.md into AGENTS.md vs setup-matt-pocock-skills "never create AGENTS.md"
**Verdict: CONFIRMED**
Both quotes are verbatim (setup-python-repo/convert.md:63-64; setup-matt-pocock-skills/SKILL.md:89). The "never create" clause on its own does not break anything, because convert.md has already created AGENTS.md by the time setup-matt-pocock-skills runs. The file-pick rule is what breaks: "If `CLAUDE.md` exists, edit it" (setup-matt-pocock-skills/SKILL.md:85). Convert leaves CLAUDE.md in place with a note, so the `## Agent skills` block goes into CLAUDE.md. setup-python-repo/SKILL.md:163-174 expects that block in AGENTS.md and makes it the step's Done-when condition.
**Fix:** in setup-python-repo (convert.md § 6 or SKILL.md step 10), tell the agent to pass AGENTS.md as the target file when it invokes setup-matt-pocock-skills. Or have convert reduce CLAUDE.md to a one-line pointer, and have setup-matt-pocock-skills treat a pointer-only CLAUDE.md as absent.

## 26. Section B with `triage` not installed: skip entirely vs skip only the question
**Verdict: CONFIRMED**
All quotes are verbatim and all are in setup-matt-pocock-skills/SKILL.md. Three lines skip Section B as a whole when triage is missing: line 29 ("decides whether Section B runs at all"), line 36 ("skip the section entirely ... Section B when `triage` isn't installed") and line 113 ("When Section B ran ... create each configured label"). Line 53 skips only the question and still provisions the pipeline and wayfinder labels, and lines 62-66 say "the pipeline labels still have to exist". An agent that skips the section never creates `spec`, `in-progress` or the `wayfinder:*` labels.
**Fix:** in setup-matt-pocock-skills/SKILL.md, make lines 29, 36 and 113 say that only the triage vocabulary question (and triage-labels.md) is skipped, and that label provisioning always runs on GitHub and GitLab.

## 27. visual-teach seeds ./assets/ vs audit reports keep nothing in the repo
**Verdict: PARTIAL**
Both quotes are verbatim (visual-teach/SKILL.md:8-11; improve-codebase-architecture/SKILL.md:61). The audits never load the visual-teach skill. They copy assets with `pagelib.copy_assets` into the tmpdir report folder, and all-audits/harness/HTML-REPORT.md:3-8,17-19 says one module owns asset copying "so no skill describes ... asset copying again". The tension is that visual-teach's description (visual-teach/SKILL.md:3) names itself "the floor under ... the audit-skill HTML reports", which invites an agent to load it. Its unconditional first action then copies the assets into `./assets/` in the cwd, which is the audited repo.
**Fix:** in visual-teach/SKILL.md, scope the Seeding step to `/teach` lessons and say that audit reports get their assets through `pagelib.copy_assets` and never seed.

## 28. skill-audit --flip edits SKILL.md frontmatter in the primary checkout vs Gate 2
**Verdict: CONFIRMED**
Both quotes are verbatim (flow/claude/CLAUDE.md:13-15; skill-audit/SKILL.md:29-32). audit.py hardcodes `SKILLS_DIR = ~/.agents/skills` (skill-audit/audit.py:20) and `flip_skill` writes each SKILL.md in place (audit.py:84-88). That location is the primary checkout. flow/claude/rules/skill-files.md exempts only report-shape changes from the code lane, so a frontmatter flip is not covered. No one-off lane names skill-audit.
**Fix:** in skill-audit/SKILL.md (and audit.py), run `--flip` against a code-lane workspace by taking a skills-dir argument, and say the flip ships through that lane. The alternative is for Chris to declare frontmatter flips a one-off lane in WORKFLOW.md § Gate 2.

## 29. WORKFLOW: search open issues first, and do sub-two-minute work on the spot vs gemini-audit: one ticket per confirmed finding
**Verdict: PARTIAL**
Both quotes are verbatim (flow/claude/WORKFLOW.md:130-134; implement/gemini-audit.md:55). WORKFLOW says "any ticket", and its listed kinds (review follow-up, controller observation, retro item) are examples, not a closed list. gemini-audit.md:6 and :77 require one filed ticket per confirmed finding, with the ticket recorded in the log row. Neither file names the other as an exception. Specific-over-general resolves it for a careful reader, but nothing tells the controller what to do when an open issue already covers the finding. file-ticket/SKILL.md does not dedupe either.
**Fix:** in implement/gemini-audit.md § 3, say whether the WORKFLOW pre-filing search applies. For example: comment on an existing open issue and log that issue instead of a new ticket.

## 30. comment-audit apply: tighten every keeper vs leave every keeper that reads true untouched
**Verdict: PARTIAL**
Both quotes are verbatim (comment-audit/SKILL.md:251-252 and :257-258; § Keep at :109-110 also says keepers are "not exempt from editing"). "Reads true" sounds like a test of factual accuracy, and rule 7 (:273, stale and historical comments) reinforces that reading. On that reading, a wordy but accurate keeper must be tightened (:251) and also left exactly as it is (:258). The only consistent reading is that "reads true" means "needs no edit". Keeper log rows carry no `after` (:226-228), so the applier has nothing to settle it with.
**Fix:** in comment-audit/SKILL.md rule 2, replace "every keeper that already reads true" with "every keeper already at its fewest clear words", or drop the keeper clause and keep the code-only constraint.

## 31. Missing @babel/parser: npm ci in test-audit/ vs never install mid-audit and report the root
**Verdict: PARTIAL**
Both quotes are verbatim (all-audits/SKILL.md:134-136; test-audit/SKILL.md:95-97). § Pinned tools (all-audits/SKILL.md:131-133) names seven root-installed tools (ruff, bandit, mutmut, ESLint, knip, tsc, Stryker). @babel/parser is a separate skill-local dependency in test-audit/package.json, so strictly the two cover different installs. But "Never run the install yourself mid-audit" reads as general. Under /all-audits, an agent that follows test-audit bootstraps mid-audit, while one that follows all-audits names the wrong directory (the root `npm ci` does not install test-audit's parser). crap-audit/SKILL.md:290 (installing istanbul into a scratch dir) has the same gap.
**Fix:** in all-audits/SKILL.md § Pinned tools, state whether skill-local installs (test-audit/package.json, crap-audit's istanbul) fall under the never-install-mid-audit rule. If they do, name their directories.

## 32. All tickets go through /file-ticket vs wayfinder issues carry no triage label
**Verdict: PARTIAL**
Both quotes are verbatim (flow/claude/WORKFLOW.md:121-122; wayfinder/SKILL.md:64). file-ticket requires one of ready-for-agent, ready-for-human or needs-info (file-ticket/SKILL.md:41-47). The same WORKFLOW section (:111) already lists `wayfinder:*` as a valid state for an open issue, and the rule's own "Why" (:122-126) concerns the `## Blocked by` section on implementation tickets. That suggests the rule is not meant for wayfinder maps, but its literal wording ("An agent files a ticket") covers them. to-tickets also creates issues directly.
**Fix:** in flow/claude/WORKFLOW.md:121, scope the rule to standalone follow-up tickets and exempt the skills that create their own issues (wayfinder, to-tickets).

## 33. Commit local-markdown tickets under .scratch/ to main vs .scratch/ is git-ignored
**Verdict: CONFIRMED**
Both quotes are verbatim (to-tickets/SKILL.md:124; flow/claude/OPERATIONS.md:334-336). The local tracker keeps tickets and specs in `.scratch/<feature-slug>/` (setup-matt-pocock-skills/issue-tracker-local.md:3-9; to-tickets/SKILL.md:63). OPERATIONS says `.scratch/` is git-ignored, and this repo's .gitignore:9 ignores it. `merge-cleanup` discards `.scratch/` (implement/SKILL.md:605-607). The ticket files therefore cannot be "tracked files" committed to main without force-adding them, and cleanup would delete them. I did not check whether any of Chris's repos currently use the local tracker.
**Fix:** move the local tracker's home out of `.scratch/` (for example `.tickets/` or `docs/tickets/`) in issue-tracker-local.md and to-tickets/SKILL.md:63.

## 34. Ticket whose only Blocked by is inside a fence: unblocked vs unresolved
**Verdict: CONFIRMED**
Both quotes are verbatim and in the same file (implement-spec/references/frontier.md:145-147 and :214-217). Case 3 makes silence `unblocked` (#2060). The fence bullet still derives `unresolved` from "stated nothing", which is the pre-#2060 rule (#906, :151). The code and tests follow #2060: frontier_test.py:675-689 asserts that a fenced-only ticket is `unblocked`. The fence bullet is stale. file-ticket/SKILL.md:37-40 ("reads the ticket as **unresolved**" for an unterminated fence) may have gone stale in the same way.
**Fix:** in implement-spec/references/frontier.md:214-217, say that a fenced-only `Blocked by` states nothing and so falls to case 3 (unblocked), and keep the point that the fenced template's `None` is never read as the answer.

## 35. hidesvenpeek persisted on every SudokuPad page vs polish-audit designer "no saved settings"
**Verdict: REJECTED**
The VISUAL-INSPECTION quote (flow/claude/VISUAL-INSPECTION.md:220-224) and the lens-designer quote (polish-audit/lens-designer.md:44-45) are verbatim. The live-layer.md quote ("openWith ... mode: 'document-idle' and no settings planted") is not in the file: live-layer.md:15 says to use `openFresh` and only excludes the `ready` setup steps. `openFresh` (sudokupad-scripts/live/session.mjs:157) runs on the harness that plants `hidesvenpeek` on every page it opens (live/page.mjs:26,64; dark-page.live.mjs:92). The prescribed path therefore satisfies both rules, and "no saved settings" refers to the product's own settings, not SudokuPad's display preference. An optional clarification would be a clause in lens-designer.md:44 saying the harness's Sven-off setting is not a "saved setting".

---
Count: CONFIRMED 5, PARTIAL 5, REJECTED 1

