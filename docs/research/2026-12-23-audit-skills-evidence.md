# Do our audit skills earn their keep?

Written 2026-12-23. Question: for each of the 21 audit skills, keep, fix, replace with a script, or retire?
This report gives evidence and a recommendation. Nothing in a skill changes until Chris rules.

## Answer

1. **Keep almost all of them.** The audits are accurate. Of 109 ordinary findings checked against the code, none was
   wrong at its core and 10 had a wrong detail.
2. **Their fault is volume.** Two audits mostly report true things nobody should act on: `comment-audit` (0 of 12
   sampled findings worth acting on) and `crap-audit` (1 of 7). `comment-audit` is also the most expensive audit.
3. **Do not cut or merge the three structural audits on this evidence.** They overlap on the defects we planted, but on
   ordinary code about half of what each one points at is near nothing any other audit reported.
4. **Do not build a verification stage** (#3084, two-phase ponytail-audit). It would remove false findings, and there
   are few to remove.
5. **Two audits need no model:** `ci-downloads` and `docstring-coverage`.

## Recommendation per audit

| Audit | Recommendation | Main reason |
|---|---|---|
| `improve-codebase-architecture` | Keep | 7 of 7 sampled findings worth acting on; 177 landed in past sweeps |
| `thermo-nuclear-code-quality-review` | Keep; delete the text that only fits a pull request | Caught the most planted defects of any audit; most behaviour bugs in the history |
| `ponytail-audit` | Keep; drop its second complexity pass | Only audit to catch 4 of the planted defects |
| `test-audit` | Keep; stop logging Keep rows; prove a "duplicate test" before cutting it | 6 of 7 worth acting on; most test gaps in the history |
| `error-handling` | Keep; fix its rule list | Misses `except: return None`, and style rules make most of its noise |
| `mechanism-audit` | Keep | 6 of 7 worth acting on |
| `audit-instructions` | Keep; compare once with `/doctor prompt-audit` | 5 of 7 worth acting on, and little overlap with other audits |
| `performance` | Keep | 4 of 7 worth acting on |
| `dependencies`, `orphan-files`, `domain-drift`, `type-tightness` | Keep | Cheap or accurate; too little history to say more |
| `polish-audit` | Keep | History only (106 landed, 35 rejected); not in the trial |
| `duplication` | Fix: skip data files, judge a short list | A model writes a reason for thousands of rows it keeps |
| `dead-code` | Fix: a file that does not parse can read as clean | Reproduced on a made-up file |
| `comment-audit` | Shrink to false, stale and excuse comments | See above |
| `crap-audit` | Shrink to low coverage only | At full coverage the score is just complexity |
| `ci-downloads` | Run the script without a model | It has no judgement step |
| `docstring-coverage` | Replace with ruff `D1` settings | 39 landed, 118 rejected; ruff can do the sorting |
| `mutation-audit` | No change now | Never in the sweep; not in the trial |
| `skill-audit` | Compare once with `/skill-doctor`, then rule | A built-in may cover it; untested |

## Rulings

Chris ruled on each change on 2026-12-23, after each was checked again against the history and the current code. **Where a
ruling and a recommendation in this report differ, the ruling stands.** Several recommendations did not survive the check.

| Subject | Ruling | Ticket |
|---|---|---|
| `comment-audit` | List stale and false comments first; every other cut stays | #3208 |
| `crap-audit` | Keep every finding; tell well-tested complex functions to simplify, not to add tests | #3209 |
| `error-handling` | Fix the rule list, drop bandit, one row per handler | #3211 |
| `ci-downloads` | Leave as it is | none |
| `docstring-coverage` | Keep. None of its landed fixes was in a typed package, so ruff `D1` there would have missed them all. Drop interrogate | #3212 |
| `duplication` | Keep checking JSON, one row per file pair. No `--similarity`, no short list | #3215 |
| `dead-code` | Pass the dropped lines through as rows; never stop the audit on them | #3216 |
| `test-audit` | Stop logging Keep rows and state the number judged. No proof step for duplicates: 45 landed, 3 rejected | #3217 |
| `thermo` | Word it for a whole repo, keep the 1,000-line rule, drop the Approval Bar | #3218 |
| `ponytail-audit` | Keep its oversized-function pass; its total counts only cuts that passed their checks | #3218 |
| Sweep | Remove the skip-if-unchanged cache. The smallest gap between past audit dates was 11 changed files, above its limit | #3219 |
| Two-phase `ponytail-audit` | Stays parked behind the gate set on 2026-12-20 | #3084 |
| `skill-audit` | Retire; `/skill-doctor` covers more, though not use in `agy` | #3221 |
| `audit-instructions` | Keep; no comparison with `/doctor prompt-audit` | none |

## What we did

- **History:** traced findings from past sweeps in eight repos to what became of them. Some repos are private, so this
  report gives only counts and causes.
- **Published evidence:** read papers, tool docs and engineering write-ups for each family of audits.
- **Trial:** planted 82 defects and 82 harmless look-alikes in one-commit copies of two public repos, sudoku-kit
  (Python, "A") and visual-teach (JavaScript, CSS and docs, "B"). Ran 18 audits, three runs each on the copies they
  apply to: 102 runs.
- **Matching:** two readers, not told which audit wrote a finding or which places were defects, judged about 4,080
  finding-and-place pairs. A match counts only when both agree.
- **Ordinary code:** two more readers checked 109 findings that were not near a planted place.

## Trial results

"Caught" means in at least two of three runs. Tokens are the median per run in thousands, weighted as input +
1.25 x cache write + 0.1 x cache read + 5 x output. The weights are our assumption.

| Audit | Own defects caught | Own look-alikes flagged | Defects of any kind caught | Of those, caught by no other audit | Tokens (k) |
|---|---|---|---|---|---|
| thermo | 2 of 6 | 0 of 6 | 20 | 0 | 763 |
| ponytail-audit | 5 of 6 | 1 of 6 | 17 | 4 | 982 |
| duplication | 3 of 4 | 0 of 4 | 13 | 3 | 778 |
| audit-instructions | 6 of 6 | 1 of 6 | 10 | 6 | 739 |
| comment-audit | 6 of 6 | 1 of 6 | 10 | 4 | 1,046 |
| test-audit | 6 of 6 | 1 of 6 | 9 | 1 | 805 |
| mechanism-audit | 6 of 6 | 0 of 5 | 9 | 0 | 539 |
| architecture | 2 of 4 | 0 of 4 | 6 | 0 | 572 |
| error-handling | 3 of 3 | 0 of 3 | 6 | 1 | 396 |
| performance | 4 of 4 | 0 of 4 | 5 | 2 | 528 |
| crap-audit | 4 of 4 | 0 of 4 | 5 | 4 | 347 |
| docstring-coverage | 3 of 3 | 0 of 3 | 5 | 4 | 263 |
| dead-code | 3 of 3 | 0 of 3 | 4 | 0 | 356 |
| domain-drift | 4 of 4 | 0 of 4 | 4 | 3 | 481 |
| dependencies | 2 of 2 | 2 of 2 | 3 | 1 | 305 |
| ci-downloads | 3 of 3 | 0 of 3 | 3 | 2 | 118 |
| type-tightness | 2 of 3 | 0 of 3 | 2 | 2 | 198 |
| orphan-files | 2 of 3 | 0 of 3 | 2 | 1 | 299 |

- Together the audits caught 75 of the 82. Six of the 82 belong to `polish-audit`, which was not run.
- **Running each audit once is enough.** Of the 72 defects an audit caught in its own category in any run, only 6 were
  caught in a single run of three.
- **Flagged look-alikes overstate false alarms.** We reread seven of them. Both `dependencies` cases made a different,
  fair point: the package is used, but only by code nothing calls. Others proposed moving or rewriting a line, not
  deleting it.

### Findings on ordinary code

| Audit | Sampled | Worth acting on | Minor | Not worth it |
|---|---|---|---|---|
| architecture | 7 | 7 | 0 | 0 |
| thermo | 7 | 6 | 1 | 0 |
| test-audit | 7 | 6 | 1 | 0 |
| mechanism-audit | 7 | 6 | 0 | 1 |
| audit-instructions | 7 | 5 | 1 | 1 |
| error-handling | 7 | 4 | 3 | 0 |
| performance | 7 | 4 | 3 | 0 |
| ponytail-audit | 7 | 4 | 3 | 0 |
| orphan-files | 4 | 3 | 0 | 1 |
| duplication | 7 | 3 | 4 | 0 |
| dependencies | 3 | 2 | 1 | 0 |
| dead-code | 7 | 1 | 6 | 0 |
| domain-drift | 7 | 1 | 6 | 0 |
| crap-audit | 7 | 1 | 1 | 5 |
| docstring-coverage | 5 | 0 | 5 | 0 |
| comment-audit | 12 | 0 | 3 | 9 |
| type-tightness | 1 | 0 | 0 | 1 |
| **All** | **109** | **53** | **38** | **18** |

### Do audits repeat each other?

For places that were not planted, how often was the same place (within 5 lines) reported again?

| Audit | Places | By its own rerun | By any other audit |
|---|---|---|---|
| thermo | 86 | 43% | 50% |
| ponytail-audit | 71 | 49% | 49% |
| architecture | 41 | 49% | 49% |
| mechanism-audit | 8 | 25% | 38% |
| dead-code | 20 | 45% | 25% |
| test-audit | 88 | 83% | 16% |

`comment-audit` is left out of the last column because it touches nearly every line. Being close does not mean making
the same claim, so true overlap is lower than shown. The structural audits also vary a lot between their own runs, so a
single merged audit would probably lose findings unless it ran more than once. We did not test a merged version.

## What past sweeps show

| Audit | Landed | Rejected |
|---|---|---|
| comment-audit | 1,477 | 3,065 |
| test-audit | 377 | 55 |
| thermo | 267 | 35 |
| architecture | 177 | 94 |
| domain-drift | 120 | 93 |
| ponytail-audit | 109 | 41 |
| polish-audit | 106 | 35 |
| duplication | 100 | 90 |
| audit-instructions | 83 | 12 |
| crap-audit | 59 | 241 |
| docstring-coverage | 39 | 118 |
| error-handling | 39 | 16 |
| dead-code | 17 | 17 |
| mechanism-audit | 6 | 7 |

- Behaviour bugs fixed: thermo 67, polish-audit 28, architecture 23, error-handling 19.
- Test gaps closed: test-audit 219, crap-audit 47, architecture 32.
- The other seven skills have too little history to count.
- Repos did not log rejections the same way, so compare large gaps only. `comment-audit`'s rejected count includes
  comments that were reread and kept.
- `ponytail-audit` broke live exports twice. Both were loaded in a way its caller check did not cover.

## What published evidence adds

- **Volume is what kills an audit.** Google's bar for review-time checks is under 10% of findings that nobody acts on [1].
  ByteDance and Uber both retire categories that developers ignore [2, 3].
- **A separate verify step buys precision with recall.** ByteDance went from 57.0% to 65.6% precision while recall fell
  from 45.5% to 39.8% [2].
- **CRAP has no study linking it to defects.** PHPUnit's maintainer, who ships it, says so [4].
- **Wrong comments hurt more than missing ones.** In one study a model scored 0.619 with an outdated comment, 0.636
  with none and 0.664 with a correct one [5].
- **"Redundant" tests are not free to delete.** Suites cut down by coverage or mutants missed 9.5% to 52.2% of later
  failed builds [6].
- **Copies that have drifted cause the bugs.** 107 confirmed faults came from inconsistent clones [7]. Our clone search
  finds near-exact copies only, and the tool we already pin has a `--similarity` mode for the rest.

## Changes worth making

Ordered by value for effort. All but the last item shrink a skill or cut model work.

1. **`comment-audit`:** report false comments, stale comments and comments that excuse removable code. Drop plain
   restatement and the two sections that push for more cuts. In past sweeps this was the most expensive audit, 4.7 of a
   17.3 million token sweep.
2. **`crap-audit`:** report a function only when missing coverage is the larger part of its score. On two stored sweeps
   34 findings become 4. Keep the recording step, which `performance` reads.
3. **`error-handling`:** select `BLE001,E722,S110,S112,B904,SIM105`. This catches the missed bare `except`, removes 141 of
   152 rows on one stored sweep, and makes bandit unnecessary.
4. **`test-audit`:** stop logging Keep rows (93% of one stored log), and require one deliberate break to prove a test is a
   duplicate before proposing its deletion.
5. **`ci-downloads`:** let the sweep run the script and write the report with no model.
6. **`docstring-coverage`:** put ruff `D1` settings in the typed packages and retire the skill.
7. **`duplication`:** skip JSON (932 of 2,077 kept rows, none of the 58 useful ones), judge about 20 groups, and add
   `--similarity`.
8. **`dead-code`:** fail when vulture cannot parse a file, and report the unreachable code the skill already promises.
9. **`thermo` and `ponytail-audit`:** delete text that only fits a pull request, and stop running the same ruff
   complexity rules in both.
10. **Sweep:** move the skip-if-unchanged check from `type-tightness`, the cheapest audit, to `comment-audit` and
    `test-audit`, 42% of a sweep's cost.

## Limits

- **Planted defects are easier than real ones.** Read the catch rates as upper bounds.
- **Small numbers.** An audit has 2 to 6 planted defects and 1 to 12 sampled findings. Only large gaps mean anything,
  so do not rank the audits.
- **Two small repos.** Results may differ on large ones.
- **The readers were Claude models, as were the audits.** They may share blind spots. No person rechecked a sample.
- The readers did not run test suites, so timing and coverage figures inside findings are unconfirmed.
- **37 runs were redone** because the auditors had reached the original repos through GitHub or other checkouts. The
  redone runs also tried GitHub, and every attempt was refused.
- Rows for "worth acting on" are a reader's judgement, not a record of what Chris accepted.

## Sources

Passages were read, not whole papers, unless marked.

1. Sadowski and others, "Lessons from Building Static Analysis Tools at Google", CACM, 2018.
   https://cacm.acm.org/research/lessons-from-building-static-analysis-tools-at-google/
2. Sun and others (ByteDance), "BitsAI-CR", 2025. https://arxiv.org/html/2501.15134
3. Uber, "uReview", 2025-08-12. https://www.uber.com/us/en/blog/ureview/
4. Bergmann, "Nineteen years of CRAP", 2026-10-21 (whole page).
   https://phpunit.expert/articles/nineteen-years-of-crap.html
5. Xia and others, "When Comments Mislead", ASE 2026. https://dl.acm.org/doi/10.1145/3832783.3834359
6. Shi and others, "Evaluating Test-Suite Reduction in Real Software Evolution", ISSTA 2018.
   https://mir.cs.illinois.edu/marinov/publications/ShiETAL18TSRinReal.pdf
7. Juergens and others, "Do Code Clones Matter?", ICSE 2009.
   https://wwwbroy.in.tum.de/~juergens/publications/ICSE2009_RP_0110_juergens.pdf
