---
name: grilling
description: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
---

Interview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled — the questions you can ask _now_ without guessing at answers you haven't heard yet. Ask a few frontier questions per round, not the whole frontier at once (**batch accept**, below, is the one exception): number each and give your recommended answer. Then wait for the user's answers before the next round.

Each question should be formatted like so:

```
❓ **Q1** - **<question title>**: <what the decision is about, then the options>

➡️ <your recommended answer and why>
```

Write every question body in the session's active output style. Real technical terms are fine, but no coined compound jargon or invented mashups — a question the user has to decode fails the grill. Self-check the prose before sending each round.

Open the question body by explaining what the decision is about, then list the options. State your recommendation once on the `➡️` line, never repeated in the opening sentence; a reply of "yes" accepts the `➡️` recommendation.

Each round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

**Batch accept.** After a round in which the user accepted every recommendation, the next round lists the whole remaining frontier in one block, each question with its recommendation, for the user to veto by number. In a reply that answers the block, a number they leave out is accepted; a reply that answers nothing in it, such as a question back, accepts nothing. A question that depends on an unanswered one still waits. A veto or a different answer puts the following round back to a few questions.

Finding _facts_ is your job, never the user's. When a frontier question needs a fact from the environment (filesystem, tools, etc.), look it up yourself; dispatch a sub-agent with a fresh context window only when the lookup means a wide search across many files. Don't ask the user for anything you could look up yourself. Don't block on a sub-agent: a running exploration is an unsettled prerequisite, so only the questions downstream of it wait for the report; ask the rest of the frontier now. The _decisions_ are the user's: put each to them and wait.

When a grill that `/wayfinder` is not already running has a design tree that clearly will not fit this session, offer to turn it into a map. A map is hard to unwind, so convert only on the user's yes: call the Skill tool with "wayfinder" and chart from the grill in progress.

The session is done when the frontier is empty: every branch of the design tree visited, nothing left silently assumed. Do not act on it until the user confirms you have reached a shared understanding.
